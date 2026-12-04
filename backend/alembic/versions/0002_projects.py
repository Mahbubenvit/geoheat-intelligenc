"""Projects: user workspaces for one city; link analysis areas and jobs to them.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03

* analysis_areas: names were unique per city; now unique per project, and per
  city only among system areas (project_id IS NULL). Two users can each have
  a "Neustadt" area in their own projects.
* Downgrade restores the per-city uniqueness; it fails if project areas with
  duplicate names exist – delete or rename them first.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('projects',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('owner_id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('is_public', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('length(btrim(name)) > 0', name=op.f('ck_projects_name_not_blank')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_projects_city_id_cities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id'], name=op.f('fk_projects_owner_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_projects')),
    sa.UniqueConstraint('owner_id', 'name', name=op.f('uq_projects_owner_id_name'))
    )
    op.create_index('ix_projects_city_id', 'projects', ['city_id'], unique=False)
    op.create_index('ix_projects_owner_id', 'projects', ['owner_id'], unique=False)
    op.add_column('analysis_areas', sa.Column('project_id', sa.Integer(), nullable=True))
    op.drop_constraint(op.f('uq_analysis_areas_city_id_name'), 'analysis_areas', type_='unique')
    op.create_index('ix_analysis_areas_project_id', 'analysis_areas', ['project_id'], unique=False)
    op.create_index('uq_analysis_areas_city_id_name_system', 'analysis_areas', ['city_id', 'name'], unique=True, postgresql_where=sa.text('project_id IS NULL'))
    op.create_index('uq_analysis_areas_project_id_name', 'analysis_areas', ['project_id', 'name'], unique=True, postgresql_where=sa.text('project_id IS NOT NULL'))
    op.create_foreign_key(op.f('fk_analysis_areas_project_id_projects'), 'analysis_areas', 'projects', ['project_id'], ['id'], ondelete='CASCADE')
    op.add_column('analysis_jobs', sa.Column('project_id', sa.Integer(), nullable=True))
    op.create_index('ix_analysis_jobs_project_id', 'analysis_jobs', ['project_id'], unique=False)
    op.create_index('ix_analysis_jobs_requested_by', 'analysis_jobs', ['requested_by'], unique=False)
    op.create_foreign_key(op.f('fk_analysis_jobs_project_id_projects'), 'analysis_jobs', 'projects', ['project_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint(op.f('fk_analysis_jobs_project_id_projects'), 'analysis_jobs', type_='foreignkey')
    op.drop_index('ix_analysis_jobs_requested_by', table_name='analysis_jobs')
    op.drop_index('ix_analysis_jobs_project_id', table_name='analysis_jobs')
    op.drop_column('analysis_jobs', 'project_id')
    op.drop_constraint(op.f('fk_analysis_areas_project_id_projects'), 'analysis_areas', type_='foreignkey')
    op.drop_index('uq_analysis_areas_project_id_name', table_name='analysis_areas', postgresql_where=sa.text('project_id IS NOT NULL'))
    op.drop_index('uq_analysis_areas_city_id_name_system', table_name='analysis_areas', postgresql_where=sa.text('project_id IS NULL'))
    op.drop_index('ix_analysis_areas_project_id', table_name='analysis_areas')
    op.create_unique_constraint(op.f('uq_analysis_areas_city_id_name'), 'analysis_areas', ['city_id', 'name'], postgresql_nulls_not_distinct=False)
    op.drop_column('analysis_areas', 'project_id')
    op.drop_index('ix_projects_owner_id', table_name='projects')
    op.drop_index('ix_projects_city_id', table_name='projects')
    op.drop_table('projects')
