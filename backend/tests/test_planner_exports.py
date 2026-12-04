"""Stage 9: priority zones, exports and PDF/JSON reports – on the synthetic city with known answers."""

from __future__ import annotations

import io
import json
import zipfile

import geopandas as gpd
import pytest
from sqlalchemy import text

from app.services import analysis, planner
from tests import analysis_fakes as fk


@pytest.fixture
def analysed(stored_city):
    db, cid = stored_city
    analysis.run_analysis(db, cid)
    return db, cid


# ----------------------------------------------------------------------------- planner
def test_priority_zones_find_the_hot_dense_core(analysed):
    db, cid = analysed
    fc = planner.priority_zones(db, cid)
    meta = fc["metadata"]
    assert meta["selection"] == "top 10 % of cells by UHVI" and meta["run"]["is_sample"] is False
    assert fc["features"], meta
    top = fc["features"][0]["properties"]
    assert top["rank"] == 1 and top["population"] > 0 and top["priority_score"] > 0
    # the zone lies in the hot, built-up east half
    assert top["lon"] > fk.boundary_wgs84().centroid.x
    assert top["mean_lst_c"] >= fk.EAST_LST - 0.5
    assert top["driver"] in ("H", "P", "G", "B") and top["measures"]
    assert all(m["reference"] in planner.REFERENCES.values() for m in top["measures"])
    ranks = [f["properties"]["priority_score"] for f in fc["features"]]
    assert ranks == sorted(ranks, reverse=True)


def test_priority_zones_by_class_and_limits(analysed):
    db, cid = analysed
    by_class = planner.priority_zones(db, cid, top_percent=None)
    assert by_class["metadata"]["selection"] == "cells classed High or Very High"
    many = planner.priority_zones(db, cid, top_percent=40, min_cells=1, limit=1)
    assert len(many["features"]) <= 1 and many["metadata"]["zones_total"] >= len(many["features"])


def test_suggest_measures_adds_second_driver_and_greening():
    cells = [{"ndvi": 0.1}, {"ndvi": 0.15}]
    out = planner.suggest_measures("H", {"H": 10.0, "P": 9.0, "B": 1.0}, cells)
    drivers = [m["driver"] for m in out]
    assert drivers[:3] == ["H", "H", "H"] and "P" in drivers and "G" in drivers
    assert planner.suggest_measures(None, {}, cells) == []


def test_zones_endpoint(client, analysed):
    _, cid = analysed
    r = client.get(f"/api/cities/{cid}/priority-zones", params={"top_percent": 15})
    assert r.status_code == 200 and r.json()["type"] == "FeatureCollection"
    assert client.get(f"/api/cities/{cid}/priority-zones", params={"top_percent": 80}).status_code == 422


def test_zones_for_city_without_run(client):
    cid = client.get("/api/cities/search", params={"q": "tokyo"}).json()[0]["id"]
    body = client.get(f"/api/cities/{cid}/priority-zones").json()
    assert body["features"] == [] and body["metadata"]["run"] is None


# ----------------------------------------------------------------------------- exports
def test_bundle_contents(client, analysed, tmp_path):
    _, cid = analysed
    r = client.get(f"/api/cities/{cid}/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert {"README.txt", "metadata.json", "geoheat.gpkg", "cells.csv", "zones.csv",
            "temperature_per_scene.csv", "vegetation_per_scene.csv", "run.json", "rasters/uhvi.tif"} <= names
    meta = json.loads(z.read("metadata.json"))
    assert meta["run"]["is_sample"] is False and meta["cells"] > 0 and meta["data_sources"]
    readme = z.read("README.txt").decode()
    assert "not air temperature" in readme and "Data sources and licences" in readme
    run = json.loads(z.read("run.json"))
    assert run["scene_selection"] == "all stored" and "LST" in run["scenes_used"]
    (tmp_path / "g.gpkg").write_bytes(z.read("geoheat.gpkg"))
    import pyogrio

    layers = {name for name, _ in pyogrio.list_layers(tmp_path / "g.gpkg")}
    assert {"uhvi_cells", "priority_zones", "city_boundary"} <= layers
    cells = gpd.read_file(tmp_path / "g.gpkg", layer="uhvi_cells")
    assert len(cells) == meta["cells"] and cells.crs.to_epsg() == 4326
    assert cells["lst_day_c"].notna().any() and "dominant_component" in cells.columns
    temps = z.read("temperature_per_scene.csv").decode().splitlines()
    assert temps[0].startswith("observation_date,time_of_day") and len(temps) == 4   # landsat + MODIS day/night


@pytest.mark.parametrize(("fmt", "layer", "ctype"), [
    ("csv", "cells", "text/csv"), ("geojson", "zones", "application/geo+json"),
    ("gpkg", "cells", "application/geopackage+sqlite3"), ("csv", "zones", "text/csv")])
def test_single_layer_exports(client, analysed, fmt, layer, ctype):
    _, cid = analysed
    r = client.get(f"/api/cities/{cid}/export", params={"format": fmt, "layer": layer})
    assert r.status_code == 200 and r.headers["content-type"].startswith(ctype)
    assert f"-{layer}.{fmt}" in r.headers["content-disposition"]
    if fmt == "csv" and layer == "cells":
        header = r.text.splitlines()[0]
        assert header.startswith("id,final_uhvi,classification") and header.endswith(",lat,lon")


def test_export_without_results(client):
    cid = client.get("/api/cities/search", params={"q": "tokyo"}).json()[0]["id"]
    assert client.get(f"/api/cities/{cid}/export").status_code == 404
    assert client.get(f"/api/cities/{cid}/export", params={"format": "csv"}).status_code == 404


# ----------------------------------------------------------------------------- reports
@pytest.mark.parametrize("report_type", ["city_summary", "action_plan"])
def test_pdf_reports_with_maps(client, make_user, analysed, report_type):
    _, cid = analysed
    _, h = make_user("analyst")
    r = client.post("/api/reports/generate", headers=h, json={"city_id": cid, "report_type": report_type})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["report_type"] == report_type
    pdf = client.get(rep["download_url"], headers=h)
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    assert len(pdf.content) > 60_000                  # contains rendered maps
    assert b"DejaVuSans" in pdf.content               # embedded font (km², ≥, σ render)


def test_json_reports(client, make_user, analysed):
    _, cid = analysed
    _, h = make_user("analyst")
    for rt, key in (("city_summary", "findings"), ("action_plan", "priority_zones")):
        rep = client.post("/api/reports/generate", headers=h,
                          json={"city_id": cid, "report_type": rt, "format": "json"}).json()
        body = client.get(rep["download_url"], headers=h).json()
        assert body[key] and body["caveats"]
    summary = client.post("/api/reports/generate", headers=h,
                          json={"city_id": cid, "report_type": "city_summary", "format": "json"}).json()
    findings = client.get(summary["download_url"], headers=h).json()["findings"]
    assert any("NDVI" in f for f in findings) and any("residents" in f for f in findings)


def test_findings_are_computed_not_written():
    from app.services.reports import findings

    stat = {"heat": {"day": {"mean_lst_c": 41.0, "observation_date": "2026-08-15", "hotspot_area_km2": 12.5}}}
    dash = {"run": {"classification_method": "jenks", "sensitivity_tested": False},
            "lst_vs_ndvi": {"regression": {"r": -0.8, "n": 100}, "lst_change_per_0_1_ndvi": -1.5},
            "lst_by_builtup": [], "population_total": 1000.0,
            "by_class": [{"class": "High", "population": 250.0}, {"class": "Low", "population": 750.0}],
            "drivers": [{"name": "Heat exposure", "cells": 3}, {"name": "Population density", "cells": 1}]}
    f = findings(stat, dash)
    assert "41.0 °C" in f[0] and "12.5 km²" in f[0]
    assert any("-1.5 °C" in x for x in f) and any("250" in x and "25 %" in x for x in f)
    assert any("heat exposure" in x and "75 %" in x for x in f)


def test_report_types_validated(client, make_user, dresden_id):
    _, h = make_user("analyst")
    assert client.post("/api/reports/generate", headers=h,
                       json={"city_id": dresden_id, "report_type": "unknown"}).status_code == 422


def test_sample_city_report_is_marked(client, make_user, dresden_id, analysed):
    db, cid = analysed
    db.execute(text("DELETE FROM vulnerability_results WHERE city_id = :c AND NOT is_sample"), {"c": cid})
    db.commit()
    _, h = make_user("analyst")
    rep = client.post("/api/reports/generate", headers=h, json={"city_id": cid, "report_type": "action_plan",
                                                               "format": "json"}).json()
    body = client.get(rep["download_url"], headers=h).json()
    assert body["priority_zones"]["metadata"]["run"]["is_sample"] is True
