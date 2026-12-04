"""Run the GIS analysis (Stage 6) and weight sensitivity test (Stage 7) for a city.

    python -m scripts.analyze --city DEU-DRESDEN
    python -m scripts.analyze --city DEU-DRESDEN --resolution 500 --weights 0.5,0.2,0.2,0.1
    python -m scripts.analyze --city DEU-DRESDEN --method jenks --sensitivity
    python -m scripts.analyze --city DEU-DRESDEN --preset with_social     # needs a social indicator
    python -m scripts.analyze --city DEU-DRESDEN --sensitivity-only       # test the latest run

Reads the rasters ingested by ``scripts.ingest`` (real data only), stores
temperature/vegetation statistics, the population grid and one UHVI row per grid
cell, and writes GeoTIFF + GeoJSON exports next to the rasters. Same code as the
``full`` job submitted through the API (POST /api/analysis/run).
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from app.core.middleware import configure_logging
from app.db.session import SessionLocal
from app.gis import uhvi
from app.services import analysis
from scripts.ingest import _find_city


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--city", required=True, help="city code (e.g. DEU-DRESDEN) or numeric id")
    p.add_argument("--resolution", type=float, default=250.0, help="grid cell size in metres (default 250)")
    p.add_argument("--weights", help="H,P,G,B[,S] weights summing to 1 (default 0.4,0.3,0.2,0.1)")
    p.add_argument("--preset", choices=sorted(uhvi.PRESETS), help="named weighting instead of --weights")
    p.add_argument("--method", choices=uhvi.CLASSIFICATION_METHODS, default="equal_interval",
                   help="class breaks: equal_interval (20/40/60/80), quantile or jenks")
    p.add_argument("--sensitivity", action="store_true", help="test weight robustness after the analysis")
    p.add_argument("--sensitivity-only", action="store_true", help="only test the latest stored run")
    p.add_argument("--draws", type=int, default=500, help="Monte Carlo weight draws (default 500)")
    p.add_argument("--model-version", default=analysis.MODEL_VERSION)
    p.add_argument("--hotspot-k", type=float, default=1.0)
    p.add_argument("--ndvi-threshold", type=float, default=0.3)
    p.add_argument("--json", action="store_true", help="print the full result summary as JSON")
    a = p.parse_args(argv)
    configure_logging("WARNING")

    weights = uhvi.PRESETS[a.preset] if a.preset else None
    if a.weights:
        try:
            vals = [float(x) for x in a.weights.split(",")]
            if len(vals) not in (4, 5):
                raise ValueError("give 4 (H,P,G,B) or 5 (H,P,G,B,S) numbers")
            weights = uhvi.validate_weights(dict(zip(uhvi.COMPONENTS, vals, strict=False)))
        except ValueError as exc:
            sys.exit(f"--weights: {exc}")

    t0 = time.time()
    with SessionLocal() as db:
        city = _find_city(db, a.city)
        def say(m: str) -> None:
            print("  " + m)

        result = None
        if not a.sensitivity_only:
            print(f"Analysing {city.name} ({city.city_code})")
            try:
                result = analysis.run_analysis(db, city.id, resolution_m=a.resolution, weights=weights,
                                               model_version=a.model_version, hotspot_k=a.hotspot_k,
                                               ndvi_threshold=a.ndvi_threshold, classification_method=a.method,
                                               progress=say)
            except analysis.AnalysisError as exc:
                sys.exit(f"Analysis failed: {exc}")
        sens = None
        if a.sensitivity or a.sensitivity_only:
            print(f"Testing weight sensitivity for {city.name}")
            try:
                sens = analysis.run_sensitivity(db, city.id, draws=a.draws, progress=say)
            except analysis.AnalysisError as exc:
                sys.exit(f"Sensitivity analysis failed: {exc}")
    if a.json:
        print(json.dumps({"analysis": result, "sensitivity": sens}, indent=2, default=str))
    else:
        if result:
            u = result["uhvi"]
            print(f"\nUHVI {u['model_version']} ({u['classification_method']}, breaks {u['class_breaks']}): "
                  f"{u['scored_units']}/{u['units']} cells scored, mean {u['mean']}")
            for cls in (*uhvi.CLASSES, "No data"):
                if cls in u["class_counts"]:
                    print(f"  {cls:<10} {u['class_counts'][cls]}")
            drivers = ", ".join(f"{uhvi.COMPONENT_NAMES[k]} {n}" for k, n in
                                sorted(u["dominant_components"].items(), key=lambda kv: -kv[1]))
            print(f"Main driver per cell: {drivers}")
            print("Exports:")
            for name, url in result["exports"].items():
                print(f"  {name:<18} {url}")
        if sens:
            print(f"\nWeight sensitivity ({sens['draws']} draws, weights vary ±{sens['weight_spread_p50']:.2f} typically):")
            print(f"  cells keeping their class: {sens['mean_class_stability']:.0%} on average; "
                  f"{sens['robust_unit_share']:.0%} keep it in ≥80 % of draws")
            print(f"  ranking vs. original: Spearman ρ median {sens['spearman_median']:.3f} (5th pct {sens['spearman_p5']:.3f})")
            if sens["high_retained_median"] is not None:
                print(f"  High/Very High cells that stay High/Very High: {sens['high_retained_median']:.0%}")
            print("  one weight ±0.1 → share of cells changing class:")
            for r in sens["one_at_a_time"]:
                print(f"    {r['name']:<20} +{r['changed_share_plus']:.0%} / −{r['changed_share_minus']:.0%}")
    print(f"Done in {time.time() - t0:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
