"""Urban Heat Vulnerability Index – pure functions (no database, no I/O).

UHVI = w_H·H + w_P·P + w_G·G + w_B·B [+ w_S·S], each component normalised to 0–100.

S (social sensitivity, e.g. share of residents aged 65+) is optional: its weight
defaults to 0 and it is only used when a real indicator was imported for the city.

The default weights (0.40, 0.30, 0.20, 0.10) are an *initial conceptual
model*, not a validated one. Weights are a parameter of every run and are
stored with every result row together with ``model_version``.

Missing data policy: if any component with a non-zero weight is missing, the
index for that unit is ``None`` (no class) rather than computed from the
remaining components – renormalising silently would change what the index
means from cell to cell.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Mapping, Sequence

import numpy as np

CORE_COMPONENTS = ("H", "P", "G", "B")
COMPONENTS = (*CORE_COMPONENTS, "S")
COMPONENT_NAMES = {"H": "Heat exposure", "P": "Population density", "G": "Lack of vegetation",
                   "B": "Built-up surface", "S": "Social sensitivity"}
DEFAULT_WEIGHTS: dict[str, float] = {"H": 0.40, "P": 0.30, "G": 0.20, "B": 0.10, "S": 0.0}
#: Named weightings offered in the UI/API. None is validated – they are starting points.
PRESETS: dict[str, dict[str, float]] = {
    "default": DEFAULT_WEIGHTS,
    "equal": {"H": 0.25, "P": 0.25, "G": 0.25, "B": 0.25, "S": 0.0},
    "heat_focused": {"H": 0.60, "P": 0.20, "G": 0.10, "B": 0.10, "S": 0.0},
    "with_social": {"H": 0.35, "P": 0.20, "G": 0.15, "B": 0.10, "S": 0.20},
}
CLASSES = ("Very Low", "Low", "Moderate", "High", "Very High")
#: Equal-interval upper bounds on the 0–100 scale.
EQUAL_INTERVAL_BREAKS = (20.0, 40.0, 60.0, 80.0)
CLASSIFICATION_METHODS = ("equal_interval", "quantile", "jenks")


def validate_weights(weights: Mapping[str, float]) -> dict[str, float]:
    """H, P, G and B are required; S is optional (default 0). Returns all five."""
    missing = set(CORE_COMPONENTS) - set(weights)
    if missing:
        raise ValueError(f"missing weight(s): {sorted(missing)}")
    unknown = set(weights) - set(COMPONENTS)
    if unknown:
        raise ValueError(f"unknown component(s): {sorted(unknown)}")
    w = {k: float(weights.get(k, 0.0) or 0.0) for k in COMPONENTS}
    if any(v < 0 or not math.isfinite(v) for v in w.values()):
        raise ValueError("weights must be finite and non-negative")
    if not math.isclose(sum(w.values()), 1.0, abs_tol=1e-6):
        raise ValueError(f"weights must sum to 1 (got {sum(w.values()):.6f})")
    return w


def minmax_normalise(values: Sequence[float | None], invert: bool = False) -> list[float | None]:
    """Scale to 0–100 over the non-missing values; None stays None.
    A constant input maps to 50 (no contrast, not zero risk)."""
    present = [v for v in values if v is not None and math.isfinite(v)]
    if not present:
        return [None] * len(values)
    lo, hi = min(present), max(present)
    out: list[float | None] = []
    for v in values:
        if v is None or not math.isfinite(v):
            out.append(None)
        elif hi == lo:
            out.append(50.0)
        else:
            s = (v - lo) / (hi - lo) * 100.0
            out.append(100.0 - s if invert else s)
    return out


def compute_uhvi(scores: Mapping[str, float | None], weights: Mapping[str, float]) -> float | None:
    total = 0.0
    for k in COMPONENTS:
        w = weights.get(k, 0.0)
        v = scores.get(k)
        if w == 0:
            continue
        if v is None:
            return None
        if not 0 <= v <= 100:
            raise ValueError(f"component {k}={v} outside 0–100")
        total += w * v
    return round(min(max(total, 0.0), 100.0), 4)


def classify(uhvi: float | None, breaks: Iterable[float] = EQUAL_INTERVAL_BREAKS) -> str | None:
    if uhvi is None:
        return None
    for upper, label in zip(breaks, CLASSES, strict=False):
        if uhvi < upper:
            return label
    return CLASSES[-1]


# ----------------------------------------------------------------------------- vectorised
def compute_uhvi_array(scores: Mapping[str, np.ndarray | None], weights: Mapping[str, float]) -> np.ndarray:
    """Vectorised :func:`compute_uhvi`: NaN where any weighted component is NaN or absent."""
    shape = next(a.shape for a in scores.values() if a is not None)
    total = np.zeros(shape, dtype=np.float64)
    for k in COMPONENTS:
        w = weights.get(k, 0.0)
        if w == 0:
            continue
        a = scores.get(k)
        if a is None:
            return np.full(shape, np.nan)
        total = total + w * a
    return np.clip(total, 0.0, 100.0)


def dominant_component(scores: Mapping[str, float | None], weights: Mapping[str, float]) -> str | None:
    """The component contributing most (w·score) to a unit's UHVI – what drives it."""
    contrib = {k: weights.get(k, 0.0) * v for k, v in scores.items()
               if v is not None and weights.get(k, 0.0) > 0 and math.isfinite(v)}
    return max(contrib, key=contrib.get) if contrib else None  # type: ignore[arg-type]


# ----------------------------------------------------------------------------- class breaks
def class_breaks(values: Iterable[float | None], method: str = "equal_interval", k: int = 5,
                 *, max_points: int = 2000) -> tuple[float, ...]:
    """Upper bounds of the first k−1 classes (a value < break[i] is in class i).

    * ``equal_interval`` – fixed 20/40/60/80 on the 0–100 scale: comparable between runs.
    * ``quantile``       – each class holds ~20 % of the units: shows relative ranking.
    * ``jenks``          – Fisher–Jenks natural breaks: minimises within-class variance.
    Quantile and Jenks breaks depend on the run's own distribution.
    """
    if method == "equal_interval":
        return EQUAL_INTERVAL_BREAKS
    v = np.asarray([x for x in values if x is not None and math.isfinite(x)], dtype=np.float64)
    if v.size == 0:
        return EQUAL_INTERVAL_BREAKS
    if method == "quantile":
        return tuple(float(q) for q in np.quantile(v, np.arange(1, k) / k))
    if method == "jenks":
        return fisher_jenks(v, k, max_points=max_points)
    raise ValueError(f"unknown classification method '{method}' (use one of {CLASSIFICATION_METHODS})")


def fisher_jenks(values: np.ndarray, k: int = 5, max_points: int = 2000) -> tuple[float, ...]:
    """Optimal 1-D classification (Fisher 1958) by dynamic programming, O(k·n²).

    Larger inputs are reduced to ``max_points`` evenly spaced quantiles first, which
    keeps the distribution's shape and makes the result deterministic.
    """
    x = np.sort(values.astype(np.float64))
    if x.size > max_points:
        x = np.quantile(x, np.linspace(0, 1, max_points))
    n = x.size
    if n <= k:
        uniq = np.unique(x)
        mids = [(a + b) / 2 for a, b in itertools.pairwise(uniq)]
        return tuple(float(m) for m in (mids + [float(x[-1])] * k)[: k - 1])
    s1 = np.concatenate([[0.0], np.cumsum(x)])
    s2 = np.concatenate([[0.0], np.cumsum(x * x)])

    def ssd(i: np.ndarray, j: int) -> np.ndarray:  # sum of squared deviations of x[i..j-1]
        m = j - i
        return s2[j] - s2[i] - (s1[j] - s1[i]) ** 2 / m

    cost = np.full((k + 1, n + 1), np.inf)
    arg = np.zeros((k + 1, n + 1), dtype=np.int64)
    cost[0, 0] = 0.0
    for c in range(1, k + 1):
        for j in range(c, n + 1):
            i = np.arange(c - 1, j)                   # last class is x[i..j-1]
            total = cost[c - 1, i] + ssd(i, j)
            best = int(np.argmin(total))
            cost[c, j] = total[best]
            arg[c, j] = i[best]
    starts, j = [], n
    for c in range(k, 0, -1):
        i = arg[c, j]
        starts.append(i)
        j = i
    starts = sorted(starts)[1:]                      # first index of classes 2..k
    return tuple(float((x[i - 1] + x[i]) / 2) for i in starts)


def classify_array(values: np.ndarray, breaks: Sequence[float]) -> np.ndarray:
    """Class index 0..k−1 per value (−1 for NaN), consistent with :func:`classify`."""
    idx = np.searchsorted(np.asarray(breaks, dtype=np.float64), values, side="right")
    return np.where(np.isfinite(values), idx, -1)
