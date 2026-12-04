"""Initial GeoHeat schema: 13 tables, constraints, GiST/B-tree/GIN indexes.

Revision ID: 0001
Revises:
Create Date: 2026-12-03

Notes
-----
* All geometries are EPSG:4326. Area columns are GENERATED from the geometry
  on the WGS 84 ellipsoid (``ST_Area(geom::geography)``), so they can never
  disagree with it.
* Validity, value-range and enumeration rules are CHECK constraints so that
  every writer (API, pipeline, psql) is held to them.
* Downgrade leaves the PostGIS / pg_trgm extensions installed: they may be
  shared with other schemas and dropping PostGIS is destructive.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ensure_extension(name: str) -> None:
    """Create an extension if missing; explain clearly when that is impossible."""
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = :n"), {"n": name}).scalar():
        return
    where = f"database '{conn.engine.url.database}' on {conn.engine.url.host}:{conn.engine.url.port}"
    if not conn.execute(sa.text("SELECT 1 FROM pg_available_extensions WHERE name = :n"), {"n": name}).scalar():
        raise RuntimeError(
            f"The '{name}' extension is not installed on the PostgreSQL server for {where}. "
            "Use a server that includes PostGIS (e.g. Postgres.app, postgis/postgis Docker image) "
            "and point GEOHEAT_DATABASE_URL / GEOHEAT_TEST_DATABASE_URL at it.")
    try:
        with conn.begin_nested():
            conn.execute(sa.text(f'CREATE EXTENSION IF NOT EXISTS "{name}"'))
    except sa.exc.ProgrammingError as exc:
        raise RuntimeError(
            f"Not allowed to create the '{name}' extension in {where}. Run once as a superuser: "
            f"psql -h {conn.engine.url.host} -p {conn.engine.url.port} -d {conn.engine.url.database} "
            f"-c 'CREATE EXTENSION {name};'  (or backend/db/init/01_extensions.sql)") from exc


def upgrade() -> None:
    # Creating extensions needs superuser (or owner on managed Postgres). If they
    # already exist – e.g. created by db/init/01_extensions.sql – nothing is required.
    _ensure_extension("postgis")
    _ensure_extension("pg_trgm")

    op.create_table('countries',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('iso_code', sa.String(length=3), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('continent', sa.String(length=40), nullable=False),
    sa.Column('geometry', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry', nullable=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("continent IN ('Africa','Antarctica','Asia','Europe','North America','Oceania','South America','Seven seas (open ocean)')", name=op.f('ck_countries_continent_valid')),
    sa.CheckConstraint("iso_code ~ '^[A-Z0-9]{3}$'", name=op.f('ck_countries_iso_code_format')),
    sa.CheckConstraint('ST_IsValid(geometry)', name=op.f('ck_countries_geometry_valid')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_countries')),
    sa.UniqueConstraint('iso_code', name=op.f('uq_countries_iso_code'))
    )
    op.create_index('ix_countries_geometry', 'countries', ['geometry'], unique=False, postgresql_using='gist')
    op.create_table('data_sources',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('provider', sa.String(length=200), nullable=False),
    sa.Column('dataset_name', sa.String(length=200), nullable=False),
    sa.Column('license', sa.String(length=200), nullable=False),
    sa.Column('update_frequency', sa.String(length=100), nullable=True),
    sa.Column('documentation_url', sa.Text(), nullable=True),
    sa.Column('metadata', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("documentation_url IS NULL OR documentation_url ~* '^https?://'", name=op.f('ck_data_sources_documentation_url_http')),
    sa.CheckConstraint("jsonb_typeof(metadata) = 'object'", name=op.f('ck_data_sources_metadata_is_object')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_data_sources')),
    sa.UniqueConstraint('name', name=op.f('uq_data_sources_name'))
    )
    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('role', sa.String(length=20), server_default='viewer', nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("email ~* '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'", name=op.f('ck_users_email_format')),
    sa.CheckConstraint("password_hash ~ '^\\$(argon2id|2[aby])\\$'", name=op.f('ck_users_password_is_hashed')),
    sa.CheckConstraint("role IN ('viewer','analyst','admin')", name=op.f('ck_users_role_valid')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users'))
    )
    op.create_index('uq_users_email_lower', 'users', [sa.literal_column('lower(email)')], unique=True)
    op.create_table('cities',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('country_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('name_ascii', sa.String(length=200), nullable=False),
    sa.Column('admin1_name', sa.String(length=200), nullable=True),
    sa.Column('city_code', sa.String(length=64), nullable=False),
    sa.Column('population', sa.BigInteger(), nullable=True),
    sa.Column('population_source', sa.String(length=200), nullable=True),
    sa.Column('area_km2', sa.Double(), sa.Computed('ST_Area(geometry::geography) / 1000000.0', persisted=True), nullable=True),
    sa.Column('geometry', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('latitude', sa.Double(), nullable=False),
    sa.Column('longitude', sa.Double(), nullable=False),
    sa.Column('location', Geometry(geometry_type='POINT', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), sa.Computed('ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)', persisted=True), nullable=True),
    sa.Column('source', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=60), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("city_code ~ '^[A-Z0-9-]+$'", name=op.f('ck_cities_city_code_format')),
    sa.CheckConstraint('geometry IS NULL OR ST_IsValid(geometry)', name=op.f('ck_cities_geometry_valid')),
    sa.CheckConstraint('latitude BETWEEN -90 AND 90', name=op.f('ck_cities_latitude_range')),
    sa.CheckConstraint('longitude BETWEEN -180 AND 180', name=op.f('ck_cities_longitude_range')),
    sa.CheckConstraint('population IS NULL OR population >= 0', name=op.f('ck_cities_population_non_negative')),
    sa.ForeignKeyConstraint(['country_id'], ['countries.id'], name=op.f('fk_cities_country_id_countries'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cities')),
    sa.UniqueConstraint('city_code', name=op.f('uq_cities_city_code')),
    sa.UniqueConstraint('source', 'source_id', name=op.f('uq_cities_source_source_id'))
    )
    op.create_index('ix_cities_country_id', 'cities', ['country_id'], unique=False)
    op.create_index('ix_cities_geometry', 'cities', ['geometry'], unique=False, postgresql_using='gist')
    op.create_index('ix_cities_location', 'cities', ['location'], unique=False, postgresql_using='gist')
    op.create_index('ix_cities_name_ascii_trgm', 'cities', [sa.literal_column('lower(name_ascii) gin_trgm_ops')], unique=False, postgresql_using='gin')
    op.create_index('ix_cities_population', 'cities', [sa.literal_column('population DESC NULLS LAST')], unique=False)
    op.create_table('analysis_areas',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('area_type', sa.String(length=40), server_default='custom', nullable=False),
    sa.Column('boundary_geometry', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry', nullable=False), nullable=False),
    sa.Column('area_km2', sa.Double(), sa.Computed('ST_Area(boundary_geometry::geography) / 1000000.0', persisted=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("area_type IN ('city_boundary','district','neighbourhood','grid','custom')", name=op.f('ck_analysis_areas_area_type_valid')),
    sa.CheckConstraint('ST_IsValid(boundary_geometry)', name=op.f('ck_analysis_areas_boundary_valid')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_analysis_areas_city_id_cities'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_analysis_areas')),
    sa.UniqueConstraint('city_id', 'name', name=op.f('uq_analysis_areas_city_id_name'))
    )
    op.create_index('ix_analysis_areas_boundary_geometry', 'analysis_areas', ['boundary_geometry'], unique=False, postgresql_using='gist')
    op.create_index('ix_analysis_areas_city_id', 'analysis_areas', ['city_id'], unique=False)
    op.create_table('analysis_jobs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('requested_by', sa.Integer(), nullable=True),
    sa.Column('job_type', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), server_default='queued', nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('parameters', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('result_summary', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("job_type IN ('ingest_boundary','heat','vegetation','population','green_space','vulnerability','full')", name=op.f('ck_analysis_jobs_job_type_valid')),
    sa.CheckConstraint("jsonb_typeof(parameters) = 'object'", name=op.f('ck_analysis_jobs_parameters_is_object')),
    sa.CheckConstraint("status <> 'failed' OR error_message IS NOT NULL", name=op.f('ck_analysis_jobs_failed_has_error')),
    sa.CheckConstraint("status IN ('queued','running','succeeded','failed','cancelled')", name=op.f('ck_analysis_jobs_status_valid')),
    sa.CheckConstraint('completed_at IS NULL OR started_at IS NULL OR completed_at >= started_at', name=op.f('ck_analysis_jobs_time_order')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_analysis_jobs_city_id_cities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['requested_by'], ['users.id'], name=op.f('fk_analysis_jobs_requested_by_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_analysis_jobs'))
    )
    op.create_index('ix_analysis_jobs_city_id_created_at', 'analysis_jobs', ['city_id', 'created_at'], unique=False)
    op.create_index('ix_analysis_jobs_status_active', 'analysis_jobs', ['status', 'created_at'], unique=False, postgresql_where=sa.text("status IN ('queued','running')"))
    op.create_table('green_spaces',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('data_source_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=300), nullable=True),
    sa.Column('green_space_type', sa.String(length=40), nullable=False),
    sa.Column('area_m2', sa.Double(), sa.Computed('ST_Area(geometry::geography)', persisted=True), nullable=False),
    sa.Column('geometry', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry', nullable=False), nullable=False),
    sa.Column('source', sa.String(length=120), nullable=False),
    sa.Column('source_feature_id', sa.String(length=80), nullable=True),
    sa.Column('is_public', sa.Boolean(), nullable=True),
    sa.Column('is_sample', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("green_space_type IN ('park','forest','garden','meadow','grassland','cemetery','allotment','playground','nature_reserve','recreation_ground','tree_cover','other')", name=op.f('ck_green_spaces_type_valid')),
    sa.CheckConstraint('ST_IsValid(geometry)', name=op.f('ck_green_spaces_geometry_valid')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_green_spaces_city_id_cities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['data_source_id'], ['data_sources.id'], name=op.f('fk_green_spaces_data_source_id_data_sources'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_green_spaces')),
    sa.UniqueConstraint('city_id', 'source', 'source_feature_id', name=op.f('uq_green_spaces_city_id_source_source_feature_id'))
    )
    op.create_index('ix_green_spaces_city_id', 'green_spaces', ['city_id'], unique=False)
    op.create_index('ix_green_spaces_geometry', 'green_spaces', ['geometry'], unique=False, postgresql_using='gist')
    op.create_table('population_grids',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('data_source_id', sa.Integer(), nullable=True),
    sa.Column('source', sa.String(length=120), nullable=False),
    sa.Column('year', sa.Integer(), nullable=False),
    sa.Column('cell_resolution_m', sa.Double(), nullable=True),
    sa.Column('population_count', sa.Double(), nullable=True),
    sa.Column('grid_geometry', Geometry(geometry_type='POLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry', nullable=False), nullable=False),
    sa.Column('is_sample', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('cell_resolution_m IS NULL OR cell_resolution_m > 0', name=op.f('ck_population_grids_resolution_positive')),
    sa.CheckConstraint('population_count IS NULL OR population_count >= 0', name=op.f('ck_population_grids_population_non_negative')),
    sa.CheckConstraint('year BETWEEN 1975 AND 2100', name=op.f('ck_population_grids_year_range')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_population_grids_city_id_cities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['data_source_id'], ['data_sources.id'], name=op.f('fk_population_grids_data_source_id_data_sources'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_population_grids'))
    )
    op.create_index('ix_population_grids_city_id_source_year', 'population_grids', ['city_id', 'source', 'year'], unique=False)
    op.create_index('ix_population_grids_grid_geometry', 'population_grids', ['grid_geometry'], unique=False, postgresql_using='gist')
    op.create_table('reports',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('report_type', sa.String(length=40), nullable=False),
    sa.Column('file_url', sa.Text(), nullable=True),
    sa.Column('parameters', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("file_url IS NULL OR file_url ~ '^(s3|gs|file|https?)://'", name=op.f('ck_reports_file_url_scheme')),
    sa.CheckConstraint("report_type IN ('city_summary','city_comparison','vulnerability','action_plan')", name=op.f('ck_reports_report_type_valid')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_reports_city_id_cities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_reports_user_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_reports'))
    )
    op.create_index('ix_reports_city_id', 'reports', ['city_id'], unique=False)
    op.create_index('ix_reports_user_id', 'reports', ['user_id'], unique=False)
    op.create_table('satellite_observations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('data_source_id', sa.Integer(), nullable=True),
    sa.Column('satellite_name', sa.String(length=60), nullable=False),
    sa.Column('sensor_name', sa.String(length=60), nullable=False),
    sa.Column('product_type', sa.String(length=40), nullable=False),
    sa.Column('scene_id', sa.String(length=200), nullable=False),
    sa.Column('acquisition_date', sa.Date(), nullable=False),
    sa.Column('acquisition_end_date', sa.Date(), nullable=True),
    sa.Column('processing_date', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cloud_percentage', sa.Double(), nullable=True),
    sa.Column('source_dataset', sa.String(length=120), nullable=False),
    sa.Column('raster_storage_url', sa.Text(), nullable=True),
    sa.Column('band_information', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('spatial_resolution', sa.Double(), nullable=False),
    sa.Column('footprint', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('metadata', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('is_sample', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("jsonb_typeof(band_information) = 'object'", name=op.f('ck_satellite_observations_bands_is_object')),
    sa.CheckConstraint("jsonb_typeof(metadata) = 'object'", name=op.f('ck_satellite_observations_metadata_is_object')),
    sa.CheckConstraint("product_type IN ('LST_DAY','LST_NIGHT','LST','NDVI','SURFACE_REFLECTANCE','LAND_COVER','BUILT_UP','POPULATION')", name=op.f('ck_satellite_observations_product_type_valid')),
    sa.CheckConstraint("raster_storage_url IS NULL OR raster_storage_url ~ '^(s3|gs|file|https?)://'", name=op.f('ck_satellite_observations_raster_url_scheme')),
    sa.CheckConstraint('acquisition_end_date IS NULL OR acquisition_end_date >= acquisition_date', name=op.f('ck_satellite_observations_date_order')),
    sa.CheckConstraint('cloud_percentage IS NULL OR cloud_percentage BETWEEN 0 AND 100', name=op.f('ck_satellite_observations_cloud_range')),
    sa.CheckConstraint('spatial_resolution > 0', name=op.f('ck_satellite_observations_resolution_positive')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_satellite_observations_city_id_cities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['data_source_id'], ['data_sources.id'], name=op.f('fk_satellite_observations_data_source_id_data_sources'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_satellite_observations')),
    sa.UniqueConstraint('city_id', 'source_dataset', 'scene_id', 'product_type', name=op.f('uq_satellite_observations_city_id_source_dataset_scene_id_product_type'))
    )
    op.create_index('ix_satellite_observations_city_id_acquisition_date', 'satellite_observations', ['city_id', 'acquisition_date'], unique=False)
    op.create_index('ix_satellite_observations_data_source_id', 'satellite_observations', ['data_source_id'], unique=False)
    op.create_index('ix_satellite_observations_footprint', 'satellite_observations', ['footprint'], unique=False, postgresql_using='gist')
    op.create_table('temperature_statistics',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('observation_id', sa.Integer(), nullable=False),
    sa.Column('time_of_day', sa.String(length=10), server_default='day', nullable=False),
    sa.Column('mean_lst', sa.Double(), nullable=True),
    sa.Column('min_lst', sa.Double(), nullable=True),
    sa.Column('max_lst', sa.Double(), nullable=True),
    sa.Column('median_lst', sa.Double(), nullable=True),
    sa.Column('baseline_lst', sa.Double(), nullable=True),
    sa.Column('hotspot_area_km2', sa.Double(), nullable=True),
    sa.Column('valid_pixel_fraction', sa.Double(), nullable=True),
    sa.Column('observation_date', sa.Date(), nullable=False),
    sa.Column('geometry', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('is_sample', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("time_of_day IN ('day','night')", name=op.f('ck_temperature_statistics_time_of_day_valid')),
    sa.CheckConstraint('(mean_lst IS NULL OR mean_lst BETWEEN -90 AND 100) AND (min_lst IS NULL OR min_lst BETWEEN -90 AND 100) AND (max_lst IS NULL OR max_lst BETWEEN -90 AND 100) AND (median_lst IS NULL OR median_lst BETWEEN -90 AND 100)', name=op.f('ck_temperature_statistics_lst_plausible_celsius')),
    sa.CheckConstraint('hotspot_area_km2 IS NULL OR hotspot_area_km2 >= 0', name=op.f('ck_temperature_statistics_hotspot_non_negative')),
    sa.CheckConstraint('min_lst IS NULL OR max_lst IS NULL OR min_lst <= max_lst', name=op.f('ck_temperature_statistics_lst_min_le_max')),
    sa.CheckConstraint('valid_pixel_fraction IS NULL OR valid_pixel_fraction BETWEEN 0 AND 1', name=op.f('ck_temperature_statistics_valid_fraction_range')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_temperature_statistics_city_id_cities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['observation_id'], ['satellite_observations.id'], name=op.f('fk_temperature_statistics_observation_id_satellite_observations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_temperature_statistics'))
    )
    op.create_index('ix_temperature_statistics_city_id_observation_date', 'temperature_statistics', ['city_id', 'observation_date'], unique=False)
    op.create_index('ix_temperature_statistics_geometry', 'temperature_statistics', ['geometry'], unique=False, postgresql_using='gist')
    op.create_index('ix_temperature_statistics_observation_id', 'temperature_statistics', ['observation_id'], unique=False)
    op.create_table('vegetation_statistics',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('observation_id', sa.Integer(), nullable=False),
    sa.Column('observation_date', sa.Date(), nullable=False),
    sa.Column('mean_ndvi', sa.Double(), nullable=True),
    sa.Column('vegetation_percentage', sa.Double(), nullable=True),
    sa.Column('low_vegetation_area_km2', sa.Double(), nullable=True),
    sa.Column('ndvi_vegetation_threshold', sa.Double(), server_default=sa.text('0.3'), nullable=False),
    sa.Column('valid_pixel_fraction', sa.Double(), nullable=True),
    sa.Column('geometry', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('is_sample', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('low_vegetation_area_km2 IS NULL OR low_vegetation_area_km2 >= 0', name=op.f('ck_vegetation_statistics_low_veg_non_negative')),
    sa.CheckConstraint('mean_ndvi IS NULL OR mean_ndvi BETWEEN -1 AND 1', name=op.f('ck_vegetation_statistics_ndvi_range')),
    sa.CheckConstraint('ndvi_vegetation_threshold BETWEEN -1 AND 1', name=op.f('ck_vegetation_statistics_threshold_range')),
    sa.CheckConstraint('valid_pixel_fraction IS NULL OR valid_pixel_fraction BETWEEN 0 AND 1', name=op.f('ck_vegetation_statistics_valid_fraction_range')),
    sa.CheckConstraint('vegetation_percentage IS NULL OR vegetation_percentage BETWEEN 0 AND 100', name=op.f('ck_vegetation_statistics_vegetation_pct_range')),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_vegetation_statistics_city_id_cities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['observation_id'], ['satellite_observations.id'], name=op.f('fk_vegetation_statistics_observation_id_satellite_observations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_vegetation_statistics'))
    )
    op.create_index('ix_vegetation_statistics_city_id_observation_date', 'vegetation_statistics', ['city_id', 'observation_date'], unique=False)
    op.create_index('ix_vegetation_statistics_geometry', 'vegetation_statistics', ['geometry'], unique=False, postgresql_using='gist')
    op.create_index('ix_vegetation_statistics_observation_id', 'vegetation_statistics', ['observation_id'], unique=False)
    op.create_table('vulnerability_results',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('city_id', sa.Integer(), nullable=False),
    sa.Column('analysis_area_id', sa.Integer(), nullable=True),
    sa.Column('analysis_job_id', sa.Integer(), nullable=True),
    sa.Column('heat_score', sa.Double(), nullable=True),
    sa.Column('population_score', sa.Double(), nullable=True),
    sa.Column('vegetation_score', sa.Double(), nullable=True),
    sa.Column('builtup_score', sa.Double(), nullable=True),
    sa.Column('final_uhvi', sa.Double(), nullable=True),
    sa.Column('classification', sa.String(length=20), nullable=True),
    sa.Column('model_version', sa.String(length=40), nullable=False),
    sa.Column('weights', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('analysis_date', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('geometry', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry', nullable=False), nullable=False),
    sa.Column('is_sample', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("classification IS NULL OR classification IN ('Very Low','Low','Moderate','High','Very High')", name=op.f('ck_vulnerability_results_classification_valid')),
    sa.CheckConstraint("jsonb_typeof(weights) = 'object' AND weights ?& array['H','P','G','B']", name=op.f('ck_vulnerability_results_weights_have_components')),
    sa.CheckConstraint('(final_uhvi IS NULL) = (classification IS NULL)', name=op.f('ck_vulnerability_results_class_iff_score')),
    sa.CheckConstraint('builtup_score IS NULL OR builtup_score BETWEEN 0 AND 100', name=op.f('ck_vulnerability_results_builtup_score_range')),
    sa.CheckConstraint('final_uhvi IS NULL OR final_uhvi BETWEEN 0 AND 100', name=op.f('ck_vulnerability_results_final_uhvi_range')),
    sa.CheckConstraint('heat_score IS NULL OR heat_score BETWEEN 0 AND 100', name=op.f('ck_vulnerability_results_heat_score_range')),
    sa.CheckConstraint('population_score IS NULL OR population_score BETWEEN 0 AND 100', name=op.f('ck_vulnerability_results_population_score_range')),
    sa.CheckConstraint('vegetation_score IS NULL OR vegetation_score BETWEEN 0 AND 100', name=op.f('ck_vulnerability_results_vegetation_score_range')),
    sa.ForeignKeyConstraint(['analysis_area_id'], ['analysis_areas.id'], name=op.f('fk_vulnerability_results_analysis_area_id_analysis_areas'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['analysis_job_id'], ['analysis_jobs.id'], name=op.f('fk_vulnerability_results_analysis_job_id_analysis_jobs'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['city_id'], ['cities.id'], name=op.f('fk_vulnerability_results_city_id_cities'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_vulnerability_results'))
    )
    op.create_index('ix_vulnerability_results_analysis_area_id', 'vulnerability_results', ['analysis_area_id'], unique=False)
    op.create_index('ix_vulnerability_results_analysis_job_id', 'vulnerability_results', ['analysis_job_id'], unique=False)
    op.create_index('ix_vulnerability_results_city_id_analysis_date', 'vulnerability_results', ['city_id', 'analysis_date'], unique=False)
    op.create_index('ix_vulnerability_results_geometry', 'vulnerability_results', ['geometry'], unique=False, postgresql_using='gist')


def downgrade() -> None:
    op.drop_index('ix_vulnerability_results_geometry', table_name='vulnerability_results', postgresql_using='gist')
    op.drop_index('ix_vulnerability_results_city_id_analysis_date', table_name='vulnerability_results')
    op.drop_index('ix_vulnerability_results_analysis_job_id', table_name='vulnerability_results')
    op.drop_index('ix_vulnerability_results_analysis_area_id', table_name='vulnerability_results')
    op.drop_table('vulnerability_results')
    op.drop_index('ix_vegetation_statistics_observation_id', table_name='vegetation_statistics')
    op.drop_index('ix_vegetation_statistics_geometry', table_name='vegetation_statistics', postgresql_using='gist')
    op.drop_index('ix_vegetation_statistics_city_id_observation_date', table_name='vegetation_statistics')
    op.drop_table('vegetation_statistics')
    op.drop_index('ix_temperature_statistics_observation_id', table_name='temperature_statistics')
    op.drop_index('ix_temperature_statistics_geometry', table_name='temperature_statistics', postgresql_using='gist')
    op.drop_index('ix_temperature_statistics_city_id_observation_date', table_name='temperature_statistics')
    op.drop_table('temperature_statistics')
    op.drop_index('ix_satellite_observations_footprint', table_name='satellite_observations', postgresql_using='gist')
    op.drop_index('ix_satellite_observations_data_source_id', table_name='satellite_observations')
    op.drop_index('ix_satellite_observations_city_id_acquisition_date', table_name='satellite_observations')
    op.drop_table('satellite_observations')
    op.drop_index('ix_reports_user_id', table_name='reports')
    op.drop_index('ix_reports_city_id', table_name='reports')
    op.drop_table('reports')
    op.drop_index('ix_population_grids_grid_geometry', table_name='population_grids', postgresql_using='gist')
    op.drop_index('ix_population_grids_city_id_source_year', table_name='population_grids')
    op.drop_table('population_grids')
    op.drop_index('ix_green_spaces_geometry', table_name='green_spaces', postgresql_using='gist')
    op.drop_index('ix_green_spaces_city_id', table_name='green_spaces')
    op.drop_table('green_spaces')
    op.drop_index('ix_analysis_jobs_status_active', table_name='analysis_jobs', postgresql_where=sa.text("status IN ('queued','running')"))
    op.drop_index('ix_analysis_jobs_city_id_created_at', table_name='analysis_jobs')
    op.drop_table('analysis_jobs')
    op.drop_index('ix_analysis_areas_city_id', table_name='analysis_areas')
    op.drop_index('ix_analysis_areas_boundary_geometry', table_name='analysis_areas', postgresql_using='gist')
    op.drop_table('analysis_areas')
    op.drop_index('ix_cities_population', table_name='cities')
    op.drop_index('ix_cities_name_ascii_trgm', table_name='cities', postgresql_using='gin')
    op.drop_index('ix_cities_location', table_name='cities', postgresql_using='gist')
    op.drop_index('ix_cities_geometry', table_name='cities', postgresql_using='gist')
    op.drop_index('ix_cities_country_id', table_name='cities')
    op.drop_table('cities')
    op.drop_index('uq_users_email_lower', table_name='users')
    op.drop_table('users')
    op.drop_table('data_sources')
    op.drop_index('ix_countries_geometry', table_name='countries', postgresql_using='gist')
    op.drop_table('countries')
