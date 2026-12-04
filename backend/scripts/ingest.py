"""Fetch real open data for a city (Stage 5) – run this where you have internet access.

    python -m scripts.ingest --city DEU-DRESDEN
    python -m scripts.ingest --city DEU-DRESDEN --steps boundary,green_spaces
    python -m scripts.ingest --city DEU-DRESDEN --steps satellite --datasets landsat \\
        --start 2025-06-01 --end 2025-08-31 --max-cloud 15
    python -m scripts.ingest --search dresden        # find a city code
    python -m scripts.ingest --city BGD-DHAKA --steps boundary,green_spaces \\
        --boundary-name "Dhaka North City Corporation" --boundary-name "Dhaka South City Corporation"
    python -m scripts.ingest --city DEU-DRESDEN --steps social --social-file districts.gpkg \\
        --social-attribute share_65plus --social-name "Share aged 65+" --social-source "Stadt Dresden 2023"

Sources (all free, no keys): OpenStreetMap Nominatim + Overpass, Microsoft Planetary
Computer STAC (Landsat C2 L2, Sentinel-2 L2A, MODIS LST, ESA WorldCover), WorldPop.
Responses are cached under data/cache/http, rasters are stored as COGs under
GEOHEAT_RASTER_STORAGE_URL. Re-running is safe (idempotent upserts).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date

from sqlalchemy import text

from app.core.middleware import configure_logging
from app.db.session import SessionLocal
from app.gis.sources.http import SourceError
from app.services import ingest

STEPS = ("boundary", "green_spaces", "satellite", "population")
#: Not part of "all": needs a local file the user supplies.
EXTRA_STEPS = ("social",)


def _find_city(db, code_or_id: str):
    col = "id" if code_or_id.isdigit() else "city_code"
    row = db.execute(text(f"SELECT id, name, city_code FROM cities WHERE {col} = :v"),
                     {"v": int(code_or_id) if col == "id" else code_or_id.upper()}).one_or_none()
    if row is None:
        sys.exit(f"City '{code_or_id}' not found. Try: python -m scripts.ingest --search <name>")
    return row


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--city", help="city code (e.g. DEU-DRESDEN) or numeric id")
    p.add_argument("--search", help="list cities matching a name and exit")
    p.add_argument("--steps", default="all", help=f"comma list of {','.join(STEPS)} or 'all'")
    p.add_argument("--datasets", default=",".join(ingest.ALL_DATASETS))
    p.add_argument("--start", type=date.fromisoformat, help="YYYY-MM-DD (default: last hot season)")
    p.add_argument("--end", type=date.fromisoformat)
    p.add_argument("--max-cloud", type=float, default=20.0)
    p.add_argument("--max-scenes", type=int)
    p.add_argument("--population-year", type=int)
    p.add_argument("--population-file", help="use a local WorldPop GeoTIFF instead of downloading")
    b = p.add_argument_group("boundary (step 'boundary')")
    b.add_argument("--boundary-name", action="append", metavar="NAME",
                   help="look up this area instead of the city name; repeat to merge several areas")
    b.add_argument("--boundary-file", help="use a local boundary (GeoJSON/GeoPackage/Shapefile) instead of OSM")
    g = p.add_argument_group("social indicator (step 'social', UHVI component S)")
    g.add_argument("--social-file", help="GeoTIFF, or polygons (.gpkg/.geojson/.shp) with a rate or share")
    g.add_argument("--social-attribute", help="column holding the value (polygon input)")
    g.add_argument("--social-name", help="what it measures, e.g. 'Share aged 65+'")
    g.add_argument("--social-source", help="where it comes from, e.g. 'Zensus 2022, Destatis'")
    g.add_argument("--social-year", type=int)
    g.add_argument("--social-license")
    g.add_argument("--social-lower-is-worse", action="store_true",
                   help="higher values mean LESS vulnerable (e.g. income); default: higher = more vulnerable")
    a = p.parse_args(argv)
    configure_logging("WARNING")

    with SessionLocal() as db:
        if a.search:
            rows = db.execute(text("""SELECT c.city_code, c.name, k.name, c.population FROM cities c
                JOIN countries k ON k.id = c.country_id WHERE c.name_ascii ILIKE :q
                ORDER BY c.population DESC NULLS LAST LIMIT 15"""), {"q": f"%{a.search}%"}).all()
            for r in rows:
                print(f"{r[0]:<28} {r[1]}, {r[2]}  (pop {r[3] or 'n/a'})")
            return 0
        if not a.city:
            p.error("--city is required")
        city = _find_city(db, a.city)
        steps = STEPS if a.steps == "all" else tuple(s.strip() for s in a.steps.split(","))
        bad = set(steps) - set(STEPS) - set(EXTRA_STEPS)
        if bad:
            p.error(f"unknown steps: {bad}")
        if (a.start is None) != (a.end is None):
            p.error("give both --start and --end, or neither")
        if "social" in steps and not (a.social_file and a.social_name and a.social_source):
            p.error("step 'social' needs --social-file, --social-name and --social-source")

        t0 = time.monotonic()
        def progress(msg: str) -> None:
            print(f"[{time.monotonic() - t0:6.1f}s] {msg}", flush=True)

        print(f"Ingesting open data for {city.name} ({city.city_code}, id {city.id}) – steps: {', '.join(steps)}")
        sources = ingest.Sources()
        summary: dict = {}
        failed = False
        for step in steps:
            try:
                if step == "boundary":
                    summary[step] = ingest.ingest_boundary(db, city.id, sources, progress,
                                                           names=a.boundary_name, file=a.boundary_file)
                elif step == "green_spaces":
                    summary[step] = ingest.ingest_green_spaces(db, city.id, sources, progress)
                elif step == "satellite":
                    summary[step] = ingest.ingest_satellite(
                        db, city.id, sources, datasets=tuple(a.datasets.split(",")), start=a.start, end=a.end,
                        max_cloud=a.max_cloud, max_scenes=a.max_scenes, progress=progress)
                elif step == "population":
                    summary[step] = ingest.ingest_population(
                        db, city.id, sources, year=a.population_year, local_file=a.population_file, progress=progress)
                elif step == "social":
                    summary[step] = ingest.ingest_social(
                        db, city.id, path=a.social_file, name=a.social_name, attribute=a.social_attribute,
                        year=a.social_year, source=a.social_source, license=a.social_license,
                        higher_is_more_vulnerable=not a.social_lower_is_worse, progress=progress)
            except (SourceError, ingest.IngestError) as exc:
                db.rollback()
                failed = True
                summary[step] = {"status": "failed", "error": str(exc)}
                progress(f"{step}: FAILED – {exc}")
                if step == "boundary":
                    break
        sources.http.close()

    print("\n=== Summary ===")
    print(json.dumps(summary, indent=2, default=str))
    print("\nNext: open the app, select the city – boundary, green spaces and the data list update automatically.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
