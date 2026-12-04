"""Physical conversions and indicator scaling (pure NumPy; NaN = no data)."""

from __future__ import annotations

from datetime import date

import numpy as np

KELVIN = 273.15
#: Sentinel-2 L2A from processing baseline 04.00 (operational 2022-01-25) adds a
#: radiometric offset: reflectance = (DN + BOA_ADD_OFFSET) / 10000, offset = −1000.
S2_OFFSET_START = date(2022, 1, 25)
S2_QUANTIFICATION = 10_000.0


def to_physical(dn: np.ndarray, scale: float | None, offset: float | None) -> np.ndarray:
    return dn.astype(np.float64) * (scale if scale is not None else 1.0) + (offset or 0.0)


def kelvin_to_celsius(k: np.ndarray) -> np.ndarray:
    return k - KELVIN


def s2_boa_offset(acquired: date, processing_baseline: str | float | None = None) -> float:
    """−1000 for processing baseline ≥ 04.00, else 0. Falls back to the acquisition date."""
    if processing_baseline not in (None, ""):
        try:
            return -1000.0 if float(processing_baseline) >= 4.0 else 0.0
        except (TypeError, ValueError):
            pass
    return -1000.0 if acquired >= S2_OFFSET_START else 0.0


def s2_reflectance(dn: np.ndarray, boa_offset: float) -> np.ndarray:
    return (dn.astype(np.float64) + boa_offset) / S2_QUANTIFICATION


def ndvi(red: np.ndarray, nir: np.ndarray) -> np.ndarray:
    """(NIR − Red) / (NIR + Red); NaN where undefined; clipped to [−1, 1]."""
    with np.errstate(divide="ignore", invalid="ignore"):
        v = (nir - red) / (nir + red)
    v[~np.isfinite(v)] = np.nan
    return np.clip(v, -1.0, 1.0)


def percentile_scale(values: np.ndarray, low: float = 2, high: float = 98, invert: bool = False) -> np.ndarray:
    """Robust 0–100 scaling within the city: the 2nd percentile → 0, 98th → 100,
    clipped. NaN stays NaN. A constant field maps to 50 (no contrast ≠ no risk)."""
    out = np.full(values.shape, np.nan)
    finite = np.isfinite(values)
    if not finite.any():
        return out
    lo, hi = np.percentile(values[finite], [low, high])
    if hi <= lo:
        out[finite] = 50.0
        return out
    scaled = np.clip((values[finite] - lo) / (hi - lo), 0.0, 1.0) * 100.0
    out[finite] = 100.0 - scaled if invert else scaled
    return out


def summary(values: np.ndarray) -> dict[str, float | None]:
    v = values[np.isfinite(values)]
    if v.size == 0:
        return {"mean": None, "min": None, "max": None, "median": None, "std": None}
    return {"mean": float(v.mean()), "min": float(v.min()), "max": float(v.max()),
            "median": float(np.median(v)), "std": float(v.std())}


def hotspot_mask(lst: np.ndarray, k: float = 1.0) -> np.ndarray:
    """Surface urban heat hotspots: pixels hotter than the city mean + k·σ."""
    finite = np.isfinite(lst)
    if finite.sum() < 2:
        return np.zeros(lst.shape, dtype=bool)
    thr = lst[finite].mean() + k * lst[finite].std()
    return finite & (lst > thr)
