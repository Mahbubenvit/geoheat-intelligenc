"""Import a social-sensitivity indicator for a city (UHVI component S).

Open global grids don't resolve *within-city* differences in age or income: e.g.
WorldPop age/sex structures apply one age profile per census region to the
population grid, so inside one city the share of residents aged 65+ is nearly
constant. Useful indicators come from national census grids (e.g. Germany's
Zensus 2022 100 m grid, Eurostat GEOSTAT 1 km) or a city's district statistics.

This module accepts either
* a **raster** (GeoTIFF, any CRS) whose values are the indicator, or
* **polygons** (GeoPackage / GeoJSON / Shapefile) with a numeric attribute,
  e.g. city districts with "share of residents aged 65+",
and writes a Cloud-Optimised GeoTIFF clipped to the city. The value must be a
rate or share (comparable between areas of different size) – not a count.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from shapely.geometry import MultiPolygon, mapping

from app.gis.grid import utm_crs
from app.gis.raster import ClipResult, clip_to_cog

VECTOR_SUFFIXES = {".gpkg", ".geojson", ".json", ".shp", ".fgb"}
RASTER_SUFFIXES = {".tif", ".tiff", ".vrt"}
#: Resolution at which polygons are rasterised (fine enough for district boundaries).
VECTOR_RESOLUTION_M = 50.0


class SocialInputError(ValueError):
    pass


@dataclass
class SocialImport:
    clip: ClipResult
    kind: str                # "raster" | "vector"
    features: int | None
    value_range: tuple[float, float]


def _vector_to_raster(path: Path, attribute: str, boundary: MultiPolygon, dst: Path) -> tuple[Path, int]:
    import geopandas as gpd

    gdf = gpd.read_file(path)
    if gdf.crs is None:
        raise SocialInputError(f"{path.name} has no coordinate reference system")
    if attribute not in gdf.columns:
        cols = [c for c in gdf.columns if c != "geometry"]
        raise SocialInputError(f"attribute '{attribute}' not in {path.name}; columns: {cols}")
    values = gdf[attribute].apply(lambda v: float(v) if v is not None and str(v).strip() != "" else math.nan)
    gdf = gdf.assign(_v=values)
    gdf = gdf[gdf.geometry.notna() & gdf.geom_type.isin(["Polygon", "MultiPolygon"])]
    if gdf.empty:
        raise SocialInputError(f"{path.name} contains no polygons")
    c = boundary.centroid
    crs = utm_crs(c.x, c.y)
    gdf = gdf.to_crs(crs)
    b = gpd.GeoSeries([boundary], crs="EPSG:4326").to_crs(crs)
    gdf = gdf[gdf.intersects(b.iloc[0])]
    if gdf.empty:
        raise SocialInputError(f"no polygon in {path.name} overlaps the city boundary")
    minx, miny, maxx, maxy = b.total_bounds
    r = VECTOR_RESOLUTION_M
    width, height = math.ceil((maxx - minx) / r) + 1, math.ceil((maxy - miny) / r) + 1
    transform = from_origin(minx, maxy, r, r)
    shapes = [(mapping(g), v) for g, v in zip(gdf.geometry, gdf["_v"], strict=True) if np.isfinite(v)]
    arr = rasterize(shapes, out_shape=(height, width), transform=transform, fill=np.nan, dtype="float32")
    tmp = dst.with_suffix(".src.tif")
    profile = {"driver": "GTiff", "dtype": "float32", "count": 1, "width": width, "height": height,
               "crs": crs, "transform": transform, "nodata": np.nan}
    with rasterio.open(tmp, "w", **profile) as ds:
        ds.write(arr, 1)
    return tmp, len(shapes)


def import_indicator(path: str | Path, boundary: MultiPolygon, dst: Path, *, attribute: str | None = None) -> SocialImport:
    path = Path(path).expanduser()
    if not path.exists():
        raise SocialInputError(f"file not found: {path}")
    suffix = path.suffix.lower()
    features = None
    if suffix in VECTOR_SUFFIXES:
        if not attribute:
            raise SocialInputError("polygon input needs --social-attribute (the column holding the indicator)")
        src, features = _vector_to_raster(path, attribute, boundary, dst)
        kind = "vector"
    elif suffix in RASTER_SUFFIXES:
        src, kind = path, "raster"
    else:
        raise SocialInputError(f"unsupported file type '{suffix}' (use GeoTIFF, GeoPackage, GeoJSON or Shapefile)")
    try:
        clip = clip_to_cog(str(src), boundary, dst)
    finally:
        if kind == "vector":
            src.unlink(missing_ok=True)
    with rasterio.open(clip.path) as ds:
        a = ds.read(1, masked=True).astype("float64").filled(np.nan)
    a = a[np.isfinite(a)]
    if a.size == 0:
        raise SocialInputError("the indicator has no valid values inside the city boundary")
    lo, hi = float(a.min()), float(a.max())
    if lo == hi:
        raise SocialInputError(f"the indicator is constant ({lo}) inside the city – it cannot rank areas")
    return SocialImport(clip=clip, kind=kind, features=features, value_range=(lo, hi))
