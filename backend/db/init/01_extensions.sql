-- PostGIS initialisation script.
-- Runs once when the Docker PostGIS container creates its data directory
-- (mounted at /docker-entrypoint-initdb.d). On managed databases
-- (Supabase, RDS, Cloud SQL) run it manually, or rely on the first Alembic
-- migration, which issues the same CREATE EXTENSION IF NOT EXISTS calls.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- fuzzy city-name search

-- Optional, for future AI/semantic search. Only available if the server has
-- pgvector installed (Supabase does; the postgis/postgis image does not).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'vector') THEN
        CREATE EXTENSION IF NOT EXISTS vector;
    END IF;
END
$$;

-- Sanity output in the container log
SELECT postgis_full_version();
