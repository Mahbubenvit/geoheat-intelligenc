"""A synthetic 6 × 4 km "city" with known answers for the Stage 6 pipeline.

West half: vegetated, cool (25 °C), sparsely populated, no built-up.
East half: built-up, hot (40 °C) with a 50 °C core, densely populated.
Plus things the pipeline must handle like the real data does:
* a Landsat cloud patch (QA bit 3) with a 5 °C cloud-top value → masked;
* Sentinel-2 digital numbers with the +1000 BOA offset, SCL at 20 m, a water
  strip (SCL 6) and a cloud patch (SCL 9);
* MODIS in its sinusoidal projection with QC = 0 ("good") stored as nodata=0;
* WorldPop in EPSG:4326 with a nodata value; WorldCover split over two tiles.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
import shapely
from pyproj import Transformer
from rasterio.transform import from_origin
from shapely.geometry import MultiPolygon, Polygon, box

UTM = "EPSG:32633"
X0, Y0, X1, Y1 = 410_000, 5_652_000, 416_000, 5_656_000      # 6 × 4 km near Dresden
XMID = (X0 + X1) / 2
CORE = (414_500, 5_653_500, 415_500, 5_654_500)                # 1 km² hot core in the east
CLOUD = (410_300, 5_655_300, 411_200, 5_655_900)               # Landsat cloud patch (west)
WATER = (412_700, X0, 412_900)                                 # S2 water strip x-range (west)
SINU = "+proj=sinu +lon_0=0 +x_0=0 +y_0=0 +R=6371007.181 +units=m +no_defs"

# Expected physical values
WEST_LST, EAST_LST, CORE_LST = 25.0, 40.0, 50.0
WEST_NDVI = (0.40 - 0.04) / (0.40 + 0.04)
EAST_NDVI = (0.20 - 0.15) / (0.20 + 0.15)
WEST_POP, EAST_POP = 5.0, 50.0          # people per WorldPop pixel
MODIS_DAY = 30.0


def boundary_wgs84() -> MultiPolygon:
    to_wgs = Transformer.from_crs(UTM, "EPSG:4326", always_xy=True)
    corners = shapely.segmentize(box(X0, Y0, X1, Y1), 200).exterior.coords
    lon, lat = to_wgs.transform(*zip(*corners, strict=True))
    return MultiPolygon([Polygon(zip(lon, lat, strict=True))])


def _centres(transform, shape, crs):
    rows, cols = np.mgrid[0:shape[0], 0:shape[1]]
    xs, ys = rasterio.transform.xy(transform, rows.ravel(), cols.ravel())
    xs, ys = np.asarray(xs).reshape(shape), np.asarray(ys).reshape(shape)
    if crs != UTM:
        xs, ys = Transformer.from_crs(crs, UTM, always_xy=True).transform(xs, ys)
    return xs, ys


def _in(xs, ys, b):
    return (xs >= b[0]) & (xs < b[2]) & (ys >= b[1]) & (ys < b[3])


def _write(path: Path, arr, crs, transform, nodata) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1,
                       dtype=arr.dtype, crs=crs, transform=transform, nodata=nodata) as dst:
        dst.write(arr, 1)
    return path.resolve().as_uri()


def _k_to_landsat_dn(c):
    return np.round((c + 273.15 - 149.0) / 0.00341802).astype("uint16")


def _refl_to_landsat_dn(r):
    return np.round((r + 0.2) / 0.0000275).astype("uint16")


def make_city_rasters(root: Path) -> dict[str, dict]:
    """Return band_information dicts per product (as ingestion would store them)."""
    out: dict[str, dict] = {}
    pad = 600
    # --- Landsat, 30 m -----------------------------------------------------------------
    t = from_origin(X0 - pad, Y1 + pad, 30, 30)
    shape = ((Y1 - Y0 + 2 * pad) // 30, (X1 - X0 + 2 * pad) // 30)
    xs, ys = _centres(t, shape, UTM)
    east = xs >= XMID
    lst = np.where(east, EAST_LST, WEST_LST)
    lst = np.where(_in(xs, ys, CORE), CORE_LST, lst)
    cloud = _in(xs, ys, CLOUD)
    lst = np.where(cloud, 5.0, lst)
    qa = np.where(cloud, 22280, 21824).astype("uint16")
    red = np.where(east, 0.15, 0.04)
    nir = np.where(east, 0.20, 0.40)
    d = root / "landsat"
    out["landsat"] = {
        "lwir11": {"url": _write(d / "lwir11.tif", _k_to_landsat_dn(lst), UTM, t, 0), "scale": 0.00341802, "offset": 149.0},
        "qa_pixel": {"url": _write(d / "qa_pixel.tif", qa, UTM, t, 0)},
        "red": {"url": _write(d / "red.tif", _refl_to_landsat_dn(red), UTM, t, 0), "scale": 0.0000275, "offset": -0.2},
        "nir08": {"url": _write(d / "nir08.tif", _refl_to_landsat_dn(nir), UTM, t, 0), "scale": 0.0000275, "offset": -0.2},
    }
    # --- Sentinel-2, 10 m bands + 20 m SCL, DN = reflectance·10000 + 1000 ----------------------
    t10 = from_origin(X0 - pad, Y1 + pad, 10, 10)
    s10 = ((Y1 - Y0 + 2 * pad) // 10, (X1 - X0 + 2 * pad) // 10)
    xs, ys = _centres(t10, s10, UTM)
    east = xs >= XMID
    b4 = np.round(np.where(east, 0.15, 0.04) * 10000 + 1000).astype("uint16")
    b8 = np.round(np.where(east, 0.20, 0.40) * 10000 + 1000).astype("uint16")
    t20 = from_origin(X0 - pad, Y1 + pad, 20, 20)
    s20 = ((Y1 - Y0 + 2 * pad) // 20, (X1 - X0 + 2 * pad) // 20)
    xs, ys = _centres(t20, s20, UTM)
    scl = np.where(xs >= XMID, 5, 4).astype("uint8")
    scl[(xs >= WATER[0]) & (xs < WATER[2])] = 6
    scl[_in(xs, ys, CLOUD)] = 9
    d = root / "sentinel2"
    out["sentinel2"] = {"B04": {"url": _write(d / "B04.tif", b4, UTM, t10, 0)},
                        "B08": {"url": _write(d / "B08.tif", b8, UTM, t10, 0)},
                        "SCL": {"url": _write(d / "SCL.tif", scl, UTM, t20, 0)}}
    # --- MODIS, sinusoidal ~926 m; QC 0 = good, stored with nodata=0 like the real files ----------
    b = boundary_wgs84().buffer(0.03)
    to_sinu = Transformer.from_crs("EPSG:4326", SINU, always_xy=True).transform
    lo, la = b.exterior.coords.xy
    sxs, sys_ = to_sinu(np.asarray(lo), np.asarray(la))
    sx0, sy0, sx1, sy1 = sxs.min(), sys_.min(), sxs.max(), sys_.max()
    res = 926.625433
    tm = from_origin(sx0, sy1, res, res)
    sm = (int((sy1 - sy0) / res) + 1, int((sx1 - sx0) / res) + 1)
    day = np.full(sm, round((MODIS_DAY + 273.15) / 0.02), dtype="uint16")
    night = np.full(sm, round((20.0 + 273.15) / 0.02), dtype="uint16")
    qc_night = np.zeros(sm, dtype="uint8")
    qc_night[:, : sm[1] // 2] = 145            # LST error class 2 (> 2 K) → masked
    d = root / "modis"
    out["modis"] = {
        "LST_Day_1km": {"url": _write(d / "day.tif", day, SINU, tm, 0), "scale": 0.02},
        "LST_Night_1km": {"url": _write(d / "night.tif", night, SINU, tm, 0), "scale": 0.02},
        "QC_Day": {"url": _write(d / "qc_day.tif", np.zeros(sm, dtype="uint8"), SINU, tm, 0)},
        "QC_Night": {"url": _write(d / "qc_night.tif", qc_night, SINU, tm, 0)},
    }
    # --- WorldPop, 3 arc-seconds, EPSG:4326 ---------------------------------------------------
    minx, miny, maxx, maxy = b.bounds
    r = 1 / 1200
    tp = from_origin(minx, maxy, r, r)
    sp = (int((maxy - miny) / r), int((maxx - minx) / r))
    xs, ys = _centres(tp, sp, "EPSG:4326")
    inside = _in(xs, ys, (X0, Y0, X1, Y1))
    pop = np.where(xs >= XMID, EAST_POP, WEST_POP).astype("float32")
    pop[~inside] = -99999.0                     # the clip masks outside the city
    out["population"] = {"population": {"url": _write(root / "worldpop" / "population.tif", pop, "EPSG:4326", tp, -99999.0)}}
    # --- WorldCover 10 m, two tiles split at a latitude ----------------------------------------------
    rw = 1 / 12000
    ymid = (miny + maxy) / 2
    tiles = []
    for i, (top, bottom) in enumerate(((maxy, ymid), (ymid, miny))):
        tw = from_origin(minx, top, rw, rw)
        sw = (round((top - bottom) / rw), int((maxx - minx) / rw))
        xs, _ = _centres(tw, sw, "EPSG:4326")
        lc = np.where(xs >= XMID, 50, 10).astype("uint8")
        tiles.append({"map": {"url": _write(root / "worldcover" / f"tile{i}.tif", lc, "EPSG:4326", tw, 0)}})
    out["worldcover"] = tiles
    return out
