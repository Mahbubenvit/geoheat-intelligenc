"""Fixtures shared by several test modules (loaded for every test via conftest.py).

* ``fresh_http_cache`` (autouse) – each test gets its own HTTP response cache;
* ``rasters`` / ``sources`` / ``db`` – offline fakes for Stage 5 ingestion;
* ``stored_city`` – Dresden with the synthetic city's boundary and real-flagged
  observations (Stage 6–9 pipeline tests). Everything real is removed afterwards.
"""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from sqlalchemy import text

from app.services import ingest
from tests import analysis_fakes as fk
from tests.ingest_fakes import (
    FakeStac,
    make_rasters,
    mock_transport,
    nominatim_payload,
    overpass_payload,
    worldpop_payload,
)


@pytest.fixture(autouse=True)
def fresh_http_cache(tmp_path, monkeypatch):
    """Each test gets its own response cache (the cache itself is tested explicitly)."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "http_cache_dir", tmp_path / "http-cache")


@pytest.fixture(scope="module")
def rasters(tmp_path_factory):
    return make_rasters(tmp_path_factory.mktemp("src"))


@pytest.fixture
def sources(rasters):
    calls: list[httpx.Request] = []
    transport = mock_transport(nominatim=nominatim_payload(), overpass=overpass_payload(),
                               worldpop=worldpop_payload(rasters["population"]), calls=calls)
    src = ingest.Sources(http=httpx.Client(transport=transport, headers={"User-Agent": ingest.make_client().headers["User-Agent"]}),
                         _stac=FakeStac(rasters))
    src.calls = calls  # type: ignore[attr-defined]
    yield src
    src.http.close()


@pytest.fixture
def db(seeded_engine):
    """A session on the test DB; everything ingestion writes for Dresden is removed afterwards."""
    from app.db.session import SessionLocal

    session = SessionLocal()
    yield session
    session.rollback()
    session.execute(text("""
        WITH d AS (SELECT id FROM cities WHERE city_code = 'DEU-DRESDEN')
        , a AS (DELETE FROM analysis_areas WHERE city_id IN (SELECT id FROM d) AND area_type = 'city_boundary')
        , g AS (DELETE FROM green_spaces WHERE city_id IN (SELECT id FROM d) AND NOT is_sample)
        , o AS (DELETE FROM satellite_observations WHERE city_id IN (SELECT id FROM d) AND NOT is_sample)
        UPDATE cities SET geometry = NULL WHERE id IN (SELECT id FROM d)"""))
    session.commit()
    session.close()


def dresden_city_id(db) -> int:
    return db.execute(text("SELECT id FROM cities WHERE city_code = 'DEU-DRESDEN'")).scalar_one()


@pytest.fixture
def stored_city(seeded_engine, tmp_path):
    """Dresden gets the synthetic boundary and real (is_sample=false) observations pointing
    at the synthetic rasters; everything real is removed afterwards."""
    from app.db.session import SessionLocal

    files = fk.make_city_rasters(tmp_path / "rasters")
    db = SessionLocal()
    cid = db.execute(text("SELECT id FROM cities WHERE city_code = 'DEU-DRESDEN'")).scalar_one()
    db.execute(text("UPDATE cities SET geometry = ST_Multi(ST_GeomFromText(:g, 4326)) WHERE id = :c"),
               {"g": fk.boundary_wgs84().wkt, "c": cid})
    obs = [("LST", "landsat", "L9-A", date(2026, 8, 15), files["landsat"], 30),
           ("LST_DAY", "modis", "MOD-A", date(2026, 8, 12), files["modis"], 1000),
           ("LST_NIGHT", "modis", "MOD-A", date(2026, 8, 12), files["modis"], 1000),
           ("SURFACE_REFLECTANCE", "sentinel2", "S2-A", date(2026, 8, 15), files["sentinel2"], 10),
           ("POPULATION", "worldpop", "DEU-2020", date(2020, 1, 1), files["population"], 100),
           ("LAND_COVER", "worldcover", "WC-N", date(2021, 1, 1), files["worldcover"][0], 10),
           ("LAND_COVER", "worldcover", "WC-S", date(2021, 1, 1), files["worldcover"][1], 10)]
    for ptype, src, scene, d, bands, res in obs:
        db.execute(text("""
            INSERT INTO satellite_observations (city_id, satellite_name, sensor_name, product_type, scene_id,
                acquisition_date, source_dataset, band_information, spatial_resolution, is_sample)
            VALUES (:c, :sat, 'test', :p, :s, :d, :src, CAST(:b AS jsonb), :r, false)"""),
            {"c": cid, "sat": src, "p": ptype, "s": scene, "d": d, "src": src, "b": json.dumps(bands), "r": res})
    db.commit()
    yield db, cid
    db.rollback()
    db.execute(text("""
        WITH v AS (DELETE FROM vulnerability_results WHERE city_id = :c AND NOT is_sample)
        , p AS (DELETE FROM population_grids WHERE city_id = :c AND NOT is_sample)
        , o AS (DELETE FROM satellite_observations WHERE city_id = :c AND NOT is_sample)
        UPDATE cities SET geometry = NULL WHERE id = :c"""), {"c": cid})
    db.commit()
    db.close()
