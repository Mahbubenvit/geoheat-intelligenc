"""Stage 5 – real data integration, tested offline with faithful fakes."""

from datetime import date

import httpx
import pytest
import rasterio
from shapely.geometry import MultiPolygon
from sqlalchemy import text

from app.gis.sources import overpass, stac, worldpop
from app.gis.sources.http import SourceError
from app.services import ingest
from app.services.geo import geodesic_area_km2
from tests.ingest_fakes import (
    DRESDEN,
    FakeStac,
    mock_transport,
    nominatim_payload,
    overpass_boundary_handler,
    overpass_payload,
    worldpop_payload,
)
from tests.shared_fixtures import dresden_city_id as _dresden

CITY = MultiPolygon([DRESDEN])


# ----------------------------------------------------------------------------- adapters
def test_default_date_range_follows_hemisphere():
    today = date(2026, 12, 3)
    assert ingest.default_date_range(51.05, today) == (date(2026, 6, 1), date(2026, 8, 31))
    assert ingest.default_date_range(51.05, date(2026, 7, 1)) == (date(2025, 6, 1), date(2025, 8, 31))
    assert ingest.default_date_range(-33.9, today) == (date(2025, 12, 1), date(2026, 2, 28))
    start, end = ingest.default_date_range(1.29, today)  # Singapore: tropics → last 12 months
    assert end == today and (end - start).days == 365


def test_overpass_query_and_parsing():
    q = overpass.build_query(CITY.bounds)
    assert q.startswith("[out:json]") and 'way["leisure"~"^(' in q and q.endswith("out geom;")
    feats = {f.osm_id: f for f in overpass.parse_elements(overpass_payload(), CITY)}
    assert set(feats) == {"way/10", "way/11", "way/12", "relation/20"}  # unclosed, non-green, tiny dropped
    assert feats["way/10"].green_space_type == "park" and feats["way/10"].is_public is True
    assert feats["way/12"].is_public is False                            # access=private
    forest = feats["way/11"]
    assert CITY.buffer(1e-9).contains(forest.geometry)                   # clipped to the city
    wood = feats["relation/20"].geometry
    assert wood.geoms[0].interiors                                       # inner ring kept as a hole


def test_worldpop_lookup_picks_latest_year_and_https(sources):
    r = worldpop.find_population_raster(sources.http, "DEU")
    assert r.year == 2020 and r.doi.startswith("10.5258")
    r19 = worldpop.find_population_raster(sources.http, "DEU", 2019)
    assert r19.url.startswith("https://data.worldpop.org/GIS/")
    with pytest.raises(SourceError):
        worldpop.find_population_raster(sources.http, "DEU", 1999)


def test_find_scenes_filters_and_ranks(rasters):
    fake = FakeStac(rasters)
    scenes, report = stac.find_scenes(fake, stac.DATASETS["landsat"], CITY, start=date(2025, 6, 1),
                                      end=date(2025, 8, 31), max_cloud=20, max_scenes=2)
    # ranked candidates: least cloudy first
    assert [s.id for s in scenes] == ["LC09_L2SP_192025_20250712_02_T1", "LC08_L2SP_192025_20250704_02_T1"]
    assert report["found"] == 6 and report["after_platform_filter"] == 5   # Landsat 7 has no TIRS
    assert report["covering_city"] == 4 and report["below_cloud_limit"] == 3
    assert report["duplicate_passes_skipped"] == 1                       # same Landsat 9 pass, next WRS row
    assert fake.searches[-1] == ("landsat-c2-l2", "2025-06-01/2025-08-31")
    wc, _ = stac.find_scenes(fake, stac.DATASETS["worldcover"], CITY, start=date(2025, 6, 1),
                             end=date(2025, 8, 31), max_cloud=20, max_scenes=4)
    assert [s.id for s in wc] == ["ESA_WorldCover_10m_2021_v200_N51E012"]   # newest year, no date filter
    assert fake.searches[-1] == ("esa-worldcover", None)


# ----------------------------------------------------------------------------- services
def test_boundary_rejects_far_away_matches_and_stores_polygon(db, sources):
    cid = _dresden(db)
    out = ingest.ingest_boundary(db, cid, sources)
    assert out["osm"] == "relation/191645" and 400 < out["area_km2"] < 550  # simplified test outline
    row = db.execute(text("SELECT area_km2, ST_Contains(geometry, location) FROM cities WHERE id = :c"), {"c": cid}).one()
    assert 400 < row[0] < 550 and row[1] is True
    assert db.execute(text("SELECT count(*) FROM analysis_areas WHERE city_id = :c AND area_type = 'city_boundary'"),
                      {"c": cid}).scalar_one() == 1
    ua = sources.calls[0].headers["User-Agent"]
    assert ua.startswith("GeoHeat-Intelligence/")                      # identifying UA (OSM policy)
    ingest.ingest_boundary(db, cid, sources)                           # idempotent: still one system area
    assert db.execute(text("SELECT count(*) FROM analysis_areas WHERE city_id = :c AND area_type = 'city_boundary'"),
                      {"c": cid}).scalar_one() == 1
    assert len(sources.calls) == 1                                     # second call served from cache


def test_boundary_with_no_plausible_polygon_fails_clearly(db, rasters):
    bad = ingest.Sources(http=httpx.Client(transport=mock_transport(nominatim=nominatim_payload()[:2])),
                         _stac=FakeStac(rasters))
    with pytest.raises(SourceError, match="No plausible boundary"):
        ingest.ingest_boundary(db, _dresden(db), bad)


def test_user_agent_identifies_app_and_contact(monkeypatch):
    from app.core.config import get_settings
    from app.gis.sources import http

    assert http.user_agent().startswith("GeoHeat-Intelligence/") and "tests@geoheat.dev" in http.user_agent()
    for placeholder in ("", "your.email@example.com", "not-an-email"):
        monkeypatch.setattr(get_settings(), "contact_email", placeholder)
        assert http.contact_email() is None and "contact" not in http.user_agent()


def test_osm_requests_refused_without_contact(db, sources, monkeypatch):
    from app.core.config import get_settings

    for bad in ("your.email@example.com", "YOUR-REAL-ADDRESS"):
        monkeypatch.setattr(get_settings(), "contact_email", bad)
        lines: list[str] = []
        with pytest.raises(SourceError, match=f"GEOHEAT_CONTACT_EMAIL is '{bad}'"):
            ingest.ingest_boundary(db, _dresden(db), sources, lines.append)
        assert not any("trying Overpass" in line for line in lines)  # config errors don't fall back
    assert sources.calls == []  # nothing was sent to OpenStreetMap


def test_boundary_falls_back_to_overpass_when_nominatim_blocks(db, rasters):
    blocked = httpx.Response(403, text="Access denied. See https://operations.osmfoundation.org/policies/nominatim/")
    src = ingest.Sources(http=httpx.Client(transport=mock_transport(nominatim=blocked, overpass=overpass_boundary_handler())),
                         _stac=FakeStac(rasters))
    lines: list[str] = []
    out = ingest.ingest_boundary(db, _dresden(db), src, lines.append)
    assert out["osm"] == "relation/191645" and "admin_level 6" in out["display_name"]
    assert any("refused access (HTTP 403)" in line and "Overpass" in line for line in lines)
    assert "GeoHeat-Intelligence/0.1.0 (contact: tests@geoheat.dev)" in lines[1]  # UA sent even with a bare client
    assert db.execute(text("SELECT geometry IS NOT NULL FROM cities WHERE id = :c"), {"c": _dresden(db)}).scalar()


def test_boundary_fallback_reports_both_failures(db, rasters):
    blocked = httpx.Response(403, text="Access denied")
    src = ingest.Sources(http=httpx.Client(transport=mock_transport(nominatim=blocked,
                         overpass=overpass_boundary_handler(name="Somewhere Else"))), _stac=FakeStac(rasters))
    with pytest.raises(SourceError, match=r"Nominatim: .*403.* \| Overpass: no administrative area named 'Dresden'"):
        ingest.ingest_boundary(db, _dresden(db), src)


def test_steps_require_a_boundary(db, sources):
    with pytest.raises(ingest.IngestError, match="no boundary yet"):
        ingest.ingest_green_spaces(db, _dresden(db), sources)


def test_green_spaces_replace_previous_osm_rows(db, sources):
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    first = ingest.ingest_green_spaces(db, cid, sources)
    again = ingest.ingest_green_spaces(db, cid, sources)
    assert first["count"] == again["count"] == 4
    n = db.execute(text("SELECT count(*) FROM green_spaces WHERE city_id = :c AND source = 'openstreetmap'"),
                   {"c": cid}).scalar_one()
    assert n == 4
    assert first["by_type"] == {"park": 1, "forest": 2, "allotment": 1}


def test_satellite_ingestion_clips_and_registers_provenance(db, sources, rasters):
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    out = ingest.ingest_satellite(db, cid, sources, start=date(2025, 6, 1), end=date(2025, 8, 31), max_scenes=1)
    ds = out["datasets"]
    assert ds["landsat"]["status"] == "ok" and ds["landsat"]["stored_observations"] == 1
    assert ds["modis"]["stored_observations"] == 2                       # LST_DAY + LST_NIGHT rows
    assert ds["worldcover"]["status"] == "ok"
    assert ds["sentinel2"]["status"] == "ok"

    obs = db.execute(text("""SELECT product_type, satellite_name, scene_id, cloud_percentage, band_information,
                                    metadata, is_sample FROM satellite_observations
                             WHERE city_id = :c AND source_dataset = 'landsat-c2-l2'"""), {"c": cid}).mappings().one()
    assert obs["product_type"] == "LST" and obs["satellite_name"] == "landsat-9" and obs["is_sample"] is False
    assert obs["scene_id"] == "LC09_L2SP_192025_20250712_02_T1" and obs["cloud_percentage"] == 3.1
    lwir = obs["band_information"]["lwir11"]
    assert lwir["scale"] == 0.00341802 and lwir["offset"] == 149.0 and lwir["unit"] == "kelvin"
    assert lwir["crs"] == "EPSG:32633" and lwir["valid_fraction"] > 0.95
    assert obs["metadata"]["coverage_of_city"] >= 0.95
    with rasterio.open(lwir["url"].removeprefix("file://")) as r:      # a real COG, clipped to the city
        assert r.crs.to_epsg() == 32633 and r.width < 1100 and r.nodata == 0
        assert r.profile.get("tiled") and r.scales[0] == pytest.approx(0.00341802)
    assert len(sources.stac.signed) >= 4                                  # every href went through sign()

    # Re-running updates in place (no duplicates)
    ingest.ingest_satellite(db, cid, sources, datasets=("landsat",), start=date(2025, 6, 1),
                            end=date(2025, 8, 31), max_scenes=1)
    assert db.execute(text("SELECT count(*) FROM satellite_observations WHERE city_id = :c "
                           "AND source_dataset = 'landsat-c2-l2'"), {"c": cid}).scalar_one() == 1


def test_scene_with_missing_assets_falls_back_to_next_best(db, sources):
    """The least cloudy Sentinel-2 item lacks SCL: it is reported and the next one is used."""
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    out = ingest.ingest_satellite(db, cid, sources, datasets=("sentinel2",), start=date(2025, 6, 1),
                                  end=date(2025, 8, 31), max_scenes=1)
    s2 = out["datasets"]["sentinel2"]
    assert s2["status"] == "ok" and s2["stored_observations"] == 1
    assert [s["id"] for s in s2["selected"]] == ["S2B_MSIL2A_20250705T101559_R065_T33UVS"]
    assert any("['SCL'] not in item" in e for e in s2["errors"])


def test_no_scenes_in_period_is_explicit(db, sources):
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    out = ingest.ingest_satellite(db, cid, sources, datasets=("landsat",), start=date(2025, 6, 1),
                                  end=date(2025, 8, 31), max_cloud=0.5)
    assert out["datasets"]["landsat"]["status"] == "no_suitable_scenes"


def test_population_ingestion(db, sources):
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    out = ingest.ingest_population(db, cid, sources)
    assert out["year"] == 2020 and 50 < out["resolution_m"] < 100        # 0.001° at 51°N ≈ 70 m
    obs = db.execute(text("SELECT acquisition_date, acquisition_end_date, metadata, band_information "
                          "FROM satellite_observations WHERE id = :i"), {"i": out["observation_id"]}).mappings().one()
    assert obs["acquisition_date"] == date(2020, 1, 1) and obs["metadata"]["license"] == "CC BY 4.0"
    assert obs["band_information"]["population"]["nodata"] == -99999.0


def test_population_downloads_when_server_lacks_range_support(db, rasters, monkeypatch, tmp_path):
    """data.worldpop.org can't serve byte ranges: download once, cache, clip locally."""
    from pathlib import Path

    from app.core.config import get_settings

    url = "https://data.worldpop.org/GIS/Population/Global_2000_2020/2020/DEU/deu_ppp_2020.tif"
    tif = Path(rasters["population"]).read_bytes()
    downloads: list[str] = []

    def serve(request):
        downloads.append(str(request.url))
        return httpx.Response(200, content=tif, headers={"Content-Length": str(len(tif))})

    real_clip = ingest.clip_to_cog

    def clip(src, *a, **kw):
        if str(src).startswith("http"):
            raise SourceError(f"Could not read {src}: Range downloading not supported by this server!")
        return real_clip(src, *a, **kw)

    monkeypatch.setattr(ingest, "clip_to_cog", clip)
    monkeypatch.setattr(get_settings(), "data_cache_dir", tmp_path)
    src = ingest.Sources(http=httpx.Client(transport=mock_transport(
        nominatim=nominatim_payload(), worldpop=worldpop_payload(url), files=serve)), _stac=FakeStac(rasters))
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, src)
    lines: list[str] = []
    out = ingest.ingest_population(db, cid, src, progress=lines.append)
    assert out["year"] == 2020 and out["source"] == url
    assert any("falling back to a full download" in line for line in lines)
    assert list((tmp_path / "downloads").glob("*deu_ppp_2020.tif"))      # cached, no .part left behind
    assert not list((tmp_path / "downloads").glob("*.part"))
    ingest.ingest_population(db, cid, src, progress=lines.append)        # second run reuses the cache
    assert len(downloads) == 1 and any("using cached download" in line for line in lines)


def test_ingest_all_continues_after_optional_failure(db, rasters):
    broken_overpass = httpx.Response(429, text="Too Many Requests")
    src = ingest.Sources(http=httpx.Client(transport=mock_transport(
        nominatim=nominatim_payload(), overpass=broken_overpass, worldpop=worldpop_payload(rasters["population"]))),
        _stac=FakeStac(rasters))
    out = ingest.ingest_all(db, _dresden(db), src, datasets=("worldcover",))
    assert out["failed_steps"] == ["green_spaces"]
    assert "rate limit" in out["steps"]["green_spaces"]["error"]
    assert out["steps"]["satellite"]["status"] == "ok" and out["steps"]["population"]["status"] == "ok"


# ----------------------------------------------------------------------------- API + job
def test_ingest_job_via_api(client, make_user, dresden_id, sources, monkeypatch, db):
    from app.worker.runner import drain

    monkeypatch.setattr(ingest, "Sources", lambda: sources)
    _, h = make_user("analyst")
    r = client.post("/api/analysis/run", headers=h, json={
        "city_id": dresden_id, "job_type": "ingest_all",
        "parameters": {"datasets": ["landsat", "worldcover"], "start_date": "2025-06-01", "end_date": "2025-08-31",
                       "max_scenes": 1}})
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    assert r.json()["parameters"]["datasets"] == ["landsat", "worldcover"]
    drain()
    job = client.get(f"/api/analysis/jobs/{job_id}", headers=h).json()
    assert job["status"] == "succeeded", job
    assert job["result_summary"]["failed_steps"] == []
    assert any("Boundary:" in line for line in job["result_summary"]["progress"])

    city = client.get(f"/api/cities/{dresden_id}").json()
    assert city["has_boundary"] is True and city["boundary"]["type"] == "MultiPolygon"
    kinds = {o["product_type"] for o in city["data_availability"]["observations"]}
    assert {"LST", "LAND_COVER", "POPULATION"} <= kinds
    green = client.get(f"/api/cities/{dresden_id}/green-spaces").json()
    assert green["metadata"]["total"] == 4 and green["metadata"]["is_sample"] is False
    assert client.get(f"/api/analysis/jobs/{job_id}/results", headers=h).status_code == 409


@pytest.mark.parametrize("params", [
    {"start_date": "2025-06-01"},
    {"start_date": "2025-08-01", "end_date": "2025-06-01"},
    {"start_date": "2023-01-01", "end_date": "2025-01-01"},
    {"datasets": ["landsat", "goes"]},
    {"max_cloud": 120},
])
def test_ingest_params_validated(client, make_user, dresden_id, params):
    _, h = make_user("analyst")
    r = client.post("/api/analysis/run", headers=h,
                    json={"city_id": dresden_id, "job_type": "ingest_satellite", "parameters": params})
    assert r.status_code == 422


def test_ingest_requires_analyst(client, make_user, dresden_id):
    _, viewer = make_user("viewer")
    r = client.post("/api/analysis/run", headers=viewer, json={"city_id": dresden_id, "job_type": "ingest_all"})
    assert r.status_code == 403




# ----------------------------------------------------------------------------- boundary overrides (Dhaka case)
def test_boundary_merges_named_areas(db, sources, monkeypatch):
    """A city split into two municipal corporations: the union of both is stored."""
    from shapely.geometry import MultiPolygon, box

    from app.gis.sources import nominatim

    halves = {"North Corp": box(13.65, 51.05, 13.80, 51.10), "South Corp": box(13.65, 51.00, 13.80, 51.05)}

    def fake(client, *, name, country, lat, lon):
        g = MultiPolygon([halves[name]])
        return nominatim.Boundary(geometry=g, osm_type="relation", osm_id=len(name), display_name=f"{name}, x",
                                  area_km2=geodesic_area_km2(g), place_rank=16, source_url=f"https://osm/{name}")

    monkeypatch.setattr(nominatim, "fetch_boundary", fake)
    lines: list[str] = []
    out = ingest.ingest_boundary(db, _dresden(db), sources, lines.append, names=["North Corp", "South Corp"])
    assert out["display_name"] == "North Corp + South Corp"
    expected = geodesic_area_km2(box(13.65, 51.00, 13.80, 51.10))
    assert out["area_km2"] == pytest.approx(expected, rel=0.01)
    stored = db.execute(text("SELECT ST_Area(geometry::geography)/1e6 FROM cities WHERE id = :c"),
                        {"c": _dresden(db)}).scalar_one()
    assert stored == pytest.approx(expected, rel=0.01)
    assert any("'North Corp'" in line for line in lines)


def test_boundary_from_file_and_large_area_note(db, sources, tmp_path):
    import json as _json

    from shapely.geometry import box, mapping

    f = tmp_path / "city.geojson"
    f.write_text(_json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": mapping(box(13.0, 50.8, 14.0, 51.3))}]}))
    lines: list[str] = []
    out = ingest.ingest_boundary(db, _dresden(db), sources, lines.append, file=str(f))
    assert out["display_name"] == "city.geojson" and out["area_km2"] > 1000
    assert any("over 1,000 km²" in line for line in lines)
    area_name = db.execute(text("""SELECT name FROM analysis_areas WHERE city_id = :c AND area_type = 'city_boundary'"""),
                           {"c": _dresden(db)}).scalar_one()
    assert area_name == "City boundary (local file)"
    with pytest.raises(ingest.IngestError, match="not found"):
        ingest.ingest_boundary(db, _dresden(db), sources, file=str(tmp_path / "nope.geojson"))
