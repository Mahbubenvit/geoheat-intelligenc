"""Fill in year-round satellite history (numbers only) for "Browse by date".

    python -m scripts.backfill --city DEU-DRESDEN                      # last 12 months
    python -m scripts.backfill --city DEU-DRESDEN --start 2023-01-01 --end 2023-12-31

Maps, the vulnerability index and the AI model are not changed. Safe to stop and re-run.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import text

from app.db.session import SessionLocal
from app.gis.sources.http import SourceError
from app.services import history, ingest


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--city", required=True, help="city code, e.g. DEU-DRESDEN")
    p.add_argument("--start", type=date.fromisoformat, help="YYYY-MM-DD (default: 12 months before end)")
    p.add_argument("--end", type=date.fromisoformat, help="YYYY-MM-DD (default: today)")
    p.add_argument("--max-cloud", type=float, default=history.MAX_CLOUD)
    p.add_argument("--limit", type=int, help="measure at most this many passes (newest first)")
    a = p.parse_args(argv)
    end = a.end or datetime.now(UTC).date()
    start = a.start or end - timedelta(days=365)

    t0 = time.time()
    sources = ingest.Sources()
    try:
        with SessionLocal() as db:
            city_id = db.execute(text("SELECT id FROM cities WHERE city_code = :c"), {"c": a.city}).scalar_one_or_none()
            if city_id is None:
                sys.exit(f"Unknown city code {a.city}")
            counts = history.backfill(db, city_id, sources, start=start, end=end, max_cloud=a.max_cloud,
                                      limit=a.limit, progress=lambda m: print(m, flush=True))
    except (SourceError, ingest.IngestError) as exc:
        sys.exit(str(exc))
    finally:
        sources.http.close()
    print(f"Done in {(time.time() - t0) / 60:.1f} min: {counts}")


if __name__ == "__main__":
    main()
