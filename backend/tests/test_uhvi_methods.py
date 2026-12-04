"""Stage 7: classification methods, optional social component S, sensitivity analysis,
social-indicator import – pure functions, service and API."""

from __future__ import annotations

import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from sqlalchemy import text

from app.gis import sensitivity, social, uhvi
from app.worker.runner import process_one
from tests import analysis_fakes as fk


# ----------------------------------------------------------------------------- weights & S
def test_s_is_optional_and_defaults_to_zero():
    w = uhvi.validate_weights({"H": 0.4, "P": 0.3, "G": 0.2, "B": 0.1})
    assert w["S"] == 0.0 and sum(w.values()) == pytest.approx(1.0)
    with pytest.raises(ValueError, match="unknown"):
        uhvi.validate_weights({"H": 0.4, "P": 0.3, "G": 0.2, "B": 0.1, "X": 0.0})
    for name, preset in uhvi.PRESETS.items():
        assert uhvi.validate_weights(preset) == pytest.approx(preset), name


def test_vectorised_uhvi_matches_scalar_and_propagates_missing():
    rng = np.random.default_rng(3)
    s = {k: rng.uniform(0, 100, 50) for k in "HPGBS"}
    s["P"][5] = np.nan
    w = uhvi.PRESETS["with_social"]
    arr = uhvi.compute_uhvi_array(s, w)
    for i in (0, 5, 17):
        scalar = uhvi.compute_uhvi({k: (None if np.isnan(v[i]) else float(v[i])) for k, v in s.items()}, w)
        assert (np.isnan(arr[i]) and scalar is None) or arr[i] == pytest.approx(scalar, abs=1e-3)
    s["S"][:] = np.nan                                           # S unweighted → ignored
    assert np.isfinite(uhvi.compute_uhvi_array(s, uhvi.DEFAULT_WEIGHTS)[0])
    assert np.isnan(uhvi.compute_uhvi_array(s, w)).all()          # S weighted but missing → no index


def test_dominant_component():
    assert uhvi.dominant_component({"H": 90, "P": 10, "G": 20, "B": 50, "S": None}, uhvi.DEFAULT_WEIGHTS) == "H"
    assert uhvi.dominant_component({"H": 10, "P": 90, "G": 20, "B": 50, "S": None}, uhvi.DEFAULT_WEIGHTS) == "P"
    assert uhvi.dominant_component({"H": None, "P": None, "G": None, "B": None}, uhvi.DEFAULT_WEIGHTS) is None


# ----------------------------------------------------------------------------- class breaks
def test_equal_interval_is_fixed_and_consistent_with_classify():
    assert uhvi.class_breaks([1, 2, 3], "equal_interval") == uhvi.EQUAL_INTERVAL_BREAKS
    v = np.random.default_rng(0).uniform(0, 100, 1000)
    idx = uhvi.classify_array(v, uhvi.EQUAL_INTERVAL_BREAKS)
    assert [uhvi.CLASSES[i] for i in idx[:50]] == [uhvi.classify(x) for x in v[:50]]
    assert uhvi.classify_array(np.array([np.nan]), uhvi.EQUAL_INTERVAL_BREAKS).tolist() == [-1]


def test_quantile_gives_balanced_classes():
    v = np.random.default_rng(1).gamma(2, 10, 1000)
    counts = np.bincount(uhvi.classify_array(v, uhvi.class_breaks(v, "quantile")), minlength=5)
    assert counts.min() >= 195 and counts.max() <= 205


def test_jenks_finds_natural_clusters():
    rng = np.random.default_rng(2)
    centres = [10, 30, 50, 70, 90]
    v = np.concatenate([rng.normal(c, 1.5, 300) for c in centres])
    breaks = uhvi.class_breaks(v, "jenks")
    for b, expected in zip(breaks, (20, 40, 60, 80), strict=True):
        assert b == pytest.approx(expected, abs=4)
    counts = np.bincount(uhvi.classify_array(v, breaks), minlength=5)
    assert counts.tolist() == [300] * 5


def test_jenks_edge_cases_and_unknown_method():
    assert len(uhvi.fisher_jenks(np.array([1.0, 2.0, 3.0]), 5)) == 4
    assert uhvi.class_breaks([], "jenks") == uhvi.EQUAL_INTERVAL_BREAKS
    with pytest.raises(ValueError, match="unknown classification"):
        uhvi.class_breaks([1.0, 2.0], "natural")


# ----------------------------------------------------------------------------- sensitivity
def test_perturb_keeps_sum_and_proportions():
    w = sensitivity.perturb(uhvi.DEFAULT_WEIGHTS, "H", 0.1)
    assert w["H"] == pytest.approx(0.5) and sum(w.values()) == pytest.approx(1.0)
    assert w["P"] / w["G"] == pytest.approx(0.3 / 0.2) and w["S"] == 0.0
    assert sensitivity.perturb(uhvi.DEFAULT_WEIGHTS, "B", -0.5)["B"] == 0.0


def test_spearman():
    a = np.arange(10.0)
    assert sensitivity.spearman(a, a**3) == pytest.approx(1.0)
    assert sensitivity.spearman(a, -a) == pytest.approx(-1.0)


def test_identical_components_are_perfectly_stable():
    v = np.linspace(0, 100, 200)
    res = sensitivity.analyse({k: v.copy() for k in "HPGB"}, uhvi.DEFAULT_WEIGHTS, draws=100)
    assert np.nanmin(res["stability"]) == 1.0
    assert res["summary"]["spearman_median"] == pytest.approx(1.0)
    assert res["summary"]["varied_components"] == ["H", "P", "G", "B"]


def test_conflicting_components_are_less_stable_and_concentration_matters():
    rng = np.random.default_rng(4)
    h = rng.uniform(0, 100, 2000)
    s = {"H": h, "P": 100 - h, "G": rng.uniform(0, 100, 2000), "B": rng.uniform(0, 100, 2000)}
    loose = sensitivity.analyse(s, uhvi.DEFAULT_WEIGHTS, draws=200, concentration=10)["summary"]
    tight = sensitivity.analyse(s, uhvi.DEFAULT_WEIGHTS, draws=200, concentration=500)["summary"]
    assert loose["mean_class_stability"] < tight["mean_class_stability"] <= 1
    assert loose["weight_spread_p50"] > tight["weight_spread_p50"]
    assert {r["component"] for r in loose["one_at_a_time"]} == {"H", "P", "G", "B"}
    assert loose["most_influential"] in ("H", "P")


def test_sensitivity_is_reproducible_and_supports_all_methods():
    rng = np.random.default_rng(5)
    s = {k: rng.uniform(0, 100, 500) for k in "HPGB"}
    for m in uhvi.CLASSIFICATION_METHODS:
        a = sensitivity.analyse(s, uhvi.DEFAULT_WEIGHTS, method=m, draws=60, seed=7)
        b = sensitivity.analyse(s, uhvi.DEFAULT_WEIGHTS, method=m, draws=60, seed=7)
        assert np.array_equal(a["stability"], b["stability"], equal_nan=True)
        assert a["summary"]["method"] == m


# ----------------------------------------------------------------------------- social indicator import
def _gradient_raster(path, values=None):
    t = from_origin(fk.X0 - 500, fk.Y1 + 500, 100, 100)
    shape = ((fk.Y1 - fk.Y0 + 1000) // 100, (fk.X1 - fk.X0 + 1000) // 100)
    arr = values if values is not None else np.tile(np.linspace(0.10, 0.35, shape[1], dtype="float32"), (shape[0], 1))
    with rasterio.open(path, "w", driver="GTiff", height=shape[0], width=shape[1], count=1, dtype="float32",
                       crs=fk.UTM, transform=t, nodata=-1) as dst:
        dst.write(arr.astype("float32"), 1)
    return path


def _districts(path, *, constant=False):
    import shapely
    from pyproj import Transformer
    from shapely.geometry import box, mapping

    to_wgs = Transformer.from_crs(fk.UTM, "EPSG:4326", always_xy=True)
    feats = []
    for i, (x0, x1) in enumerate(((fk.X0 - 200, fk.XMID), (fk.XMID, fk.X1 + 200))):
        g = shapely.transform(box(x0, fk.Y0 - 200, x1, fk.Y1 + 200),
                              lambda xy: np.column_stack(to_wgs.transform(xy[:, 0], xy[:, 1])))
        feats.append({"type": "Feature", "geometry": mapping(g),
                      "properties": {"name": f"D{i}", "share_65plus": 0.2 if constant else (0.12, 0.31)[i]}})
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return path


def test_import_raster_indicator(tmp_path):
    imp = social.import_indicator(_gradient_raster(tmp_path / "s.tif"), fk.boundary_wgs84(), tmp_path / "out.tif")
    assert imp.kind == "raster" and 0.09 < imp.value_range[0] < imp.value_range[1] < 0.36
    assert imp.clip.path.exists()


def test_import_polygon_indicator(tmp_path):
    imp = social.import_indicator(_districts(tmp_path / "d.geojson"), fk.boundary_wgs84(), tmp_path / "out.tif",
                                  attribute="share_65plus")
    assert imp.kind == "vector" and imp.features == 2
    assert imp.value_range == pytest.approx((0.12, 0.31))
    assert not list(tmp_path.glob("*.src.tif"))                  # temporary raster removed


@pytest.mark.parametrize(("make", "kwargs", "match"), [
    (lambda p: _districts(p / "d.geojson"), {}, "needs --social-attribute"),
    (lambda p: _districts(p / "d.geojson"), {"attribute": "nope"}, "not in"),
    (lambda p: _districts(p / "d.geojson", constant=True), {"attribute": "share_65plus"}, "constant"),
    (lambda p: (p / "x.csv").write_text("a,b") and p / "x.csv", {}, "unsupported"),
    (lambda p: p / "missing.tif", {}, "not found"),
])
def test_import_rejects_unusable_input(tmp_path, make, kwargs, match):
    with pytest.raises(social.SocialInputError, match=match):
        social.import_indicator(make(tmp_path), fk.boundary_wgs84(), tmp_path / "out.tif", **kwargs)


# ----------------------------------------------------------------------------- service + API
def test_full_analysis_with_social_component_and_quantiles(stored_city, tmp_path):
    from app.services import analysis, ingest

    db, cid = stored_city
    with pytest.raises(analysis.AnalysisError, match="social indicator"):
        analysis.run_analysis(db, cid, weights=uhvi.PRESETS["with_social"])
    ingest.ingest_social(db, cid, path=str(_districts(tmp_path / "d.geojson")), name="Share aged 65+",
                         attribute="share_65plus", source="Test census", year=2022)
    out = analysis.run_analysis(db, cid, weights=uhvi.PRESETS["with_social"], classification_method="quantile")
    u = out["uhvi"]
    assert u["classification_method"] == "quantile" and len(u["class_breaks"]) == 4
    assert out["components_available"]["S"] is True and out["social"]["indicator"] == "Share aged 65+"
    counts = [u["class_counts"].get(c, 0) for c in uhvi.CLASSES]
    assert max(counts) - min(counts) <= 0.1 * u["scored_units"]            # balanced
    row = db.execute(text("""SELECT count(social_score), min(classification_method), max(class_breaks::text)
                             FROM vulnerability_results WHERE city_id = :c AND NOT is_sample"""), {"c": cid}).one()
    assert row[0] == u["units"] and row[1] == "quantile" and row[2].startswith("[")
    assert "score_s.tif" in out["exports"]


def test_sensitivity_service_writes_stability(stored_city):
    from app.services import analysis

    db, cid = stored_city
    analysis.run_analysis(db, cid)
    s = analysis.run_sensitivity(db, cid, draws=100)
    assert 0 < s["mean_class_stability"] <= 1 and s["run"]["is_sample"] is False
    n, lo, hi = db.execute(text("""SELECT count(class_stability), min(class_stability), max(class_stability)
                                   FROM vulnerability_results WHERE city_id = :c AND NOT is_sample"""), {"c": cid}).one()
    assert n == s["scored_units"] and 0 <= lo <= hi <= 1


def test_api_model_social_upload_sensitivity_and_reclassify(client, make_user, stored_city, tmp_path):
    _, cid = stored_city
    m = client.get("/api/analysis/uhvi-model").json()
    assert m["classification_methods"] == ["equal_interval", "quantile", "jenks"] and "with_social" in m["presets"]
    assert client.get(f"/api/cities/{cid}/social-indicator").json() is None

    _, viewer = make_user("viewer")
    _, h = make_user("analyst")
    path = _districts(tmp_path / "d.geojson")
    form = {"name": "Share aged 65+", "source": "Test census", "attribute": "share_65plus", "year": "2022"}
    assert client.post(f"/api/cities/{cid}/social-indicator", headers=viewer, data=form,
                       files={"file": ("d.geojson", path.read_bytes())}).status_code == 403
    bad = client.post(f"/api/cities/{cid}/social-indicator", headers=h, data={**form, "attribute": "nope"},
                      files={"file": ("d.geojson", path.read_bytes())})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_indicator"
    assert client.post(f"/api/cities/{cid}/social-indicator", headers=h, data=form,
                       files={"file": ("d.csv", b"a,b")}).status_code == 415
    r = client.post(f"/api/cities/{cid}/social-indicator", headers=h, data=form,
                    files={"file": ("d.geojson", path.read_bytes(), "application/geo+json")})
    assert r.status_code == 201, r.text
    assert r.json()["indicator"] == "Share aged 65+" and r.json()["input_kind"] == "vector"
    assert client.get(f"/api/cities/{cid}/social-indicator").json()["source"] == "Test census"

    def run(job_type, params):
        res = client.post("/api/analysis/run", headers=h, json={"city_id": cid, "job_type": job_type, "parameters": params})
        assert res.status_code == 202, res.text
        assert process_one() == res.json()["id"]
        job = client.get(f"/api/analysis/jobs/{res.json()['id']}", headers=h).json()
        assert job["status"] == "succeeded", job
        return job

    run("full", {"weights": uhvi.PRESETS["with_social"], "classification_method": "jenks"})
    sens = run("sensitivity", {"draws": 100})["result_summary"]
    assert sens["method"] == "jenks" and sens["weights"]["S"] == 0.2

    v = client.get(f"/api/cities/{cid}/vulnerability", params={"limit": 5000}).json()
    assert v["metadata"]["classification_method"] == "jenks" and v["metadata"]["sensitivity_tested"] is True
    scored = [f["properties"] for f in v["features"] if f["properties"]["final_uhvi"] is not None]
    assert scored and all(p["dominant_component"] in uhvi.COMPONENTS and 0 <= p["class_stability"] <= 1
                          for p in scored)
    assert all(p["social_score"] is not None for p in scored)

    # Recompute with other weights and quantiles from the stored components (incl. S).
    re = run("vulnerability", {"weights": {"H": 0.2, "P": 0.2, "G": 0.2, "B": 0.2, "S": 0.2},
                               "classification_method": "quantile"})["result_summary"]
    assert re["classification_method"] == "quantile" and re["weights"]["S"] == 0.2 and re["is_sample"] is False
    bad_s = client.post("/api/analysis/run", headers=h, json={"city_id": cid, "job_type": "sensitivity",
                                                               "parameters": {"draws": 10}})
    assert bad_s.status_code == 422
