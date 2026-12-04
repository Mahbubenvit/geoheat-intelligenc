"""Seed the database with real reference data (and, optionally, sample analysis rows).

    python -m scripts.seed                          # data_sources + countries + cities
    python -m scripts.seed --with-sample-analysis   # + clearly-flagged SAMPLE rows for Dresden
    python -m scripts.seed --purge-sample           # remove every is_sample row

What is real and what is not
----------------------------
* ``data_sources``  – metadata about real datasets (scripts/data_catalog.py).
* ``countries``     – Natural Earth 1:50m Admin-0 polygons (public domain).
* ``cities``        – Natural Earth 1:10m Populated Places: ~7,300 real cities
                      with coordinates and agglomeration population estimates.
                      Boundaries are left NULL; they are fetched from OSM in Stage 5.
* ``--with-sample-analysis`` – SYNTHETIC heat/vegetation/UHVI values for UI
  development only. Every such row has ``is_sample = true``; the API surfaces
  that flag. Real values come from the GIS pipeline (Stage 6).

The script is idempotent: re-running it updates rows in place.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

from shapely.geometry import MultiPolygon, Point, shape
from shapely.strtree import STRtree
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.config import get_settings
from app.db.session import engine
from scripts.data_catalog import DATA_SOURCES

log = logging.getLogger("seed")

COUNTRIES_FILE = "ne_50m_admin_0_countries.geojson"
PLACES_FILE = "ne_10m_populated_places_simple.geojson"
POPULATION_SOURCE = "Natural Earth 10m populated places (pop_max, agglomeration estimate)"
DOWNLOAD_HINT = (
    "Download from https://github.com/nvkelso/natural-earth-vector/tree/master/geojson "
    "into {dir}"
)


# --------------------------------------------------------------------------- helpers
def _load_geojson(cache_dir: Path, name: str) -> list[dict]:
    path = cache_dir / name
    if not path.exists():
        sys.exit(f"Missing {path}. " + DOWNLOAD_HINT.format(dir=cache_dir))
    return json.loads(path.read_text(encoding="utf-8"))["features"]


def slugify(value: str) -> str:
    ascii_ = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]+", "-", ascii_.upper()).strip("-") or "X"


def _as_multipolygon(geom) -> MultiPolygon:
    return geom if isinstance(geom, MultiPolygon) else MultiPolygon([geom])


# --------------------------------------------------------------------------- data sources
def seed_data_sources(conn: Connection) -> int:
    stmt = text(
        """
        INSERT INTO data_sources (name, provider, dataset_name, license, update_frequency,
                                  documentation_url, metadata)
        VALUES (:name, :provider, :dataset_name, :license, :update_frequency,
                :documentation_url, CAST(:metadata AS jsonb))
        ON CONFLICT (name) DO UPDATE SET
            provider = EXCLUDED.provider, dataset_name = EXCLUDED.dataset_name,
            license = EXCLUDED.license, update_frequency = EXCLUDED.update_frequency,
            documentation_url = EXCLUDED.documentation_url, metadata = EXCLUDED.metadata
        """
    )
    conn.execute(stmt, [{**s, "metadata": json.dumps(s["metadata"])} for s in DATA_SOURCES])
    return len(DATA_SOURCES)


# --------------------------------------------------------------------------- countries
def resolve_country_codes(features: list[dict]) -> list[str]:
    """ISO 3166-1 alpha-3 where Natural Earth provides it, else NE's ADM0_A3.

    A dependency can carry its parent's ISO code (e.g. an Australian territory
    tagged AUS); the feature whose own ADM0_A3 equals that code keeps it.
    """
    adm0 = {f["properties"]["ADM0_A3"] for f in features}
    codes = []
    for f in features:
        p = f["properties"]
        iso = p.get("ISO_A3_EH") or "-99"
        if iso == "-99" or (iso in adm0 and iso != p["ADM0_A3"]):
            iso = p["ADM0_A3"]
        codes.append(iso)
    dups = [c for c, n in Counter(codes).items() if n > 1]
    if dups:
        raise ValueError(f"Non-unique country codes after resolution: {dups}")
    return codes


def seed_countries(conn: Connection, features: list[dict]) -> dict[str, int]:
    """Upsert countries; return a map of NE ADM0_A3 -> countries.id."""
    codes = resolve_country_codes(features)
    rows = []
    for f, iso in zip(features, codes, strict=True):
        p = f["properties"]
        geom = shape(f["geometry"])
        if not geom.is_valid:
            from shapely.validation import make_valid

            geom = make_valid(geom)
        rows.append(
            {
                "iso": iso,
                "name": p["NAME"],
                "continent": p["CONTINENT"],
                "wkt": _as_multipolygon(geom).wkt,
            }
        )
    conn.execute(
        text(
            """
            INSERT INTO countries (iso_code, name, continent, geometry)
            VALUES (:iso, :name, :continent, ST_Multi(ST_GeomFromText(:wkt, 4326)))
            ON CONFLICT (iso_code) DO UPDATE SET
                name = EXCLUDED.name, continent = EXCLUDED.continent, geometry = EXCLUDED.geometry
            """
        ),
        rows,
    )
    ids = dict(conn.execute(text("SELECT iso_code, id FROM countries")).all())
    return {f["properties"]["ADM0_A3"]: ids[iso] for f, iso in zip(features, codes, strict=True)}


# --------------------------------------------------------------------------- cities
def seed_cities(
    conn: Connection, places: list[dict], countries: list[dict], adm0_to_id: dict[str, int]
) -> tuple[int, int]:
    """Upsert cities. Country is resolved by code, falling back to the containing
    (or nearest, ≤ 0.5°) country polygon when NE codes disagree between layers."""
    polys = [shape(f["geometry"]) for f in countries]
    poly_ids = [adm0_to_id[f["properties"]["ADM0_A3"]] for f in countries]
    tree = STRtree(polys)

    iso_by_id = dict(conn.execute(text("SELECT id, iso_code FROM countries")).all())
    # Larger cities first so they receive the short, stable code (e.g. DEU-DRESDEN).
    places = sorted(places, key=lambda f: -(f["properties"].get("pop_max") or 0))
    used_codes: set[str] = set()
    rows, skipped = [], 0
    for f in places:
        p = f["properties"]
        country_id = adm0_to_id.get(p["adm0_a3"])
        if country_id is None:
            pt = Point(p["longitude"], p["latitude"])
            hits = list(tree.query(pt, predicate="intersects"))
            if not hits:
                nearest = tree.nearest(pt)
                hits = [nearest] if polys[nearest].distance(pt) <= 0.5 else []
            if not hits:
                skipped += 1
                log.warning("No country for %s (%s)", p["name"], p["adm0_a3"])
                continue
            country_id = poly_ids[hits[0]]

        base = f"{iso_by_id[country_id]}-{slugify(p['nameascii'] or p['name'])}"[:50]
        code = base if base not in used_codes else f"{base}-{p['ne_id']}"
        used_codes.add(code)
        pop = p.get("pop_max")
        rows.append(
            {
                "country_id": country_id,
                "name": p["name"],
                "name_ascii": p["nameascii"] or p["name"],
                "admin1": p.get("adm1name"),
                "code": code,
                # Missing / non-positive population is unknown, not zero.
                "population": int(pop) if pop and pop > 0 else None,
                "population_source": POPULATION_SOURCE if pop and pop > 0 else None,
                "lat": p["latitude"],
                "lon": p["longitude"],
                "source_id": str(p["ne_id"]),
            }
        )

    conn.execute(
        text(
            """
            INSERT INTO cities (country_id, name, name_ascii, admin1_name, city_code, population,
                                population_source, latitude, longitude, source, source_id)
            VALUES (:country_id, :name, :name_ascii, :admin1, :code, :population,
                    :population_source, :lat, :lon, 'natural_earth', :source_id)
            ON CONFLICT (source, source_id) DO UPDATE SET
                country_id = EXCLUDED.country_id, name = EXCLUDED.name,
                name_ascii = EXCLUDED.name_ascii, admin1_name = EXCLUDED.admin1_name,
                population = EXCLUDED.population, population_source = EXCLUDED.population_source,
                latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude
            """
        ),
        rows,
    )
    return len(rows), skipped


# --------------------------------------------------------------------------- entry point
def run(with_sample: bool = False, purge_sample: bool = False) -> dict[str, int]:
    from scripts import sample_data

    settings = get_settings()
    summary: dict[str, int] = {}
    with engine.begin() as conn:
        if purge_sample:
            summary["sample_rows_deleted"] = sample_data.purge(conn)
            return summary

        countries = _load_geojson(settings.data_cache_dir, COUNTRIES_FILE)
        places = _load_geojson(settings.data_cache_dir, PLACES_FILE)

        summary["data_sources"] = seed_data_sources(conn)
        adm0_to_id = seed_countries(conn, countries)
        summary["countries"] = len(countries)
        summary["cities"], summary["cities_skipped"] = seed_cities(conn, places, countries, adm0_to_id)

        if with_sample:
            summary.update(sample_data.seed_dresden(conn))
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--with-sample-analysis", action="store_true",
                        help="also insert SYNTHETIC analysis rows for Dresden (is_sample = true)")
    parser.add_argument("--purge-sample", action="store_true", help="delete all is_sample rows and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    summary = run(with_sample=args.with_sample_analysis, purge_sample=args.purge_sample)
    for k, v in summary.items():
        log.info("%-24s %s", k, v)


if __name__ == "__main__":
    main()
