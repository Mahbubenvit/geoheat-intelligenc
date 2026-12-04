"""A common analysis grid in the city's local UTM zone, and reprojection onto it.

Different inputs come at 10 m (Sentinel-2, WorldCover), 30 m (Landsat, thermal
natively 100 m), ~100 m (WorldPop) and ~1 km (MODIS) in different CRSs. The UHVI
is computed on one equal-area-ish metric grid (default 250 m) so every cell
combines co-located values. Means use area-weighted averaging; population uses
summation so totals are preserved.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import rasterio
from pyproj import CRS, Transformer
from rasterio.features import geometry_mask
from rasterio.transform import Affine, from_origin
from rasterio.warp import Resampling, reproject, transform_geom
from shapely.geometry import MultiPolygon, Polygon, mapping


def utm_crs(lon: float, lat: float) -> CRS:
    zone = math.floor((lon + 180) / 6) + 1
    return CRS.from_epsg((32600 if lat >= 0 else 32700) + zone)


@dataclass
class AnalysisGrid:
    crs: CRS
    transform: Affine
    width: int
    height: int
    resolution: float
    inside: np.ndarray          # True where the cell centre lies inside the city boundary

    @property
    def shape(self) -> tuple[int, int]:
        return self.height, self.width

    @property
    def cell_area_km2(self) -> float:
        return self.resolution**2 / 1e6

    @classmethod
    def from_boundary(cls, boundary: MultiPolygon, resolution: float) -> AnalysisGrid:
        c = boundary.centroid
        crs = utm_crs(c.x, c.y)
        geom = transform_geom("EPSG:4326", crs, mapping(boundary))
        from shapely.geometry import shape

        minx, miny, maxx, maxy = shape(geom).bounds
        x0 = math.floor(minx / resolution) * resolution
        y1 = math.ceil(maxy / resolution) * resolution
        width = math.ceil((maxx - x0) / resolution)
        height = math.ceil((y1 - miny) / resolution)
        transform = from_origin(x0, y1, resolution, resolution)
        inside = ~geometry_mask([geom], out_shape=(height, width), transform=transform, all_touched=False)
        return cls(crs=crs, transform=transform, width=width, height=height, resolution=resolution, inside=inside)

    def cell_polygons_wgs84(self) -> dict[tuple[int, int], MultiPolygon]:
        """WGS 84 polygons of the cells inside the city, keyed by (row, col)."""
        to_wgs = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)
        rows, cols = np.nonzero(self.inside)
        corners = [(0, 0), (1, 0), (1, 1), (0, 1)]
        xs = np.empty((rows.size, 4))
        ys = np.empty((rows.size, 4))
        for i, (dc, dr) in enumerate(corners):
            xs[:, i], ys[:, i] = self.transform @ (cols + dc, rows + dr)
        lon, lat = to_wgs.transform(xs, ys)
        return {(int(r), int(c)): MultiPolygon([Polygon(list(zip(lon[i], lat[i], strict=True)))])
                for i, (r, c) in enumerate(zip(rows, cols, strict=True))}


def read_physical(path: str, *, scale: float | None = None, offset: float | None = None,
                  valid: np.ndarray | None = None) -> tuple[np.ndarray, rasterio.profiles.Profile]:
    """Band 1 as float64 physical values with NaN for nodata (and where ``valid`` is False)."""
    with rasterio.open(path) as src:
        dn = src.read(1)
        nodata = src.nodata
        profile = src.profile
    out = dn.astype(np.float64) * (scale if scale is not None else 1.0) + (offset or 0.0)
    bad = np.zeros(dn.shape, bool) if nodata is None else (dn == nodata)
    if np.issubdtype(dn.dtype, np.floating):
        bad |= ~np.isfinite(dn)
    if valid is not None:
        bad |= ~valid
    out[bad] = np.nan
    return out, profile


def to_grid(values: np.ndarray, src_transform: Affine, src_crs, grid: AnalysisGrid,
            resampling: Resampling = Resampling.average) -> np.ndarray:
    """Reproject a float array (NaN = no data) onto the analysis grid; cells outside
    the city become NaN."""
    dst = np.full(grid.shape, np.nan, dtype=np.float64)
    reproject(values.astype(np.float64), dst, src_transform=src_transform, src_crs=src_crs, src_nodata=np.nan,
              dst_transform=grid.transform, dst_crs=grid.crs, dst_nodata=np.nan, resampling=resampling)
    dst[~grid.inside] = np.nan
    return dst


def boundary_mask(boundary: MultiPolygon, shape: tuple[int, int], transform: Affine, crs) -> np.ndarray:
    """True for pixels whose centre lies inside the boundary (in the raster's CRS)."""
    geom = transform_geom("EPSG:4326", crs, mapping(boundary))
    return ~geometry_mask([geom], out_shape=shape, transform=transform, all_touched=False)
