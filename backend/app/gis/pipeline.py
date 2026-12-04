"""Raster processing for one city: stored COGs → indicators on a common grid.

No database access here – inputs are the ``band_information`` dictionaries that
ingestion stored with each observation (``{"<asset>": {"url": "file://…",
"scale": …, "offset": …}}``), outputs are plain dicts and NumPy arrays. The
service layer (``app.services.analysis``) loads inputs and stores results.

Every per-scene result carries ``valid_pixel_fraction`` so a statistic computed
from a quarter of the city is never presented like one from all of it.

Scientific notes (see docs/methodology.md):
* LST is the radiative *surface* temperature (Landsat ST_B10 / MODIS LST), not air temperature.
* Sentinel-2 has no thermal band – it is used for NDVI only.
* The UHVI combines within-city relative scores; values are not comparable between cities.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import rasterio
from rasterio.merge import merge
from rasterio.warp import Resampling, reproject
from shapely.geometry import MultiPolygon

from app.gis import indicators as ind
from app.gis import masks, uhvi
from app.gis.grid import AnalysisGrid, boundary_mask, read_physical, to_grid
from app.gis.storage import from_url

#: Plausible LST envelope (°C). Values outside are treated as retrieval failures.
LST_PLAUSIBLE = (-60.0, 80.0)
#: A grid cell gets a value from a scene only if at least this share of it is valid.
MIN_CELL_COVERAGE = 0.5
#: NDVI above which a Landsat pixel counts as "densely vegetated" for the baseline.
BASELINE_NDVI = 0.5
WATER_SCL = 6
WORLDCOVER_BUILT_UP = 50


@dataclass
class SceneResult:
    stats: dict[str, Any]
    grid: np.ndarray          # value per analysis cell, NaN = no data
    coverage: np.ndarray      # share of each cell that had valid pixels (0–1)
    notes: list[str] = field(default_factory=list)


def _path(band: dict[str, Any]) -> str:
    return str(from_url(band["url"]))


def _raw(band: dict[str, Any]) -> tuple[np.ndarray, Any]:
    with rasterio.open(_path(band)) as src:
        return src.read(1), src.profile


def pixel_area_m2(profile: Any, lat: float) -> float:
    t, crs = profile["transform"], rasterio.crs.CRS.from_user_input(profile["crs"])
    if crs.is_geographic:
        return abs(t.a * t.e) * 111_320.0**2 * math.cos(math.radians(lat))
    return abs(t.a * t.e)


def _coverage(valid: np.ndarray, inside: np.ndarray, profile: Any, grid: AnalysisGrid) -> np.ndarray:
    src = np.where(inside, valid.astype(np.float64), np.nan)
    cov = to_grid(src, profile["transform"], profile["crs"], grid)
    return np.nan_to_num(cov, nan=0.0)


def _on_grid(values: np.ndarray, valid: np.ndarray, inside: np.ndarray, profile: Any,
             grid: AnalysisGrid) -> tuple[np.ndarray, np.ndarray]:
    g = to_grid(values, profile["transform"], profile["crs"], grid)
    cov = _coverage(valid, inside, profile, grid)
    g[cov < MIN_CELL_COVERAGE] = np.nan
    return g, cov


def _plausible_lst(lst_c: np.ndarray) -> np.ndarray:
    lo, hi = LST_PLAUSIBLE
    out = lst_c.copy()
    out[(out < lo) | (out > hi)] = np.nan
    return out


# ----------------------------------------------------------------------------- Landsat LST
def landsat_lst(bands: dict[str, Any], boundary: MultiPolygon, grid: AnalysisGrid, *,
                hotspot_k: float = 1.0) -> SceneResult:
    """Landsat 8/9 Collection 2 Level-2 surface temperature (ST_B10) in °C.

    Clouds, cloud shadow, cirrus, dilated cloud and snow are masked with QA_PIXEL.
    The baseline is the median LST of densely vegetated pixels (NDVI ≥ 0.5 from the
    same scene's surface reflectance) inside the city – an intra-urban "green
    reference", so ``mean − baseline`` reads as how much warmer the city surface is
    on average than its vegetated surfaces at the same moment.
    """
    qa, _ = _raw(bands["qa_pixel"])
    clear = masks.landsat_clear(qa)
    st = bands["lwir11"]
    lst_k, prof = read_physical(_path(st), scale=st.get("scale"), offset=st.get("offset"), valid=clear)
    lst = _plausible_lst(ind.kelvin_to_celsius(lst_k))
    inside = boundary_mask(boundary, lst.shape, prof["transform"], prof["crs"])
    lst[~inside] = np.nan
    valid = np.isfinite(lst)

    red_b, nir_b = bands["red"], bands["nir08"]
    red, _ = read_physical(_path(red_b), scale=red_b.get("scale"), offset=red_b.get("offset"), valid=clear)
    nir, _ = read_physical(_path(nir_b), scale=nir_b.get("scale"), offset=nir_b.get("offset"), valid=clear)
    ndvi_l = ind.ndvi(red, nir)

    n_inside = int(inside.sum())
    area = pixel_area_m2(prof, grid_lat(grid))
    hot = ind.hotspot_mask(lst, hotspot_k)
    veg = valid & (ndvi_l >= BASELINE_NDVI)
    baseline = float(np.median(lst[veg])) if veg.sum() >= max(50, 0.01 * valid.sum()) else None

    stats = {**ind.summary(lst), "baseline": baseline,
             "hotspot_area_km2": float(hot.sum() * area / 1e6),
             "hotspot_threshold_c": float(np.nanmean(lst) + hotspot_k * np.nanstd(lst)) if valid.any() else None,
             "valid_pixel_fraction": valid.sum() / n_inside if n_inside else 0.0,
             "pixel_area_m2": area, "time_of_day": "day"}
    g, cov = _on_grid(lst, valid, inside, prof, grid)
    notes = [] if baseline is not None else ["Too few densely vegetated clear pixels for a baseline."]
    return SceneResult(stats, g, cov, notes)


# ----------------------------------------------------------------------------- MODIS LST
def modis_lst(bands: dict[str, Any], boundary: MultiPolygon, grid: AnalysisGrid, *, night: bool,
              hotspot_k: float = 1.0) -> SceneResult:
    """MODIS MOD11A1/MYD11A1 daily LST (~1 km) in °C, QC-filtered (LST error ≤ 2 K).

    QC value 0 means "good quality", so the QC layer's nodata flag is ignored;
    validity comes from the LST layer plus the QC bits.
    """
    lst_b = bands["LST_Night_1km" if night else "LST_Day_1km"]
    qc, _ = _raw(bands["QC_Night" if night else "QC_Day"])
    good = masks.modis_good(qc)
    lst_k, prof = read_physical(_path(lst_b), scale=lst_b.get("scale"), offset=lst_b.get("offset"), valid=good)
    lst = _plausible_lst(ind.kelvin_to_celsius(lst_k))
    inside = boundary_mask(boundary, lst.shape, prof["transform"], prof["crs"])
    lst[~inside] = np.nan
    valid = np.isfinite(lst)
    n_inside = int(inside.sum())
    area = pixel_area_m2(prof, grid_lat(grid))
    hot = ind.hotspot_mask(lst, hotspot_k)
    stats = {**ind.summary(lst), "baseline": None, "hotspot_area_km2": float(hot.sum() * area / 1e6),
             "valid_pixel_fraction": valid.sum() / n_inside if n_inside else 0.0,
             "pixel_area_m2": area, "time_of_day": "night" if night else "day"}
    g, cov = _on_grid(lst, valid, inside, prof, grid)
    return SceneResult(stats, g, cov)


# ----------------------------------------------------------------------------- Sentinel-2 NDVI
def sentinel2_ndvi(bands: dict[str, Any], boundary: MultiPolygon, grid: AnalysisGrid, *, acquired: date,
                   processing_baseline: str | None = None, threshold: float = 0.3) -> SceneResult:
    """NDVI from Sentinel-2 L2A B04/B08 (10 m) with SCL masking.

    Masked: no data, saturated, cloud shadow, cloud (medium/high), cirrus, snow.
    Water (SCL 6) is excluded too: water has low NDVI but is not a "lack of
    vegetation" in the heat sense. Statistics therefore describe land surfaces.
    """
    b4, prof = _raw(bands["B04"])
    b8, _ = _raw(bands["B08"])
    scl_src, scl_prof = _raw(bands["SCL"])
    scl = np.zeros(b4.shape, dtype=np.uint8)
    reproject(scl_src, scl, src_transform=scl_prof["transform"], src_crs=scl_prof["crs"], src_nodata=0,
              dst_transform=prof["transform"], dst_crs=prof["crs"], dst_nodata=0, resampling=Resampling.nearest)
    off = ind.s2_boa_offset(acquired, processing_baseline)
    red = ind.s2_reflectance(b4, off)
    nir = ind.s2_reflectance(b8, off)
    nodata = prof.get("nodata")
    bad = ~masks.s2_clear(scl) | (scl == WATER_SCL) | (red <= 0) | (nir <= 0)
    if nodata is not None:
        bad |= (b4 == nodata) | (b8 == nodata)
    v = ind.ndvi(red, nir)
    v[bad] = np.nan
    inside = boundary_mask(boundary, v.shape, prof["transform"], prof["crs"])
    v[~inside] = np.nan
    valid = np.isfinite(v)
    land = inside & (scl != WATER_SCL)
    n_land = int(land.sum())
    area = pixel_area_m2(prof, grid_lat(grid))
    n_valid = int(valid.sum())
    stats = {**ind.summary(v),
             "vegetation_percentage": float((v[valid] >= threshold).sum() / n_valid * 100) if n_valid else None,
             "low_vegetation_area_km2": float((v[valid] < threshold).sum() * area / 1e6) if n_valid else None,
             "valid_pixel_fraction": n_valid / n_land if n_land else 0.0,
             "threshold": threshold, "boa_offset": off, "pixel_area_m2": area}
    # Coverage relative to land: a riverside cell with clear land pixels still gets an NDVI.
    g = to_grid(v, prof["transform"], prof["crs"], grid)
    cov = _coverage(valid, land, prof, grid)
    g[cov < MIN_CELL_COVERAGE] = np.nan
    return SceneResult(stats, g, cov)


# ----------------------------------------------------------------------------- population & land cover
def population_grid(band: dict[str, Any], grid: AnalysisGrid) -> tuple[np.ndarray, dict[str, Any]]:
    """WorldPop people-per-pixel summed onto the analysis grid (totals preserved).
    Cells with no valid source pixel stay NaN (no data), distinct from 0."""
    pop, prof = read_physical(_path(band))
    pop[pop < 0] = np.nan
    native_total = float(np.nansum(pop))
    dst = np.full(grid.shape, np.nan)
    reproject(pop, dst, src_transform=prof["transform"], src_crs=prof["crs"], src_nodata=np.nan,
              dst_transform=grid.transform, dst_crs=grid.crs, dst_nodata=np.nan, resampling=Resampling.sum)
    has = to_grid(np.isfinite(pop).astype(np.float64), prof["transform"], prof["crs"], grid)
    dst[~(has > 0)] = np.nan
    dst[~grid.inside] = np.nan
    gridded_total = float(np.nansum(dst))
    return dst, {"native_total": native_total, "gridded_total": gridded_total,
                 "total_ratio": gridded_total / native_total if native_total else None}


def builtup_fraction(bands_list: list[dict[str, Any]], grid: AnalysisGrid) -> np.ndarray:
    """Share (0–1) of each cell classified as built-up (ESA WorldCover class 50).
    Several tiles are mosaicked first."""
    paths = [_path(b["map"]) for b in bands_list]
    srcs = [rasterio.open(p) for p in paths]
    try:
        mosaic, transform = merge(srcs, nodata=0)
        crs = srcs[0].crs
    finally:
        for s in srcs:
            s.close()
    lc = mosaic[0]
    built = np.where(lc == 0, np.nan, (lc == WORLDCOVER_BUILT_UP).astype(np.float64))
    return to_grid(built, transform, crs, grid)


# ----------------------------------------------------------------------------- composites & UHVI
def composite(results: list[SceneResult]) -> np.ndarray | None:
    """Per-cell median over scenes (each already restricted to well-covered cells)."""
    if not results:
        return None
    stack = np.stack([r.grid for r in results])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanmedian(stack, axis=0)


@dataclass
class Components:
    H: np.ndarray
    P: np.ndarray
    G: np.ndarray
    B: np.ndarray
    S: np.ndarray
    uhvi: np.ndarray
    classes: np.ndarray       # object array of class labels / None
    method: str = "equal_interval"
    breaks: tuple[float, ...] = uhvi.EQUAL_INTERVAL_BREAKS
    dominant: np.ndarray | None = None   # object array: component contributing most

    def scores(self) -> dict[str, np.ndarray]:
        return {"H": self.H, "P": self.P, "G": self.G, "B": self.B, "S": self.S}


def social_grid(band: dict[str, Any], grid: AnalysisGrid) -> np.ndarray:
    """User-supplied rate/share indicator averaged onto the grid (NaN = no data)."""
    vals, prof = read_physical(_path(band))
    return to_grid(vals, prof["transform"], prof["crs"], grid)


def components(*, lst: np.ndarray | None, ndvi: np.ndarray | None, population: np.ndarray | None,
               builtup: np.ndarray | None, grid: AnalysisGrid, weights: dict[str, float],
               social: np.ndarray | None = None, social_higher_is_worse: bool = True,
               method: str = "equal_interval") -> Components:
    """Normalise inputs to 0–100 and combine them.

    * H – LST, scaled between the city's 2nd and 98th percentile.
    * P – population density (people/km²), same percentile scaling.
    * G – lack of vegetation: NDVI, inverted percentile scaling.
    * B – built-up share of the cell (WorldCover), absolute 0–100 %.
    * S – optional social indicator (e.g. share aged 65+), percentile scaling.
    Missing input for a weighted component → no UHVI for that cell (never 0).
    Classes use ``method`` (equal_interval, quantile or jenks).
    """
    weights = uhvi.validate_weights(weights)
    nan = np.full(grid.shape, np.nan)
    H = ind.percentile_scale(lst) if lst is not None else nan.copy()
    P = ind.percentile_scale(population / grid.cell_area_km2) if population is not None else nan.copy()
    G = ind.percentile_scale(ndvi, invert=True) if ndvi is not None else nan.copy()
    B = np.clip(builtup * 100.0, 0, 100) if builtup is not None else nan.copy()
    S = ind.percentile_scale(social, invert=not social_higher_is_worse) if social is not None else nan.copy()
    for a in (H, P, G, B, S):
        a[~grid.inside] = np.nan
    U = uhvi.compute_uhvi_array({"H": H, "P": P, "G": G, "B": B, "S": S}, weights)
    U[~grid.inside] = np.nan
    breaks = uhvi.class_breaks(U[np.isfinite(U)], method)
    idx = uhvi.classify_array(U, breaks)
    C = np.full(grid.shape, None, dtype=object)
    D = np.full(grid.shape, None, dtype=object)
    contrib = np.stack([weights[k] * np.nan_to_num(a, nan=-1.0) for k, a in
                        (("H", H), ("P", P), ("G", G), ("B", B), ("S", S))])
    for r, c in zip(*np.nonzero(np.isfinite(U)), strict=True):
        C[r, c] = uhvi.CLASSES[idx[r, c]]
        D[r, c] = uhvi.COMPONENTS[int(np.argmax(contrib[:, r, c]))]
    return Components(H, P, G, B, S, U, C, method, breaks, D)


def grid_lat(grid: AnalysisGrid) -> float:
    from pyproj import Transformer

    cx, cy = grid.transform @ (grid.width / 2, grid.height / 2)
    _, lat = Transformer.from_crs(grid.crs, "EPSG:4326", always_xy=True).transform(cx, cy)
    return lat
