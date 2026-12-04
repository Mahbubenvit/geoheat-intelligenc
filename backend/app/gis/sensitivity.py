"""How much does the UHVI map depend on the chosen weights?

The weights of the index are a judgement, not a measurement. This module tests
that judgement on a finished run (its stored component scores) in two ways:

* **Monte Carlo** – draws many weight vectors from a Dirichlet distribution centred
  on the chosen weights (``concentration`` sets how far they may wander: 50 ≈ ±0.07
  around a weight of 0.4), recomputes and reclassifies every unit, and reports
  - per unit: **class stability** = share of draws that keep its class;
  - overall: Spearman rank correlation with the original ranking, the share of
    units that change class, and how many High/Very High units stay High/Very High.
* **One-at-a-time** – raises and lowers each weight by ``delta`` (others rescaled
  proportionally so the sum stays 1) and reports which component moves the map most.

Pure NumPy; the service layer reads the run and stores ``class_stability``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from app.gis import uhvi

#: Jenks per draw runs on 400 quantile points (≈0.01 s) – breaks differ from the
#: full 2000-point solution by well under one UHVI point.
JENKS_POINTS = 400


def _rank(a: np.ndarray) -> np.ndarray:
    order = np.argsort(a, kind="stable")
    r = np.empty_like(order, dtype=np.float64)
    r[order] = np.arange(a.size, dtype=np.float64)
    return r


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    """Spearman's ρ (ties broken by order – fine for continuous index values)."""
    ra, rb = _rank(a), _rank(b)
    ra -= ra.mean()
    rb -= rb.mean()
    denom = np.sqrt((ra * ra).sum() * (rb * rb).sum())
    return float((ra * rb).sum() / denom) if denom else 1.0


def perturb(weights: Mapping[str, float], component: str, delta: float) -> dict[str, float]:
    """Change one weight by ``delta`` (clipped to 0–1); rescale the others to keep Σ = 1."""
    w = {k: float(weights.get(k, 0.0)) for k in uhvi.COMPONENTS}
    new = min(max(w[component] + delta, 0.0), 1.0)
    rest = 1.0 - w[component]
    out = {}
    for k, v in w.items():
        if k == component:
            out[k] = new
        else:
            out[k] = v / rest * (1.0 - new) if rest > 0 else (1.0 - new) / (len(w) - 1)
    return out


def analyse(scores: Mapping[str, np.ndarray], weights: Mapping[str, float], *, method: str = "equal_interval",
            draws: int = 500, concentration: float = 50.0, delta: float = 0.1, seed: int = 0) -> dict[str, Any]:
    """Return ``{"stability": per-unit array (NaN where unscored), "summary": {...}}``.

    ``scores`` maps component → 1-D array (one value per unit, NaN = missing).
    Only components with a non-zero weight are varied (a zero weight stays zero).
    """
    weights = uhvi.validate_weights(weights)
    base = uhvi.compute_uhvi_array(scores, weights)
    scored = np.isfinite(base)
    n = int(scored.sum())
    if n < 2:
        raise ValueError("At least two scored units are needed for a sensitivity analysis")
    base_breaks = uhvi.class_breaks(base[scored], method)
    base_cls = uhvi.classify_array(base, base_breaks)
    high = scored & (base_cls >= 3)

    active = [k for k in uhvi.COMPONENTS if weights[k] > 0]
    alpha = np.array([weights[k] * concentration for k in active])
    rng = np.random.default_rng(seed)
    same = np.zeros(base.shape)
    rhos, changed, kept_high, max_dev = [], [], [], []
    for wv in rng.dirichlet(alpha, size=draws):
        w = dict.fromkeys(uhvi.COMPONENTS, 0.0) | dict(zip(active, wv.tolist(), strict=True))
        u = uhvi.compute_uhvi_array(scores, w)
        brk = base_breaks if method == "equal_interval" else uhvi.class_breaks(u[scored], method, max_points=JENKS_POINTS)
        cls = uhvi.classify_array(u, brk)
        eq = cls == base_cls
        same += eq
        rhos.append(spearman(base[scored], u[scored]))
        changed.append(float((~eq[scored]).mean()))
        kept_high.append(float((cls[high] >= 3).mean()) if high.any() else np.nan)
        max_dev.append(max(abs(w[k] - weights[k]) for k in active))
    stability = np.where(scored, same / draws, np.nan)

    oat = []
    for k in active + [k for k in uhvi.COMPONENTS if weights[k] == 0 and k in scores and scores[k] is not None
                       and np.isfinite(scores[k]).any()]:
        row: dict[str, Any] = {"component": k, "name": uhvi.COMPONENT_NAMES[k], "weight": weights[k]}
        for sign, label in ((1, "plus"), (-1, "minus")):
            w = perturb(weights, k, sign * delta)
            u = uhvi.compute_uhvi_array(scores, w)
            ok = scored & np.isfinite(u)
            brk = base_breaks if method == "equal_interval" else uhvi.class_breaks(u[ok], method, max_points=JENKS_POINTS)
            cls = uhvi.classify_array(u, brk)
            row[f"changed_share_{label}"] = round(float((cls[ok] != base_cls[ok]).mean()), 4) if ok.any() else None
            row[f"mean_abs_change_{label}"] = round(float(np.abs(u[ok] - base[ok]).mean()), 3) if ok.any() else None
        oat.append(row)
    oat.sort(key=lambda r: -max(r["changed_share_plus"] or 0, r["changed_share_minus"] or 0))

    stab = stability[scored]
    def q(a, p) -> float:
        return round(float(np.nanpercentile(a, p)), 4)

    return {
        "stability": stability,
        "summary": {
            "method": method, "draws": draws, "concentration": concentration, "delta": delta, "seed": seed,
            "weights": weights, "varied_components": active, "scored_units": n,
            "weight_spread_p50": q(max_dev, 50), "weight_spread_p95": q(max_dev, 95),
            "mean_class_stability": round(float(stab.mean()), 4),
            "robust_unit_share": round(float((stab >= 0.8).mean()), 4),
            "unstable_unit_share": round(float((stab < 0.5).mean()), 4),
            "spearman_median": q(rhos, 50), "spearman_p5": q(rhos, 5),
            "changed_class_share_median": q(changed, 50), "changed_class_share_p95": q(changed, 95),
            "high_units": int(high.sum()),
            "high_retained_median": q(kept_high, 50) if high.any() else None,
            "one_at_a_time": oat,
            "most_influential": oat[0]["component"] if oat else None,
        },
    }
