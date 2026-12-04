"""Per-cell input values on UHVI rows (Stage 8 dashboard).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-03

Each vulnerability_results row already stores its normalised scores (0–100).
The dashboard also needs the physical values behind them – land surface
temperature (°C), NDVI, people in the cell, built-up share (%), and the social
indicator's own value – for histograms, the LST–NDVI relationship and hotspot
tables. NULL means no data, as everywhere.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

T = "vulnerability_results"
CHECKS = {
    "lst_day_c_plausible": "lst_day_c IS NULL OR lst_day_c BETWEEN -90 AND 100",
    "ndvi_range": "ndvi IS NULL OR ndvi BETWEEN -1 AND 1",
    "population_non_negative": "population_count IS NULL OR population_count >= 0",
    "builtup_pct_range": "builtup_pct IS NULL OR builtup_pct BETWEEN 0 AND 100",
}


def upgrade() -> None:
    for col in ("lst_day_c", "ndvi", "population_count", "builtup_pct", "social_value"):
        op.add_column(T, sa.Column(col, sa.Double()))
    for name, expr in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_{T}_{name}"), T, expr)


def downgrade() -> None:
    for name in CHECKS:
        op.drop_constraint(op.f(f"ck_{T}_{name}"), T, type_="check")
    for col in ("social_value", "builtup_pct", "population_count", "ndvi", "lst_day_c"):
        op.drop_column(T, col)
