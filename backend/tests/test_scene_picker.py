"""Scene picker: list passes, download chosen scenes, analyse only those."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text

from app.gis.sources import stac
from app.services import analysis, ingest
from tests.ingest_fakes import DRESDEN
from tests.shared_fixtures import dresden_city_id as _dresden

LS9 = "LC09_L2SP_192025_20250712_02_T1"
LS8 = "LC08_L2SP_192025_20250704_02_T1"


def test_list_passes_shows_every_pass_once_without_cloud_filter(sources):
    from shapely.geometry import MultiPolygon

    passes = stac.list_passes(sources.stac, stac.DATASETS["landsat"], MultiPolygon([DRESDEN]),
                              start=date(2025, 7, 1), end=date(2025, 7, 31))
    ids = [p["id"] for p in passes]
    assert [p["date"] for p in passes] == sorted(p["date"] for p in passes)
    assert "LE07_cloudless_but_ETM" not in ids                     # Landsat 7 not supported
    assert sum(p["date"] == "2025-07-12" for p in passes) == 1      # adjacent WRS rows = one pass
    cloudy = next(p for p in passes if p["id"] == "LC08_cloudy")
    assert cloudy["cloud_cover"] == 75.0 and cloudy["usable"] is True  # shown; the person decides
    assert next(p for p in passes if p["id"] == "LC08_edge")["usable"] is False
    with pytest.raises(ValueError, match="static"):
        stac.list_passes(sources.stac, stac.DATASETS["worldcover"], MultiPolygon([DRESDEN]),
                         start=date(2025, 1, 1), end=date(2025, 12, 31))


def test_download_exactly_the_chosen_scenes(db, sources):
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    out = ingest.ingest_selected_scenes(db, cid, sources, dataset="landsat", scene_ids=[LS8, "nope_123"])
    assert out["downloaded"] == 1 and out["errors"] == ["nope_123: not found in landsat-c2-l2"]
    stored = db.execute(text("""SELECT scene_id FROM satellite_observations
                                WHERE city_id = :c AND NOT is_sample AND product_type = 'LST'"""), {"c": cid}).scalars().all()
    assert stored == [LS8]
    again = ingest.ingest_selected_scenes(db, cid, sources, dataset="landsat", scene_ids=[LS8, LS9])
    assert again["already_stored"] == [LS8] and again["downloaded"] == 1
    edge = ingest.ingest_selected_scenes(db, cid, sources, dataset="landsat", scene_ids=["LC08_edge"])
    assert edge["status"] == "failed" and "covers only" in edge["errors"][0]


def test_analysis_uses_only_chosen_scenes(db, sources):
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    ingest.ingest_selected_scenes(db, cid, sources, dataset="landsat", scene_ids=[LS8, LS9])
    ingest.ingest_selected_scenes(db, cid, sources, dataset="sentinel2", scene_ids=["S2B_MSIL2A_20250705T101559_R065_T33UVS"])
    out = analysis.run_analysis(db, cid, resolution_m=1000, scene_ids=[LS9])
    assert [s["id"] for s in out["scenes_used"]["LST"]] == [LS9]
    assert len(out["scenes_used"]["SURFACE_REFLECTANCE"]) == 1       # not listed → all kept
    assert out["scene_selection"] == "chosen"
    everything = analysis.run_analysis(db, cid, resolution_m=1000)
    assert len(everything["scenes_used"]["LST"]) == 2 and everything["scene_selection"] == "all stored"
    with pytest.raises(analysis.AnalysisError, match="not downloaded"):
        analysis.run_analysis(db, cid, resolution_m=1000, scene_ids=["LC08_cloudy"])
    db.execute(text("DELETE FROM vulnerability_results WHERE city_id = :c AND NOT is_sample"), {"c": cid})
    db.commit()


def test_scenes_endpoint(client, make_user, db, sources, monkeypatch):
    cid = _dresden(db)
    _, viewer = make_user("viewer")
    _, h = make_user("analyst")
    assert client.get(f"/api/cities/{cid}/scenes", headers=viewer).status_code == 403
    assert client.get(f"/api/cities/{cid}/scenes", headers=h).status_code == 409      # no boundary yet
    ingest.ingest_boundary(db, cid, sources)
    ingest.ingest_selected_scenes(db, cid, sources, dataset="landsat", scene_ids=[LS9])
    monkeypatch.setattr(ingest, "Sources", lambda: sources)
    r = client.get(f"/api/cities/{cid}/scenes", headers=h,
                   params={"dataset": "landsat", "start": "2025-07-01", "end": "2025-07-31"})
    assert r.status_code == 200, r.text
    body = r.json()
    by_id = {p["id"]: p for p in body["passes"]}
    assert by_id[LS9]["downloaded"] is True and by_id[LS8]["downloaded"] is False
    assert "Cloud cover" in body["note"]
    bad = client.get(f"/api/cities/{cid}/scenes", headers=h, params={"start": "2024-01-01", "end": "2025-07-31"})
    assert bad.status_code == 422


def test_ingest_params_validate_scene_ids(client, make_user, dresden_id):
    _, h = make_user("analyst")
    for params in ({"datasets": ["landsat", "sentinel2"], "scene_ids": [LS9]},
                   {"datasets": ["worldcover"], "scene_ids": ["x_1"]},
                   {"datasets": ["landsat"], "scene_ids": ["bad id/../"]}):
        r = client.post("/api/analysis/run", headers=h,
                        json={"city_id": dresden_id, "job_type": "ingest_satellite", "parameters": params})
        assert r.status_code == 422, params
    ok = client.post("/api/analysis/run", headers=h, json={"city_id": dresden_id, "job_type": "full",
                                                          "parameters": {"scene_ids": [LS9]}})
    assert ok.status_code == 202 and ok.json()["parameters"]["scene_ids"] == [LS9]
