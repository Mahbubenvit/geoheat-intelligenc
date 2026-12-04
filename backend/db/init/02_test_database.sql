-- Creates the test database used by `pytest` inside Docker (runs once, on first
-- container start). PostGIS is enabled there by migration 0001 / the fixtures.
SELECT 'CREATE DATABASE geoheat_test OWNER ' || current_user
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'geoheat_test')\gexec
\connect geoheat_test
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
