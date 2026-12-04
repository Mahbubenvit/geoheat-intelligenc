"""Ingestion job types for real data integration (Stage 5).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-03

Adds ingest_green_spaces, ingest_satellite, ingest_population and ingest_all to
the allowed analysis_jobs.job_type values (ingest_boundary already existed).
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = ("ingest_boundary", "heat", "vegetation", "population", "green_space", "vulnerability", "full")
NEW = ("ingest_boundary", "ingest_green_spaces", "ingest_satellite", "ingest_population", "ingest_all",
       "heat", "vegetation", "population", "green_space", "vulnerability", "full")


def _check(values: tuple[str, ...]) -> str:
    return "job_type IN (" + ",".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_analysis_jobs_job_type_valid"), "analysis_jobs", type_="check")
    op.create_check_constraint(op.f("ck_analysis_jobs_job_type_valid"), "analysis_jobs", _check(NEW))


def downgrade() -> None:
    op.execute("DELETE FROM analysis_jobs WHERE job_type IN "
               "('ingest_green_spaces','ingest_satellite','ingest_population','ingest_all')")
    op.drop_constraint(op.f("ck_analysis_jobs_job_type_valid"), "analysis_jobs", type_="check")
    op.create_check_constraint(op.f("ck_analysis_jobs_job_type_valid"), "analysis_jobs", _check(OLD))
