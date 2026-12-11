"""Application settings, loaded from environment variables (prefix GEOHEAT_)."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GEOHEAT_",
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://geoheat:geoheat@localhost:5432/geoheat"
    test_database_url: str = "postgresql+psycopg://geoheat:geoheat@localhost:5432/geoheat_test"

    secret_key: str = "change-me-to-a-long-random-string"
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_expire_minutes: int = Field(60, ge=5, le=24 * 60)
    allow_registration: bool = True
    # NoDecode: accept "a,b" from the environment, not only JSON lists.
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:5173"])

    # Abuse protection (in-process; put a reverse proxy limit in front in production)
    rate_limit_per_minute: int = Field(120, ge=0)  # 0 disables
    auth_rate_limit_per_minute: int = Field(10, ge=0)
    max_upload_bytes: int = Field(5 * 1024 * 1024, ge=1024)
    max_upload_features: int = Field(500, ge=1)
    max_upload_area_km2: float = Field(5000.0, gt=0)
    #: Social-indicator uploads (GeoTIFF / GeoPackage / GeoJSON) may be larger than area uploads.
    max_social_upload_bytes: int = Field(100 * 1024 * 1024, ge=1024)

    # Background jobs
    worker_in_process: bool = True
    history_auto_update: bool = True    # daily check for new satellite passes
    worker_poll_seconds: float = Field(2.0, gt=0)
    job_stale_after_minutes: int = Field(60, ge=1)

    # Local storage for generated reports (object storage in production)
    report_storage_dir: Path = BACKEND_DIR / "data" / "reports"

    raster_storage_url: str = "file://" + str(BACKEND_DIR / "data" / "rasters")
    stac_api_url: str = "https://planetarycomputer.microsoft.com/api/stac/v1"
    data_cache_dir: Path = BACKEND_DIR / "data" / "cache"

    # External open-data services (all free, no API keys). OSM services require an
    # identifying User-Agent; set a contact address so operators can reach you.
    contact_email: str = ""
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    worldpop_api_url: str = "https://www.worldpop.org/rest/data/pop"
    http_timeout_seconds: float = Field(120.0, gt=0)
    http_cache_dir: Path = BACKEND_DIR / "data" / "cache" / "http"

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _psycopg_driver(cls, v: str) -> str:
        """Hosted databases (Neon, Supabase) hand out ``postgresql://`` URLs; use the psycopg 3 driver."""
        for prefix in ("postgresql://", "postgres://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("data_cache_dir", "report_storage_dir", "http_cache_dir")
    @classmethod
    def _resolve_cache_dir(cls, v: Path) -> Path:
        return v if v.is_absolute() else (BACKEND_DIR / v).resolve()

    @field_validator("secret_key")
    @classmethod
    def _secret_not_default_in_prod(cls, v, info):
        if info.data.get("environment") == "production" and (v.startswith("change-me") or len(v) < 32):
            raise ValueError("GEOHEAT_SECRET_KEY must be a random string of 32+ characters in production")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
