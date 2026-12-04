"""Projects, access control and validation of uploaded spatial files."""

import json

import pytest

# A ~1 km² square in Dresden's Neustadt, and a second one next to it.
NEUSTADT = [[13.745, 51.062], [13.759, 51.062], [13.759, 51.071], [13.745, 51.071], [13.745, 51.062]]
ALTSTADT = [[13.730, 51.045], [13.744, 51.045], [13.744, 51.054], [13.730, 51.054], [13.730, 51.045]]


def fc(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def poly(name, ring):
    return {"type": "Feature", "properties": {"name": name}, "geometry": {"type": "Polygon", "coordinates": [ring]}}


def upload(client, pid, headers, doc, *, raw: bytes | None = None, ctype="application/geo+json", **params):
    data = raw if raw is not None else json.dumps(doc).encode()
    return client.post(f"/api/projects/{pid}/areas", headers=headers, params=params,
                       files={"file": ("areas.geojson", data, ctype)})


@pytest.fixture
def project(client, make_user, dresden_id):
    uid, headers = make_user("analyst")
    r = client.post("/api/projects", json={"name": "Dresden heat study", "city_id": dresden_id}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"], headers, uid


def test_create_and_list(client, project, dresden_id):
    _pid, headers, uid = project
    page = client.get("/api/projects", headers=headers).json()
    assert page["total"] == 1 and page["items"][0]["owner_id"] == uid and page["items"][0]["area_count"] == 0
    dup = client.post("/api/projects", json={"name": "Dresden heat study", "city_id": dresden_id}, headers=headers)
    assert dup.status_code == 409


def test_viewer_cannot_create(client, make_user, dresden_id):
    _, viewer = make_user("viewer")
    assert client.post("/api/projects", json={"name": "x", "city_id": dresden_id}, headers=viewer).status_code == 403


def test_create_validation(client, make_user):
    _, h = make_user("analyst")
    assert client.post("/api/projects", json={"name": "   ", "city_id": 1}, headers=h).status_code == 422
    assert client.post("/api/projects", json={"name": "x", "city_id": 99999999}, headers=h).status_code == 404


def test_private_projects_are_invisible_to_others(client, project, make_user):
    pid, _, _ = project
    _, other = make_user("analyst")
    assert client.get(f"/api/projects/{pid}", headers=other).status_code == 404
    assert client.get(f"/api/projects/{pid}").status_code == 404
    assert client.patch(f"/api/projects/{pid}", json={"name": "hijack"}, headers=other).status_code == 404
    assert client.delete(f"/api/projects/{pid}", headers=other).status_code == 404


def test_public_projects_are_readable_not_writable(client, project, make_user):
    pid, owner, _ = project
    client.patch(f"/api/projects/{pid}", json={"is_public": True}, headers=owner)
    _, other = make_user("analyst")
    assert client.get(f"/api/projects/{pid}").status_code == 200          # anonymous read
    assert client.get(f"/api/projects/{pid}/areas").status_code == 200
    assert client.patch(f"/api/projects/{pid}", json={"name": "x"}, headers=other).status_code == 403
    assert client.get("/api/projects", params={"scope": "public"}, headers=other).json()["total"] == 1


def test_admin_can_manage_any_project(client, project, make_user):
    pid, _, _ = project
    _, admin = make_user("admin")
    assert client.patch(f"/api/projects/{pid}", json={"description": "reviewed"}, headers=admin).status_code == 200
    assert client.get("/api/projects", params={"scope": "all"}, headers=admin).json()["total"] == 1
    _, analyst = make_user("analyst")
    assert client.get("/api/projects", params={"scope": "all"}, headers=analyst).status_code == 403


def test_upload_valid_areas(client, project):
    pid, headers, _ = project
    r = upload(client, pid, headers, fc(poly("Neustadt", NEUSTADT), poly("Altstadt", ALTSTADT)),
               area_type="neighbourhood")
    assert r.status_code == 201, r.text
    created = r.json()["created"]
    assert [a["name"] for a in created] == ["Neustadt", "Altstadt"]
    assert all(0.9 < a["area_km2"] < 1.1 for a in created)   # geodesic area ≈ 1 km²
    areas = client.get(f"/api/projects/{pid}/areas", headers=headers).json()
    assert areas["metadata"]["total"] == 2 and areas["features"][0]["properties"]["area_type"] == "neighbourhood"
    assert client.get(f"/api/projects/{pid}", headers=headers).json()["area_count"] == 2


def test_upload_accepts_bare_geometry(client, project):
    pid, headers, _ = project
    r = upload(client, pid, headers, {"type": "Polygon", "coordinates": [NEUSTADT]})
    assert r.status_code == 201 and r.json()["created"][0]["name"] == "Area 1"


def test_self_intersection_repaired_with_warning(client, project):
    pid, headers, _ = project
    bowtie = [[13.745, 51.062], [13.759, 51.071], [13.759, 51.062], [13.745, 51.071], [13.745, 51.062]]
    r = upload(client, pid, headers, fc(poly("Bowtie", bowtie)))
    assert r.status_code == 201 and "repaired" in r.json()["warnings"][0]


@pytest.mark.parametrize("doc,needle", [
    (fc(poly("Projected", [[411000, 5655000], [412000, 5655000], [412000, 5656000], [411000, 5655000]])),
     "projected CRS"),
    (fc({"type": "Feature", "properties": {"name": "Line"},
         "geometry": {"type": "LineString", "coordinates": [[13.7, 51.0], [13.8, 51.1]]}}), "not allowed"),
    (fc(poly("Berlin", [[13.38, 52.51], [13.40, 52.51], [13.40, 52.52], [13.38, 52.51]])), "km from the city"),
    (fc(poly("Swapped", [[51.062, 13.745], [51.062, 13.759], [51.071, 13.759], [51.062, 13.745]])), "km from"),
    (fc(poly("Huge", [[10.0, 48.0], [17.0, 48.0], [17.0, 54.0], [10.0, 48.0]])), "exceeds limit"),
    (fc(poly("Same", NEUSTADT), poly("Same", ALTSTADT)), "duplicate name"),
    ({"type": "FeatureCollection", "features": [], "crs": {"type": "name", "properties": {"name": "EPSG:25833"}}},
     "not supported"),
    ({"type": "Point", "coordinates": [13.7, 51.0]}, "Expected a GeoJSON"),
    (fc(), "No features"),
])
def test_upload_rejections(client, project, doc, needle):
    pid, headers, _ = project
    r = upload(client, pid, headers, doc)
    assert r.status_code in (413, 422), r.text
    assert needle in json.dumps(r.json())
    assert client.get(f"/api/projects/{pid}", headers=headers).json()["area_count"] == 0  # all-or-nothing


def test_upload_partial_failure_saves_nothing(client, project):
    pid, headers, _ = project
    line = {"type": "Feature", "properties": {}, "geometry": {"type": "LineString", "coordinates": [[13.7, 51], [13.8, 51]]}}
    r = upload(client, pid, headers, fc(poly("Good", NEUSTADT), line))
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_features"
    assert client.get(f"/api/projects/{pid}", headers=headers).json()["area_count"] == 0


def test_upload_size_type_and_json_limits(client, project, monkeypatch):
    from app.core.config import get_settings

    pid, headers, _ = project
    assert upload(client, pid, headers, None, raw=b"not json").status_code == 422
    assert upload(client, pid, headers, None, raw=b"\x89PNG", ctype="image/png").status_code == 415
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 1024)
    big = fc(*[poly(f"A{i}", NEUSTADT) for i in range(30)])
    r = upload(client, pid, headers, big)
    assert r.status_code == 413 and r.json()["error"]["code"] == "file_too_large"
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 5 * 1024 * 1024)
    monkeypatch.setattr(get_settings(), "max_upload_features", 3)
    assert upload(client, pid, headers, big).json()["error"]["code"] == "too_many_features"


def test_existing_names_conflict(client, project):
    pid, headers, _ = project
    upload(client, pid, headers, fc(poly("Neustadt", NEUSTADT)))
    r = upload(client, pid, headers, fc(poly("Neustadt", ALTSTADT)))
    assert r.status_code == 409 and r.json()["error"]["details"] == ["Neustadt"]


def test_viewer_cannot_upload_even_to_own_project(client, project, make_user, seeded_engine):
    from sqlalchemy import text
    pid, headers, uid = project
    with seeded_engine.begin() as c:
        c.execute(text("UPDATE users SET role = 'viewer' WHERE id = :u"), {"u": uid})
    assert upload(client, pid, headers, fc(poly("N", NEUSTADT))).status_code == 403


def test_delete_area_and_project_cascade(client, project, seeded_engine):
    from sqlalchemy import text
    pid, headers, _ = project
    ids = [a["id"] for a in upload(client, pid, headers, fc(poly("N", NEUSTADT), poly("A", ALTSTADT))).json()["created"]]
    assert client.delete(f"/api/projects/{pid}/areas/{ids[0]}", headers=headers).status_code == 204
    assert client.delete(f"/api/projects/{pid}", headers=headers).status_code == 204
    with seeded_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM analysis_areas WHERE id = ANY(:i)"), {"i": ids}).scalar() == 0
    assert client.get(f"/api/projects/{pid}", headers=headers).status_code == 404
