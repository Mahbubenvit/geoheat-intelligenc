"""Countries, cities, search, comparison, GeoJSON shape, errors and middleware."""

import pytest


def test_countries_paginated(client):
    page1 = client.get("/api/countries", params={"limit": 10}).json()
    page2 = client.get("/api/countries", params={"limit": 10, "offset": 10}).json()
    assert page1["total"] > 200 and len(page1["items"]) == 10
    assert {c["id"] for c in page1["items"]}.isdisjoint({c["id"] for c in page2["items"]})


def test_countries_filter_and_cache_header(client):
    r = client.get("/api/countries", params={"continent": "Europe", "q": "germ"})
    assert [c["iso_code"] for c in r.json()["items"]] == ["DEU"]
    assert "max-age" in r.headers["Cache-Control"]


def test_country_feature_is_geojson(client):
    f = client.get("/api/countries/deu").json()
    assert f["type"] == "Feature" and f["geometry"]["type"] == "MultiPolygon"
    lon, lat = f["geometry"]["coordinates"][0][0][0]
    assert 5 < lon < 16 and 47 < lat < 56  # lon/lat order (RFC 7946)


@pytest.mark.parametrize("path,status", [("/api/countries/XXX", 404), ("/api/countries/TOOLONG", 422)])
def test_country_errors(client, path, status):
    assert client.get(path).status_code == status


def test_pagination_limits_validated(client):
    assert client.get("/api/cities", params={"limit": 0}).status_code == 422
    assert client.get("/api/cities", params={"limit": 201}).status_code == 422
    assert client.get("/api/cities", params={"offset": -1}).status_code == 422


def test_cities_filters(client):
    deu = client.get("/api/cities", params={"country": "DEU", "min_population": 1_000_000}).json()
    names = [c["name"] for c in deu["items"]]
    assert names[0] == "Berlin" and all(c["country_iso"] == "DEU" for c in deu["items"])
    assert all(c["population"] >= 1_000_000 for c in deu["items"])


def test_cities_bbox(client):
    r = client.get("/api/cities", params={"bbox": "13.6,50.9,13.9,51.2", "limit": 50}).json()
    assert "Dresden" in [c["name"] for c in r["items"]]
    for c in r["items"]:
        assert 13.6 <= c["longitude"] <= 13.9 and 50.9 <= c["latitude"] <= 51.2


@pytest.mark.parametrize("bbox", ["1,2,3", "a,b,c,d", "10,10,5,20", "-200,0,0,10"])
def test_invalid_bbox(client, bbox):
    r = client.get("/api/cities", params={"bbox": bbox})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_bbox"


@pytest.mark.parametrize("q,expected", [("dresdn", "Dresden"), ("Dhaka", "Dhaka"), ("singapor", "Singapore"),
                                         ("new york", "New York")])
def test_search_is_typo_tolerant(client, q, expected):
    hits = client.get("/api/cities/search", params={"q": q}).json()
    assert hits and hits[0]["name"] == expected
    assert 0 < hits[0]["score"] <= 1


def test_search_wildcards_are_literal(client):
    """User input never becomes a LIKE wildcard."""
    assert client.get("/api/cities/search", params={"q": "%%"}).json() == []
    assert client.get("/api/cities/search", params={"q": "__"}).json() == []


def test_search_requires_two_chars(client):
    assert client.get("/api/cities/search", params={"q": "a"}).status_code == 422


def test_city_detail_has_no_invented_boundary(client, dresden_id):
    c = client.get(f"/api/cities/{dresden_id}").json()
    assert c["name"] == "Dresden" and c["boundary"] is None and c["has_boundary"] is False
    assert c["area_km2"] is None
    assert c["data_availability"]["vulnerability_units"] == 25


def test_not_found_envelope(client):
    r = client.get("/api/cities/99999999", headers={"X-Request-ID": "trace-123"})
    assert r.status_code == 404
    assert r.json()["error"] == {"code": "not_found", "message": "City 99999999 not found", "request_id": "trace-123"}
    assert r.headers["X-Request-ID"] == "trace-123"


def test_compare(client, dresden_id, berlin_id):
    r = client.get("/api/cities/compare", params={"ids": f"{dresden_id},{berlin_id}"}).json()
    dres, berl = r["cities"]
    assert dres["vulnerability"]["units"] == 25 and dres["contains_sample_data"] is True
    # Berlin has nothing processed: nulls and notes, not zeros.
    assert berl["heat"] is None and berl["vulnerability"] is None and berl["contains_sample_data"] is False
    assert any("No land surface temperature" in n for n in berl["notes"])


@pytest.mark.parametrize("ids", ["1", "1,2,3,4,5,6,7,8,9,10,11", "a,b"])
def test_compare_validation(client, ids):
    assert client.get("/api/cities/compare", params={"ids": ids}).status_code == 422


def test_compare_up_to_ten_cities(client):
    ids = [c["id"] for c in client.get("/api/cities", params={"limit": 10}).json()["items"]]
    r = client.get("/api/cities/compare", params={"ids": ",".join(map(str, ids))})
    assert r.status_code == 200 and len(r.json()["cities"]) == 10


def test_analysed_cities_lists_only_cities_with_results(client, dresden_id, berlin_id):
    rows = client.get("/api/cities/analysed").json()
    by_id = {c["id"]: c for c in rows}
    assert dresden_id in by_id and berlin_id not in by_id
    dres = by_id[dresden_id]
    assert dres["has_uhvi"] is True and dres["is_sample"] is True and dres["latest_result"]


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert len(r.headers["X-Request-ID"]) == 32


def test_rate_limit(client, app):
    limiter = app.state.rate_limiter
    old = limiter.limit
    limiter.limit = 3
    try:
        codes = [client.get("/api/countries").status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        r = client.get("/api/countries")
        assert r.json()["error"]["code"] == "rate_limited" and int(r.headers["Retry-After"]) > 0
        assert client.get("/api/health").status_code == 200  # health is exempt
    finally:
        limiter.limit = old
        limiter.reset()


def test_auth_endpoints_have_stricter_limit(client, app):
    limiter = app.state.auth_rate_limiter
    old = limiter.limit
    limiter.limit = 2
    try:
        codes = [client.post("/api/auth/login", data={"username": "a@example.org", "password": "x"}).status_code
                 for _ in range(3)]
        assert codes == [401, 401, 429]
    finally:
        limiter.limit = old
        limiter.reset()


def test_openapi_documents_all_required_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    required = [
        "/api/countries", "/api/cities", "/api/cities/{city_id}", "/api/cities/search",
        "/api/cities/{city_id}/heat", "/api/cities/{city_id}/vegetation", "/api/cities/{city_id}/population",
        "/api/cities/{city_id}/vulnerability", "/api/cities/{city_id}/green-spaces",
        "/api/cities/{city_id}/statistics", "/api/cities/compare", "/api/cities/analysed", "/api/analysis/run",
        "/api/analysis/jobs/{job_id}", "/api/reports/generate", "/api/projects", "/api/datasets",
    ]
    assert not [p for p in required if p not in paths]
    assert client.get("/docs").status_code == 200
