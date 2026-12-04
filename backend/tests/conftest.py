"""Test fixtures. Tests run against a real PostGIS database (GEOHEAT_TEST_DATABASE_URL),
because the behaviour under test – spatial types, CHECK constraints, generated
columns, cascades, SKIP LOCKED job claiming – only exists in PostgreSQL."""

import os
import tempfile

# Configure the application for tests *before* the cached app settings are built.
# The test DB URL comes from GEOHEAT_TEST_DATABASE_URL in the environment or .env
# (Settings reads both); only that one value is read here.
from app.core.config import Settings

_settings_url = Settings().test_database_url
os.environ["GEOHEAT_DATABASE_URL"] = _settings_url
os.environ["GEOHEAT_ENVIRONMENT"] = "test"          # no in-process worker thread
os.environ["GEOHEAT_RATE_LIMIT_PER_MINUTE"] = "0"   # rate limiting is tested explicitly
os.environ["GEOHEAT_AUTH_RATE_LIMIT_PER_MINUTE"] = "0"
os.environ["GEOHEAT_REPORT_STORAGE_DIR"] = tempfile.mkdtemp(prefix="geoheat-reports-")
os.environ["GEOHEAT_RASTER_STORAGE_URL"] = "file://" + tempfile.mkdtemp(prefix="geoheat-rasters-")
os.environ["GEOHEAT_HTTP_CACHE_DIR"] = tempfile.mkdtemp(prefix="geoheat-http-")
os.environ["GEOHEAT_CONTACT_EMAIL"] = "tests@geoheat.dev"
os.environ["GEOHEAT_SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-hs256-0123456789"

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from alembic import command  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]
PASSWORD = "Correct-horse-42"

# Fixtures used by several modules (ingestion fakes, the synthetic analysed city).
pytest_plugins = ["tests.shared_fixtures"]


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"db_url={_settings_url}"]})()
    return cfg


def head_revision() -> str:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


@pytest.fixture(scope="session")
def db_url() -> str:
    return _settings_url


@pytest.fixture(scope="session")
def migrated_engine(db_url):
    """Fresh schema: downgrade to base, then upgrade to head."""
    engine = create_engine(db_url, future=True)
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        # Stop loudly: silently skipping DB tests makes a broken setup look green.
        safe_url = engine.url.render_as_string(hide_password=True)
        pytest.exit(
            f"\nCannot connect to the test database {safe_url}\n  {exc.__class__.__name__}: "
            f"{str(exc).strip().splitlines()[0]}\n"
            "Set GEOHEAT_TEST_DATABASE_URL in .env (see README > Troubleshooting).",
            returncode=1,
        )
    with engine.connect() as c:
        has_postgis = c.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'postgis'")).scalar()
        available = c.execute(text("SELECT 1 FROM pg_available_extensions WHERE name = 'postgis'")).scalar()
    if not has_postgis:  # pragma: no cover - environment guidance
        safe_url = engine.url.render_as_string(hide_password=True)
        u = engine.url
        hint = (f"Enable it once as a superuser:\n  psql -h {u.host} -p {u.port} -d {u.database} "
                "-f db/init/01_extensions.sql") if available else (
                "This PostgreSQL server has no PostGIS at all – point GEOHEAT_TEST_DATABASE_URL at the "
                "same server as GEOHEAT_DATABASE_URL (the one that has PostGIS).")
        pytest.exit(f"\nPostGIS is not enabled in the test database {safe_url}.\n{hint}", returncode=1)
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def seeded_engine(migrated_engine):
    from scripts import seed

    seed.run(with_sample=True)
    return migrated_engine


@pytest.fixture
def conn(seeded_engine):
    """A connection whose work is rolled back after each test."""
    with seeded_engine.connect() as connection:
        trans = connection.begin()
        try:
            yield connection
        finally:
            trans.rollback()


# ----------------------------------------------------------------------------- API
@pytest.fixture(scope="session")
def app(seeded_engine):
    from app.main import app as fastapi_app

    return fastapi_app


@pytest.fixture
def client(app, seeded_engine):
    """TestClient on a clean slate: users, projects, jobs, reports and job-produced
    results from earlier tests are removed (reference + sample data are kept)."""
    from fastapi.testclient import TestClient

    with seeded_engine.begin() as c:
        c.execute(text("DELETE FROM vulnerability_results WHERE analysis_job_id IS NOT NULL"))
        c.execute(text("DELETE FROM reports"))
        c.execute(text("DELETE FROM analysis_jobs"))
        c.execute(text("DELETE FROM projects"))
        c.execute(text("DELETE FROM users"))
    app.state.rate_limiter.reset()
    app.state.auth_rate_limiter.reset()
    with TestClient(app) as tc:
        yield tc


@pytest.fixture
def make_user(seeded_engine, client):
    """Create a user with a role and return (user_id, auth headers)."""
    from app.core.security import hash_password

    counter = iter(range(1, 1000))

    def _make(role: str = "viewer", *, active: bool = True) -> tuple[int, dict]:
        email = f"{role}{next(counter)}@example.org"
        with seeded_engine.begin() as c:
            uid = c.execute(text(
                "INSERT INTO users (name, email, password_hash, role, is_active) "
                "VALUES (:n, :e, :h, :r, :a) RETURNING id"),
                {"n": role.title(), "e": email, "h": hash_password(PASSWORD), "r": role, "a": active},
            ).scalar_one()
        if not active:
            return uid, {}
        r = client.post("/api/auth/login", data={"username": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return uid, {"Authorization": f"Bearer {r.json()['access_token']}"}

    return _make


@pytest.fixture
def dresden_id(seeded_engine) -> int:
    with seeded_engine.connect() as c:
        return c.execute(text("SELECT id FROM cities WHERE city_code = 'DEU-DRESDEN'")).scalar_one()


@pytest.fixture
def berlin_id(seeded_engine) -> int:
    with seeded_engine.connect() as c:
        return c.execute(text("SELECT id FROM cities WHERE city_code = 'DEU-BERLIN'")).scalar_one()
