"""Stage 6 GIS pipeline: masks, conversions, grid, per-scene statistics, UHVI, storage, API."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pytest
import rasterio
from sqlalchemy import text

from app.gis import indicators as ind
from app.gis import masks, uhvi
from app.gis import pipeline as pl
from app.gis.grid import AnalysisGrid, utm_crs
from app.worker.runner import process_one
from tests import analysis_fakes as fk


# ----------------------------------------------------------------------------- pure functions
def test_landsat_qa_mask_uses_cfmask_bits():
    qa = np.array([21824, 21952, 22280, 23888, 1, 0], dtype=np.uint16)  # clear, water, cloud, shadow…, fill, nodata
    assert masks.landsat_clear(qa).tolist() == [True, True, False, False, False, False]


def test_sentinel2_scl_mask():
    scl = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], dtype=np.uint8)
    assert masks.s2_clear(scl).tolist() == [False, False, True, False, True, True, True, True, False, False, False, False]


def test_modis_qc_zero_is_good_quality():
    qc = np.array([0, 17, 81, 65, 145, 2, 3], dtype=np.uint8)
    assert masks.modis_good(qc).tolist() == [True, True, True, True, False, False, False]


@pytest.mark.parametrize(("acquired", "baseline", "expected"), [
    (date(2021, 6, 1), None, 0.0), (date(2026, 8, 15), None, -1000.0),
    (date(2026, 8, 15), "03.01", 0.0), (date(2021, 6, 1), "04.00", -1000.0), (date(2026, 8, 15), "junk", -1000.0),
])
def test_sentinel2_offset(acquired, baseline, expected):
    assert ind.s2_boa_offset(acquired, baseline) == expected


def test_ndvi_and_scaling_keep_nan():
    v = ind.ndvi(np.array([0.04, 0.0, np.nan]), np.array([0.40, 0.0, 0.3]))
    assert v[0] == pytest.approx(0.8181818) and np.isnan(v[1]) and np.isnan(v[2])
    s = ind.percentile_scale(np.array([1.0, 2.0, 3.0, np.nan]), 0, 100)
    assert s[:3].tolist() == [0.0, 50.0, 100.0] and np.isnan(s[3])
    assert ind.percentile_scale(np.array([1.0, 2.0, 3.0]), 0, 100, invert=True).tolist() == [100.0, 50.0, 0.0]
    assert ind.percentile_scale(np.array([7.0, 7.0])).tolist() == [50.0, 50.0]
    assert np.isnan(ind.percentile_scale(np.array([np.nan]))).all()
    assert ind.summary(np.array([np.nan]))["mean"] is None


def test_utm_zone():
    assert utm_crs(13.74, 51.05).to_epsg() == 32633
    assert utm_crs(151.2, -33.9).to_epsg() == 32756


def test_grid_covers_boundary():
    g = AnalysisGrid.from_boundary(fk.boundary_wgs84(), 250)
    assert g.crs.to_epsg() == 32633
    assert g.inside.sum() * g.cell_area_km2 == pytest.approx(24.0, rel=0.05)   # 6 × 4 km
    cells = g.cell_polygons_wgs84()
    assert len(cells) == g.inside.sum()


# ----------------------------------------------------------------------------- per-dataset processing
@pytest.fixture(scope="module")
def city(tmp_path_factory):
    root = tmp_path_factory.mktemp("city")
    b = fk.boundary_wgs84()
    return {"files": fk.make_city_rasters(root), "boundary": b, "grid": AnalysisGrid.from_boundary(b, 250)}


def test_landsat_lst_masks_clouds_and_converts_to_celsius(city):
    r = pl.landsat_lst(city["files"]["landsat"], city["boundary"], city["grid"])
    s = r.stats
    assert s["min"] == pytest.approx(fk.WEST_LST, abs=0.01)          # the 5 °C cloud top is masked
    assert s["max"] == pytest.approx(fk.CORE_LST, abs=0.01)
    assert 0.95 < s["valid_pixel_fraction"] < 0.99                    # cloud patch ≈ 2 % of the city
    assert s["baseline"] == pytest.approx(fk.WEST_LST, abs=0.01)      # vegetated reference
    assert s["hotspot_area_km2"] == pytest.approx(1.0, abs=0.1)       # the 1 km² core
    assert np.nanmax(r.grid) <= fk.CORE_LST + 0.01


def test_sentinel2_ndvi_applies_offset_and_excludes_water(city):
    s = pl.sentinel2_ndvi(city["files"]["sentinel2"], city["boundary"], city["grid"], acquired=date(2026, 8, 15)).stats
    assert s["max"] == pytest.approx(fk.WEST_NDVI, abs=0.002)
    assert s["min"] == pytest.approx(fk.EAST_NDVI, abs=0.002)
    assert s["boa_offset"] == -1000.0
    # land only: west (minus water strip, minus cloud) vs east → vegetated share just under 50 %
    assert 44 < s["vegetation_percentage"] < 50
    assert s["low_vegetation_area_km2"] == pytest.approx(12.0, rel=0.03)


def test_sentinel2_without_offset_would_be_wrong(city):
    s = pl.sentinel2_ndvi(city["files"]["sentinel2"], city["boundary"], city["grid"], acquired=date(2020, 8, 15)).stats
    assert s["max"] < fk.WEST_NDVI - 0.1                              # guard: the offset matters


def test_modis_day_and_night(city):
    day = pl.modis_lst(city["files"]["modis"], city["boundary"], city["grid"], night=False).stats
    night = pl.modis_lst(city["files"]["modis"], city["boundary"], city["grid"], night=True).stats
    assert day["mean"] == pytest.approx(fk.MODIS_DAY, abs=0.02)
    assert day["valid_pixel_fraction"] == 1.0                         # QC = 0 counts as good
    assert night["time_of_day"] == "night" and night["valid_pixel_fraction"] < 0.9   # error-class-2 half masked


def test_population_totals_preserved(city):
    pop, info = pl.population_grid(city["files"]["population"]["population"], city["grid"])
    assert info["total_ratio"] == pytest.approx(1.0, abs=0.02)
    assert np.nanmin(pop) >= 0


def test_builtup_mosaics_tiles(city):
    bu = pl.builtup_fraction(city["files"]["worldcover"], city["grid"])
    inside = city["grid"].inside
    assert not np.isnan(bu[inside]).any()
    assert np.nanmean(bu[inside]) == pytest.approx(0.5, abs=0.03)


def test_uhvi_ranks_hot_dense_built_up_side_higher(city):
    g, f, b = city["grid"], city["files"], city["boundary"]
    comp = pl.components(lst=pl.landsat_lst(f["landsat"], b, g).grid,
                         ndvi=pl.sentinel2_ndvi(f["sentinel2"], b, g, acquired=date(2026, 8, 15)).grid,
                         population=pl.population_grid(f["population"]["population"], g)[0],
                         builtup=pl.builtup_fraction(f["worldcover"], g), grid=g, weights=uhvi.DEFAULT_WEIGHTS)
    xs = g.transform.c + (np.arange(g.width) + 0.5) * g.resolution
    east = np.broadcast_to(xs >= fk.XMID + g.resolution, g.shape) & g.inside
    west = np.broadcast_to(xs < fk.XMID - g.resolution, g.shape) & g.inside
    assert np.nanmean(comp.uhvi[east]) > 70
    assert np.nanmean(comp.uhvi[west]) < 10
    # cells without a weighted input have no index and no class – never 0
    nan = g.inside & np.isnan(comp.uhvi)
    assert all(c is None for c in comp.classes[nan])


def test_missing_component_gives_null_not_zero(city):
    g = city["grid"]
    comp = pl.components(lst=None, ndvi=None, population=None, builtup=None, grid=g, weights=uhvi.DEFAULT_WEIGHTS)
    assert np.isnan(comp.uhvi[g.inside]).all()


# ----------------------------------------------------------------------------- service + API
def test_run_analysis_stores_everything(stored_city, tmp_path):
    from app.services import analysis

    db, cid = stored_city
    lines: list[str] = []
    out = analysis.run_analysis(db, cid, progress=lines.append)
    assert out["scenes"] == {"landsat": 1, "modis_day": 1, "modis_night": 1, "sentinel2": 1,
                             "population": 1, "worldcover_tiles": 2}
    assert out["is_sample"] is False and out["uhvi"]["model_version"] == "uhvi-0.3"
    assert lines and lines[0].startswith("Analysis grid")

    t = db.execute(text("""SELECT time_of_day, mean_lst, baseline_lst, valid_pixel_fraction
                           FROM temperature_statistics WHERE city_id = :c AND NOT is_sample
                           ORDER BY time_of_day, mean_lst"""), {"c": cid}).all()
    assert len(t) == 3 and {r.time_of_day for r in t} == {"day", "night"}
    v = db.execute(text("SELECT mean_ndvi FROM vegetation_statistics WHERE city_id = :c AND NOT is_sample"),
                   {"c": cid}).scalar_one()
    assert 0.4 < v < 0.5
    pop = db.execute(text("""SELECT sum(population_count), count(*), bool_or(population_count IS NULL)
                             FROM population_grids WHERE city_id = :c AND source = 'WorldPop'"""), {"c": cid}).one()
    assert pop[0] == pytest.approx(out["population"]["native_total"], rel=0.03)
    n = db.execute(text("""SELECT count(*), count(final_uhvi), bool_and(ST_IsValid(geometry))
                           FROM vulnerability_results WHERE city_id = :c AND NOT is_sample"""), {"c": cid}).one()
    assert n[0] == out["uhvi"]["units"] and n[1] == out["uhvi"]["scored_units"] and n[2]

    for name, url in out["exports"].items():
        path = Path(url.removeprefix("file://"))
        assert path.is_file(), name
    with rasterio.open(out["exports"]["uhvi.tif"].removeprefix("file://")) as src:
        assert src.crs.to_epsg() == 32633 and src.tags(1)["unit"] == "0–100"
    gj = json.loads(Path(out["exports"]["cells.geojson"].removeprefix("file://")).read_text())
    assert len(gj["features"]) == out["uhvi"]["units"] and "caveat" in gj["metadata"]

    # statistics now report real data, preferring Landsat (finer) over MODIS for daytime
    from app.services.stats import city_statistics
    s = city_statistics(db, cid)
    assert s["heat"]["day"]["is_sample"] is False and s["heat"]["day"]["spatial_resolution_m"] == 30
    assert s["population"]["source"] == "WorldPop" and s["vulnerability"]["is_sample"] is False
    used = out["scenes_used"]
    assert s["vulnerability"]["input_dates"] == {
        "heat": sorted({o["date"] for o in used["LST"]}),
        "vegetation": sorted({o["date"] for o in used["SURFACE_REFLECTANCE"]}),
    }


def test_run_analysis_without_data_explains(seeded_engine):
    from app.db.session import SessionLocal
    from app.services import analysis

    with SessionLocal() as db:
        cid = db.execute(text("SELECT id FROM cities WHERE city_code = 'DEU-BERLIN'")).scalar_one()
        with pytest.raises(analysis.AnalysisError, match=r"boundary|observations"):
            analysis.run_analysis(db, cid)


def test_full_job_via_api(client, make_user, stored_city):
    _, cid = stored_city
    _, headers = make_user("analyst")
    r = client.post("/api/analysis/run", headers=headers, json={
        "city_id": cid, "job_type": "full", "parameters": {"resolution_m": 500, "weights": {"H": 0.5, "P": 0.2, "G": 0.2, "B": 0.1}}})
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    assert r.json()["parameters"]["resolution_m"] == 500
    assert process_one() == job_id
    job = client.get(f"/api/analysis/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "succeeded", job
    summary = job["result_summary"]
    assert summary["grid"]["resolution_m"] == 500 and summary["uhvi"]["weights"]["H"] == 0.5
    assert any("Landsat" in line for line in summary["progress"])

    res = client.get(f"/api/analysis/jobs/{job_id}/results", headers=headers).json()
    assert res["metadata"]["total"] == summary["uhvi"]["units"] and res["metadata"]["is_sample"] is False

    f = client.get(f"/api/analysis/jobs/{job_id}/files/uhvi.tif", headers=headers)
    assert f.status_code == 200 and f.headers["content-type"] == "image/tiff" and f.content[:2] in (b"II", b"MM")
    assert client.get(f"/api/analysis/jobs/{job_id}/files/cells.geojson", headers=headers).json()["type"] == "FeatureCollection"
    assert client.get(f"/api/analysis/jobs/{job_id}/files/..%2F..%2Fetc%2Fpasswd", headers=headers).status_code == 404
    _, other = make_user("analyst")
    assert client.get(f"/api/analysis/jobs/{job_id}/files/uhvi.tif", headers=other).status_code == 404

    # The city map endpoint now serves the real run, not the sample one.
    v = client.get(f"/api/cities/{cid}/vulnerability", params={"limit": 1}).json()
    assert v["metadata"]["is_sample"] is False and v["metadata"]["model_version"] == "uhvi-0.3"

    # A recomputed index keeps reporting the satellite dates its component scores came from.
    def input_dates():
        return client.get(f"/api/cities/{cid}/statistics").json()["vulnerability"]["input_dates"]

    before = input_dates()
    assert before["heat"] and before["vegetation"]
    r = client.post("/api/analysis/run", headers=headers, json={
        "city_id": cid, "job_type": "vulnerability", "parameters": {"weights": {"H": 0.25, "P": 0.25, "G": 0.25, "B": 0.25}}})
    assert r.status_code == 202, r.text
    assert process_one() == r.json()["id"]
    assert client.get(f"/api/cities/{cid}/statistics").json()["vulnerability"]["analysis_job_id"] == r.json()["id"]
    assert input_dates() == before


def test_full_job_parameters_validated(client, make_user, dresden_id):
    _, headers = make_user("analyst")
    for bad in ({"resolution_m": 10}, {"weights": {"H": 1, "P": 1, "G": 0, "B": 0}}, {"hotspot_k": -1}):
        r = client.post("/api/analysis/run", headers=headers,
                        json={"city_id": dresden_id, "job_type": "full", "parameters": bad})
        assert r.status_code == 422, bad
