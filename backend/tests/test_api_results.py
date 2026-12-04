"""City results endpoints and the dataset catalogue."""

import pytest
from sqlalchemy import text


def test_statistics_summary(client, dresden_id):
    s = client.get(f"/api/cities/{dresden_id}/statistics").json()
    assert s["contains_sample_data"] is True and s["notes"][0].startswith("Contains SAMPLE")
    assert s["heat"]["day"]["observation_date"] == "2025-07-15"
    assert s["heat"]["day"]["anomaly_c"] == pytest.approx(s["heat"]["day"]["mean_lst_c"] - 32.0, abs=0.01)
    assert "night" not in s["heat"]  # not fabricated
    assert s["vulnerability"]["units"] == 25 and sum(s["vulnerability"]["class_counts"].values()) == 25
    # Exposure comes from a spatial join of population cells to UHVI cells.
    pop = s["population"]
    assert 0 < pop["population_high_or_very_high_uhvi"] < pop["population_in_grid"]


def test_heat_has_provenance(client, dresden_id):
    page = client.get(f"/api/cities/{dresden_id}/heat").json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["is_sample"] is True and item["provenance"]["satellite"] == "SAMPLE"
    assert item["anomaly_c"] is not None
    assert client.get(f"/api/cities/{dresden_id}/heat", params={"time_of_day": "night"}).json()["total"] == 0


def test_heat_date_filters(client, dresden_id):
    url = f"/api/cities/{dresden_id}/heat"
    assert client.get(url, params={"date_from": "2025-08-01"}).json()["total"] == 0
    assert client.get(url, params={"date_from": "2025-07-01", "date_to": "2025-07-31"}).json()["total"] == 1
    r = client.get(url, params={"date_from": "2025-08-01", "date_to": "2025-07-01"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_date_range"


def test_vegetation(client, dresden_id):
    item = client.get(f"/api/cities/{dresden_id}/vegetation").json()["items"][0]
    assert -1 <= item["mean_ndvi"] <= 1 and item["ndvi_vegetation_threshold"] == 0.3


def test_vulnerability_geojson(client, dresden_id):
    fc = client.get(f"/api/cities/{dresden_id}/vulnerability").json()
    assert fc["type"] == "FeatureCollection" and fc["metadata"]["total"] == 25
    assert fc["metadata"]["weights"] == {"H": 0.4, "P": 0.3, "G": 0.2, "B": 0.1}
    f = fc["features"][0]
    assert f["geometry"]["type"] == "MultiPolygon"
    assert set(f["properties"]) >= {"heat_score", "final_uhvi", "classification", "is_sample"}


def test_vulnerability_filters_and_paging(client, dresden_id):
    url = f"/api/cities/{dresden_id}/vulnerability"
    high = client.get(url, params=[("classification", "High"), ("classification", "Very High")]).json()
    assert high["metadata"]["total"] == 5
    assert {f["properties"]["classification"] for f in high["features"]} == {"High", "Very High"}
    page = client.get(url, params={"limit": 10, "offset": 20}).json()
    assert len(page["features"]) == 5
    assert client.get(url, params={"min_uhvi": 60}).json()["metadata"]["total"] == 5
    assert client.get(url, params={"classification": "Extreme"}).status_code == 422


def test_population_null_is_not_zero(client, dresden_id, seeded_engine):
    with seeded_engine.begin() as c:
        c.execute(text("UPDATE population_grids SET population_count = NULL WHERE id = "
                       "(SELECT min(id) FROM population_grids WHERE city_id = :c)"), {"c": dresden_id})
    try:
        fc = client.get(f"/api/cities/{dresden_id}/population").json()
        counts = [f["properties"]["population_count"] for f in fc["features"]]
        assert None in counts and fc["metadata"]["source"] == "SAMPLE (synthetic)"
        s = client.get(f"/api/cities/{dresden_id}/statistics").json()
        assert s["population"]["nodata_cells"] == 1
        assert any("no data" in n for n in s["notes"])
    finally:
        from scripts import seed
        seed.run(with_sample=True)


def test_city_without_data_returns_empty_collections(client, berlin_id):
    for path in ("vulnerability", "population", "green-spaces"):
        fc = client.get(f"/api/cities/{berlin_id}/{path}").json()
        assert fc["type"] == "FeatureCollection" and fc["features"] == [] and fc["metadata"]["total"] == 0
    assert client.get(f"/api/cities/{berlin_id}/heat").json()["items"] == []


def test_observations(client, dresden_id):
    page = client.get(f"/api/cities/{dresden_id}/observations", params={"product_type": "LST_DAY"}).json()
    assert page["total"] == 1 and page["items"][0]["is_sample"] is True
    assert client.get(f"/api/cities/{dresden_id}/observations", params={"max_cloud": 101}).status_code == 422


def test_results_404_for_unknown_city(client):
    for path in ("heat", "vegetation", "population", "vulnerability", "green-spaces", "statistics"):
        assert client.get(f"/api/cities/99999999/{path}").status_code == 404


# ----------------------------------------------------------------------------- datasets
def test_dataset_catalogue(client):
    page = client.get("/api/datasets").json()
    assert page["total"] == 9
    s2 = client.get("/api/datasets", params={"q": "sentinel"}).json()["items"][0]
    assert s2["metadata"]["thermal_band"] is None
    assert client.get("/api/datasets", params={"license": "CC BY"}).json()["total"] == 3


def test_dataset_admin_crud(client, make_user, seeded_engine):
    _, analyst = make_user("analyst")
    _, admin = make_user("admin")
    body = {"name": "copernicus_dem", "provider": "ESA", "dataset_name": "Copernicus DEM GLO-30",
            "license": "Copernicus DEM licence", "documentation_url": "https://dataspace.copernicus.eu/"}
    assert client.post("/api/datasets", json=body, headers=analyst).status_code == 403
    r = client.post("/api/datasets", json=body, headers=admin)
    assert r.status_code == 201
    ds_id = r.json()["id"]
    try:
        assert client.post("/api/datasets", json=body, headers=admin).status_code == 409
        upd = client.patch(f"/api/datasets/{ds_id}", json={"metadata": {"resolution_m": 30}}, headers=admin)
        assert upd.json()["metadata"] == {"resolution_m": 30}
        bad = client.post("/api/datasets", json={**body, "name": "x y", "documentation_url": "ftp://x"},
                          headers=admin)
        assert bad.status_code == 422
    finally:
        with seeded_engine.begin() as c:
            c.execute(text("DELETE FROM data_sources WHERE id = :i"), {"i": ds_id})
