"""Report generation and download."""


def test_pdf_report(client, make_user, dresden_id):
    _, h = make_user("viewer")
    r = client.post("/api/reports/generate", json={"city_id": dresden_id}, headers=h)
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["format"] == "pdf" and rep["title"] == "Urban heat summary – Dresden"
    dl = client.get(rep["download_url"], headers=h)
    assert dl.status_code == 200 and dl.headers["content-type"] == "application/pdf"
    assert dl.content.startswith(b"%PDF") and len(dl.content) > 2000


def test_json_comparison_report_carries_sample_flag(client, make_user, dresden_id, berlin_id):
    _, h = make_user("viewer")
    rep = client.post("/api/reports/generate", headers=h, json={
        "city_id": dresden_id, "report_type": "city_comparison", "compare_city_ids": [berlin_id, dresden_id],
        "format": "json"}).json()
    body = client.get(rep["download_url"], headers=h).json()
    assert [c["city_name"] for c in body["cities"]] == ["Dresden", "Berlin"]  # deduplicated
    assert body["cities"][0]["contains_sample_data"] is True
    assert body["cities"][1]["heat"] is None
    assert len(body["data_sources"]) == 9


def test_report_validation_and_auth(client, make_user, dresden_id):
    assert client.post("/api/reports/generate", json={"city_id": dresden_id}).status_code == 401
    _, h = make_user("viewer")
    r = client.post("/api/reports/generate", json={"city_id": dresden_id, "report_type": "city_comparison"},
                    headers=h)
    assert r.status_code == 422
    assert client.post("/api/reports/generate", json={"city_id": 99999999}, headers=h).status_code == 404


def test_reports_are_private(client, make_user, dresden_id):
    _, a = make_user("viewer")
    _, b = make_user("viewer")
    rep = client.post("/api/reports/generate", json={"city_id": dresden_id}, headers=a).json()
    assert client.get(rep["download_url"], headers=b).status_code == 404
    assert client.get("/api/reports", headers=b).json()["total"] == 0
    assert client.get("/api/reports", headers=a).json()["total"] == 1


def test_download_refuses_paths_outside_report_dir(client, make_user, dresden_id, seeded_engine):
    from sqlalchemy import text
    _, h = make_user("viewer")
    rep = client.post("/api/reports/generate", json={"city_id": dresden_id}, headers=h).json()
    with seeded_engine.begin() as c:
        c.execute(text("UPDATE reports SET file_url = 'file:///etc/passwd' WHERE id = :i"), {"i": rep["id"]})
    r = client.get(rep["download_url"], headers=h)
    assert r.status_code == 410
