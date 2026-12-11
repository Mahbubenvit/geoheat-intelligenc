"""Train and test the surface-temperature model for a city, and save the report the app shows
under "AI Temperature Model". The database is only read.

    pip install -r requirements-ml.txt
    python -m scripts.train_lst_model --city DEU-DRESDEN

Re-run it after re-analysing the city.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

from app.db.session import SessionLocal
from app.services import lst_model


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--city", required=True, help="city code, e.g. DEU-DRESDEN")
    p.add_argument("--block-km", type=float, default=2.0, help="size of the unseen test blocks")
    a = p.parse_args(argv)

    with SessionLocal() as db:
        city_id = db.execute(text("SELECT id FROM cities WHERE city_code = :c"), {"c": a.city}).scalar_one_or_none()
        if city_id is None:
            sys.exit(f"Unknown city code {a.city}")
        try:
            r = lst_model.train(db, city_id, block_km=a.block_km)
        except lst_model.ModelError as exc:
            sys.exit(str(exc))

    print(f"{a.city}: {r['cells_used']} of {r['cells_total']} cells have all values. "
          f"LST mean {r['lst_mean_c']:.1f} °C, spread (sd) {r['lst_sd_c']:.1f} °C")
    print(f"\nTested on unseen {r['block_km']:g} km blocks ({r['folds']} folds):")
    print(f"  {'model':<40}{'R²':>7}{'RMSE °C':>10}{'MAE °C':>9}")
    for m in r["models"]:
        print(f"  {m['name']:<40}{m['r2']:>7.2f}{m['rmse_c']:>10.2f}{m['mae_c']:>9.2f}")
    print("\nInfluence on predictions (drop in R² when shuffled; related inputs share influence):")
    for f in r["importance"]:
        print(f"  {f['label']:<38}{f['r2_drop']:>7.3f}")
    print(f"\nSaved {lst_model.report_path(a.city)}")


if __name__ == "__main__":
    main()
