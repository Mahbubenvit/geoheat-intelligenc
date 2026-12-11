"""Settings parsing (environment variables / .env)."""

import pytest

from app.core.config import Settings


@pytest.mark.parametrize("raw", ["http://a.test, http://b.test", '["http://a.test","http://b.test"]'])
def test_cors_origins_accepts_csv_and_json(monkeypatch, raw):
    monkeypatch.setenv("GEOHEAT_CORS_ORIGINS", raw)
    assert Settings().cors_origins == ["http://a.test", "http://b.test"]


@pytest.mark.parametrize("secret", ["change-me-to-a-long-random-string", "short-but-not-default"])
def test_production_requires_strong_secret(monkeypatch, secret):
    monkeypatch.setenv("GEOHEAT_ENVIRONMENT", "production")
    monkeypatch.setenv("GEOHEAT_SECRET_KEY", secret)
    with pytest.raises(ValueError, match="GEOHEAT_SECRET_KEY"):
        Settings()


def test_env_example_loads(tmp_path, monkeypatch):
    """The shipped .env.example must parse as-is (inline comments, CSV lists)."""
    from pathlib import Path

    example = Path(__file__).resolve().parents[2] / ".env.example"
    env = tmp_path / ".env"
    env.write_text(example.read_text())
    for k in list(__import__("os").environ):
        if k.startswith("GEOHEAT_"):
            monkeypatch.delenv(k)
    s = Settings(_env_file=env)
    assert s.allow_registration is True and s.rate_limit_per_minute == 120
    assert s.cors_origins == ["http://localhost:5173"]


@pytest.mark.parametrize("scheme", ["postgresql://", "postgres://", "postgresql+psycopg://"])
def test_database_url_uses_psycopg_driver(monkeypatch, scheme):
    """Hosted databases (Neon, Supabase) give plain postgresql:// URLs."""
    monkeypatch.setenv("GEOHEAT_DATABASE_URL", f"{scheme}u:p@db.example/app?sslmode=require")
    assert Settings().database_url == "postgresql+psycopg://u:p@db.example/app?sslmode=require"
