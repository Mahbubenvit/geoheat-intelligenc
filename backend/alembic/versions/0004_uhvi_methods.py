"""UHVI model refinements (Stage 7).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-03

* vulnerability_results: optional social component ``social_score`` (S), the
  ``classification_method`` and ``class_breaks`` used for the run, and
  ``class_stability`` from a weight sensitivity analysis (share of Monte Carlo
  weight draws that keep the unit's class).
* analysis_jobs: job type ``sensitivity``.
* satellite_observations: product type ``SOCIAL`` (a user-supplied indicator).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = ("ingest_boundary", "ingest_green_spaces", "ingest_satellite", "ingest_population", "ingest_all",
       "heat", "vegetation", "population", "green_space", "vulnerability", "full")
NEW = (*OLD, "sensitivity")
T = "vulnerability_results"
PT_OLD = ("LST_DAY", "LST_NIGHT", "LST", "NDVI", "SURFACE_REFLECTANCE", "LAND_COVER", "BUILT_UP", "POPULATION")
PT_NEW = (*PT_OLD, "SOCIAL")


def _pt(values: tuple[str, ...]) -> str:
    return "product_type IN (" + ",".join(f"'{v}'" for v in values) + ")"


def _check(values: tuple[str, ...]) -> str:
    return "job_type IN (" + ",".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.add_column(T, sa.Column("social_score", sa.Double()))
    op.add_column(T, sa.Column("classification_method", sa.String(20), nullable=False,
                               server_default="equal_interval"))
    op.add_column(T, sa.Column("class_breaks", postgresql.JSONB()))
    op.add_column(T, sa.Column("class_stability", sa.Double()))
    op.create_check_constraint(op.f("ck_vulnerability_results_social_score_range"), T,
                               "social_score IS NULL OR social_score BETWEEN 0 AND 100")
    op.create_check_constraint(op.f("ck_vulnerability_results_classification_method_valid"), T,
                               "classification_method IN ('equal_interval','quantile','jenks')")
    op.create_check_constraint(op.f("ck_vulnerability_results_class_breaks_is_array"), T,
                               "class_breaks IS NULL OR jsonb_typeof(class_breaks) = 'array'")
    op.create_check_constraint(op.f("ck_vulnerability_results_class_stability_range"), T,
                               "class_stability IS NULL OR class_stability BETWEEN 0 AND 1")
    op.drop_constraint(op.f("ck_analysis_jobs_job_type_valid"), "analysis_jobs", type_="check")
    op.create_check_constraint(op.f("ck_analysis_jobs_job_type_valid"), "analysis_jobs", _check(NEW))
    op.drop_constraint(op.f("ck_satellite_observations_product_type_valid"), "satellite_observations", type_="check")
    op.create_check_constraint(op.f("ck_satellite_observations_product_type_valid"), "satellite_observations",
                               _pt(PT_NEW))


def downgrade() -> None:
    op.execute("DELETE FROM satellite_observations WHERE product_type = 'SOCIAL'")
    op.drop_constraint(op.f("ck_satellite_observations_product_type_valid"), "satellite_observations", type_="check")
    op.create_check_constraint(op.f("ck_satellite_observations_product_type_valid"), "satellite_observations",
                               _pt(PT_OLD))
    op.execute("DELETE FROM analysis_jobs WHERE job_type = 'sensitivity'")
    op.drop_constraint(op.f("ck_analysis_jobs_job_type_valid"), "analysis_jobs", type_="check")
    op.create_check_constraint(op.f("ck_analysis_jobs_job_type_valid"), "analysis_jobs", _check(OLD))
    for name in ("class_stability_range", "class_breaks_is_array", "classification_method_valid",
                 "social_score_range"):
        op.drop_constraint(op.f(f"ck_{T}_{name}"), T, type_="check")
    for col in ("class_stability", "class_breaks", "classification_method", "social_score"):
        op.drop_column(T, col)
