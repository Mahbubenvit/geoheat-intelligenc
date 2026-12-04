"""Vulnerability results, background jobs, users and reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin
from app.models.reference import geom

UHVI_CLASSES = ("Very Low", "Low", "Moderate", "High", "Very High")
JOB_TYPES = (
    "ingest_boundary", "ingest_green_spaces", "ingest_satellite", "ingest_population", "ingest_all",
    "heat", "vegetation", "population", "green_space", "vulnerability", "full", "sensitivity",
)
CLASSIFICATION_METHODS = ("equal_interval", "quantile", "jenks")
JOB_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")
USER_ROLES = ("viewer", "analyst", "admin")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ",".join(f"'{v}'" for v in values) + ")"


def _score_check(col: str) -> CheckConstraint:
    return CheckConstraint(f"{col} IS NULL OR {col} BETWEEN 0 AND 100", name=f"{col}_range")


class AnalysisJob(CreatedAtMixin, Base):
    __tablename__ = "analysis_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"))
    job_type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="queued")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    parameters: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (
        CheckConstraint(f"job_type IN {_in(JOB_TYPES)}", name="job_type_valid"),
        CheckConstraint(f"status IN {_in(JOB_STATUSES)}", name="status_valid"),
        CheckConstraint(
            "completed_at IS NULL OR started_at IS NULL OR completed_at >= started_at",
            name="time_order",
        ),
        CheckConstraint(
            "status <> 'failed' OR error_message IS NOT NULL", name="failed_has_error"
        ),
        CheckConstraint("jsonb_typeof(parameters) = 'object'", name="parameters_is_object"),
        Index("ix_analysis_jobs_city_id_created_at", "city_id", "created_at"),
        Index("ix_analysis_jobs_project_id", "project_id"),
        Index("ix_analysis_jobs_requested_by", "requested_by"),
        # Workers poll for queued jobs – keep that lookup tiny.
        Index(
            "ix_analysis_jobs_status_active",
            "status",
            "created_at",
            postgresql_where=text("status IN ('queued','running')"),
        ),
    )


class VulnerabilityResult(CreatedAtMixin, Base):
    """UHVI for one spatial unit (grid cell or analysis area).

    UHVI = Σ wᵢ · scoreᵢ over components normalised to 0–100. The weights used
    and the model version are stored on every row so results stay reproducible
    after an administrator recalibrates the model.
    """

    __tablename__ = "vulnerability_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    analysis_area_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_areas.id", ondelete="CASCADE")
    )
    analysis_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_jobs.id", ondelete="SET NULL")
    )
    heat_score: Mapped[float | None] = mapped_column(Double)
    population_score: Mapped[float | None] = mapped_column(Double)
    vegetation_score: Mapped[float | None] = mapped_column(Double)
    builtup_score: Mapped[float | None] = mapped_column(Double)
    social_score: Mapped[float | None] = mapped_column(Double)
    final_uhvi: Mapped[float | None] = mapped_column(Double)
    # Physical inputs behind the scores (Stage 8), NULL = no data.
    lst_day_c: Mapped[float | None] = mapped_column(Double)
    ndvi: Mapped[float | None] = mapped_column(Double)
    population_count: Mapped[float | None] = mapped_column(Double)
    builtup_pct: Mapped[float | None] = mapped_column(Double)
    social_value: Mapped[float | None] = mapped_column(Double)
    classification: Mapped[str | None] = mapped_column(String(20))
    model_version: Mapped[str] = mapped_column(String(40), nullable=False)
    weights: Mapped[dict[str, float]] = mapped_column(JSONB, nullable=False)
    classification_method: Mapped[str] = mapped_column(String(20), nullable=False, server_default="equal_interval")
    class_breaks: Mapped[list[float] | None] = mapped_column(JSONB)
    #: Share of Monte Carlo weight draws that keep this unit's class (sensitivity job).
    class_stability: Mapped[float | None] = mapped_column(Double)
    analysis_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    geometry = geom("MULTIPOLYGON")
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    __table_args__ = (
        _score_check("heat_score"),
        _score_check("population_score"),
        _score_check("vegetation_score"),
        _score_check("builtup_score"),
        _score_check("social_score"),
        _score_check("final_uhvi"),
        CheckConstraint(f"classification_method IN {_in(CLASSIFICATION_METHODS)}",
                        name="classification_method_valid"),
        CheckConstraint("class_breaks IS NULL OR jsonb_typeof(class_breaks) = 'array'", name="class_breaks_is_array"),
        CheckConstraint("class_stability IS NULL OR class_stability BETWEEN 0 AND 1", name="class_stability_range"),
        CheckConstraint("lst_day_c IS NULL OR lst_day_c BETWEEN -90 AND 100", name="lst_day_c_plausible"),
        CheckConstraint("ndvi IS NULL OR ndvi BETWEEN -1 AND 1", name="ndvi_range"),
        CheckConstraint("population_count IS NULL OR population_count >= 0", name="population_non_negative"),
        CheckConstraint("builtup_pct IS NULL OR builtup_pct BETWEEN 0 AND 100", name="builtup_pct_range"),
        CheckConstraint(
            f"classification IS NULL OR classification IN {_in(UHVI_CLASSES)}",
            name="classification_valid",
        ),
        # A missing index value must not carry a class (no "Very Low" for no-data).
        CheckConstraint(
            "(final_uhvi IS NULL) = (classification IS NULL)", name="class_iff_score"
        ),
        CheckConstraint(
            "jsonb_typeof(weights) = 'object' AND weights ?& array['H','P','G','B']",
            name="weights_have_components",
        ),
        Index("ix_vulnerability_results_city_id_analysis_date", "city_id", "analysis_date"),
        Index("ix_vulnerability_results_analysis_area_id", "analysis_area_id"),
        Index("ix_vulnerability_results_analysis_job_id", "analysis_job_id"),
        Index("ix_vulnerability_results_geometry", "geometry", postgresql_using="gist"),
    )


class User(CreatedAtMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, server_default="viewer")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))

    __table_args__ = (
        CheckConstraint(f"role IN {_in(USER_ROLES)}", name="role_valid"),
        CheckConstraint("email ~* '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'", name="email_format"),
        # Never allow a plaintext password to slip in: require a known hash format.
        CheckConstraint("password_hash ~ '^\\$(argon2id|2[aby])\\$'", name="password_is_hashed"),
        Index("uq_users_email_lower", text("lower(email)"), unique=True),
    )


class Report(CreatedAtMixin, Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    report_type: Mapped[str] = mapped_column(String(40), nullable=False)
    file_url: Mapped[str | None] = mapped_column(Text)
    parameters: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        CheckConstraint(
            "report_type IN ('city_summary','city_comparison','vulnerability','action_plan')",
            name="report_type_valid",
        ),
        CheckConstraint("file_url IS NULL OR file_url ~ '^(s3|gs|file|https?)://'", name="file_url_scheme"),
        Index("ix_reports_user_id", "user_id"),
        Index("ix_reports_city_id", "city_id"),
    )
