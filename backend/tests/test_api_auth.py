"""Authentication, tokens and role-based access control."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from tests.conftest import PASSWORD


def test_register_login_me(client):
    r = client.post("/api/auth/register", json={"name": "Ada", "email": "Ada@Example.org", "password": PASSWORD})
    assert r.status_code == 201, r.text
    assert r.json()["role"] == "viewer" and r.json()["email"] == "ada@example.org"
    assert "password" not in r.text and "hash" not in r.text

    tok = client.post("/api/auth/login", data={"username": "ADA@example.org", "password": PASSWORD})
    assert tok.status_code == 200 and tok.json()["token_type"] == "bearer"
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
    assert me.json()["email"] == "ada@example.org"


def test_duplicate_email_case_insensitive(client):
    body = {"name": "A", "email": "dup@example.org", "password": PASSWORD}
    assert client.post("/api/auth/register", json=body).status_code == 201
    r = client.post("/api/auth/register", json={**body, "email": "DUP@example.org"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"


@pytest.mark.parametrize("password", ["short1!", "onlyletterslong", "1234567890123", "aaaaaaaaaa1"])
def test_weak_passwords_rejected(client, password):
    r = client.post("/api/auth/register", json={"name": "A", "email": "w@example.org", "password": password})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_registration_can_be_disabled(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "allow_registration", False)
    r = client.post("/api/auth/register", json={"name": "A", "email": "x@example.org", "password": PASSWORD})
    assert r.status_code == 403


def test_wrong_password_and_unknown_user_look_identical(client, make_user):
    make_user("viewer")
    bad_pw = client.post("/api/auth/login", data={"username": "viewer1@example.org", "password": "Wrong-pass-99"})
    no_user = client.post("/api/auth/login", data={"username": "nobody@example.org", "password": "Wrong-pass-99"})
    assert bad_pw.status_code == no_user.status_code == 401
    assert bad_pw.json()["error"]["message"] == no_user.json()["error"]["message"]


def test_inactive_user_cannot_log_in(client, make_user):
    make_user("analyst", active=False)
    r = client.post("/api/auth/login", data={"username": "analyst1@example.org", "password": PASSWORD})
    assert r.status_code == 401


@pytest.mark.parametrize("token", ["garbage", "a.b.c"])
def test_invalid_tokens_rejected(client, token):
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401 and r.headers["WWW-Authenticate"] == "Bearer"


def test_expired_and_forged_tokens_rejected(client, make_user):
    from app.core.config import get_settings

    uid, _ = make_user("admin")
    now = datetime.now(UTC)
    expired = jwt.encode({"sub": str(uid), "iss": "geoheat", "exp": now - timedelta(minutes=1)},
                         get_settings().secret_key, algorithm="HS256")
    forged = jwt.encode({"sub": str(uid), "iss": "geoheat", "exp": now + timedelta(hours=1)},
                        "not-the-server-secret-but-long-enough-0123456789", algorithm="HS256")
    for t in (expired, forged):
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_missing_token(client):
    assert client.get("/api/auth/me").status_code == 401


def test_role_hierarchy(client, make_user, dresden_id):
    _, viewer = make_user("viewer")
    _, analyst = make_user("analyst")
    _, admin = make_user("admin")
    run = {"city_id": dresden_id}
    assert client.post("/api/analysis/run", json=run, headers=viewer).status_code == 403
    assert client.post("/api/analysis/run", json=run, headers=analyst).status_code == 202
    assert client.get("/api/users", headers=analyst).status_code == 403
    assert client.get("/api/users", headers=admin).status_code == 200


def test_role_change_takes_effect_immediately(client, make_user, dresden_id):
    """Roles are read from the DB on each request, not trusted from the token."""
    uid, analyst = make_user("analyst")
    _, admin = make_user("admin")
    assert client.patch(f"/api/users/{uid}", json={"role": "viewer"}, headers=admin).status_code == 200
    assert client.post("/api/analysis/run", json={"city_id": dresden_id}, headers=analyst).status_code == 403
    client.patch(f"/api/users/{uid}", json={"is_active": False}, headers=admin)
    assert client.get("/api/auth/me", headers=analyst).status_code == 401


def test_admin_cannot_lock_themselves_out(client, make_user):
    uid, admin = make_user("admin")
    r = client.patch(f"/api/users/{uid}", json={"role": "viewer"}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "self_lockout"


def test_user_list_filters(client, make_user):
    _, admin = make_user("admin")
    make_user("viewer")
    make_user("viewer")
    r = client.get("/api/users", params={"role": "viewer", "limit": 1}, headers=admin).json()
    assert r["total"] == 2 and len(r["items"]) == 1


def test_create_user_script(seeded_engine, monkeypatch, client):
    from scripts import create_user

    monkeypatch.setenv("GEOHEAT_NEW_USER_PASSWORD", PASSWORD)
    create_user.main(["--email", "boss@example.org", "--role", "admin"])
    r = client.post("/api/auth/login", data={"username": "boss@example.org", "password": PASSWORD})
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["role"] == "admin"
