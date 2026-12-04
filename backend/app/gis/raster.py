"""Clip remote or local rasters to a city boundary and store them as COGs.

Only the window covering the city is read (HTTP range requests on Cloud-Optimized
GeoTIFFs), pixels outside the boundary are set to nodata, and the result keeps
the source CRS and resolution – reprojection to a common analysis grid happens
in the processing pipeline (Stage 6), not here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.io import MemoryFile
from rasterio.shutil import copy as rio_copy
from rasterio.warp import transform_geom
from rasterio.windows import Window, from_bounds
from shapely.geometry import MultiPolygon, mapping, shape

from app.gis.sources.http import SourceError

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",   # don't list remote directories
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff,.TIF",
    "GDAL_HTTP_MAX_RETRY": "4",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "GDAL_HTTP_MULTIRANGE": "YES",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "VSI_CACHE": "TRUE",
}
MAX_PIXELS = 60_000_000  # guard against clipping a whole country by mistake


@dataclass
class ClipResult:
    path: Path
    crs: str
    resolution: tuple[float, float]
    shape: tuple[int, int]
    dtype: str
    nodata: float | int | None
    valid_fraction: float      # valid pixels / pixels inside the boundary
    bounds: tuple[float, float, float, float]


def _default_nodata(dtype: str) -> float | int:
    if np.issubdtype(np.dtype(dtype), np.floating):
        return -9999.0
    if np.issubdtype(np.dtype(dtype), np.signedinteger):
        return int(np.iinfo(dtype).min)
    return 0


def clip_to_cog(src_url: str, boundary_wgs84: MultiPolygon, dst: Path, *, categorical: bool = False,
                pad_pixels: int = 2) -> ClipResult:
    """Read the boundary window of ``src_url`` and write a masked COG to ``dst``."""
    try:
        with rasterio.Env(**GDAL_ENV), rasterio.open(src_url) as src:
            if src.crs is None:
                raise SourceError(f"{src_url} has no CRS")
            geom_src = transform_geom("EPSG:4326", src.crs, mapping(boundary_wgs84), precision=-1)
            minx, miny, maxx, maxy = shape(geom_src).bounds
            win = from_bounds(minx, miny, maxx, maxy, transform=src.transform)
            win = Window(math.floor(win.col_off) - pad_pixels, math.floor(win.row_off) - pad_pixels,
                         math.ceil(win.width) + 2 * pad_pixels, math.ceil(win.height) + 2 * pad_pixels)
            win = win.intersection(Window(0, 0, src.width, src.height))
            if win.width <= 0 or win.height <= 0:
                raise SourceError(f"{src_url} does not overlap the city boundary")
            if win.width * win.height > MAX_PIXELS:
                raise SourceError(f"Window of {int(win.width)}×{int(win.height)} px is too large to clip")

            data = src.read(1, window=win)
            transform = src.window_transform(win)
            nodata = src.nodata if src.nodata is not None else _default_nodata(data.dtype.name)
            outside = geometry_mask([geom_src], out_shape=data.shape, transform=transform, all_touched=True)
            inside_count = int((~outside).sum())
            valid = (~outside) & (data != nodata)
            if np.issubdtype(data.dtype, np.floating):
                valid &= np.isfinite(data)
            data = np.where(outside, nodata, data).astype(data.dtype)
            profile = {
                "driver": "GTiff", "width": data.shape[1], "height": data.shape[0], "count": 1,
                "dtype": data.dtype.name, "crs": src.crs, "transform": transform, "nodata": nodata,
            }
            tags = src.tags()
            band_tags = src.tags(1)
            scales, offsets = src.scales, src.offsets
    except rasterio.errors.RasterioIOError as exc:
        raise SourceError(f"Could not read {src_url.split('?')[0]}: {exc}") from exc

    dst.parent.mkdir(parents=True, exist_ok=True)
    with MemoryFile() as mem:
        with mem.open(**profile) as tmp:
            tmp.write(data, 1)
            tmp.update_tags(**{k: v for k, v in tags.items() if len(str(v)) < 1000})
            tmp.update_tags(1, **band_tags)
            tmp.scales, tmp.offsets = scales[:1], offsets[:1]
        with mem.open() as tmp:
            # COG: internal tiling + overviews, readable with HTTP range requests.
            rio_copy(tmp, str(dst), driver="COG", compress="DEFLATE",
                     predictor="NO" if categorical else "YES",
                     resampling="NEAREST" if categorical else "AVERAGE", overview_resampling="NEAREST" if categorical else "AVERAGE",
                     blocksize=256)

    with rasterio.open(dst) as out:
        res = (abs(out.transform.a), abs(out.transform.e))
        b = out.bounds
    return ClipResult(
        path=dst, crs=str(profile["crs"]), resolution=res, shape=data.shape, dtype=data.dtype.name,
        nodata=nodata, valid_fraction=round(int(valid.sum()) / inside_count, 4) if inside_count else 0.0,
        bounds=(b.left, b.bottom, b.right, b.top),
    )
