#!/usr/bin/env bash
# Copy the local GeoHeat database into a hosted PostGIS database (e.g. Neon).
#   deploy/demo/load_db.sh "postgresql://USER:PASS@HOST/DB?sslmode=require"
# Reads the local database from GEOHEAT_DATABASE_URL in .env. File paths stored in the
# database are rewritten to the location used inside the Space image (/app/data/rasters).
set -euo pipefail
TARGET="$(echo "${1:?usage: load_db.sh <target postgres url>}" | tr -d "[:space:]")"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PGBIN="${PGBIN:-/Library/PostgreSQL/18/bin}"; [ -x "$PGBIN/pg_dump" ] || PGBIN="$(dirname "$(command -v pg_dump)")"
SRC="$(grep -E '^GEOHEAT_DATABASE_URL=' "$ROOT/.env" | cut -d= -f2- | sed 's#postgresql+psycopg#postgresql#')"
LOCAL_ROOT="$ROOT/backend/data/rasters"
echo "Enabling PostGIS on the target ..."
"$PGBIN/psql" "$TARGET" -v ON_ERROR_STOP=1 -c "CREATE EXTENSION IF NOT EXISTS postgis;" -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;" || true
echo "Copying data (takes a few minutes) ..."
"$PGBIN/pg_dump" "$SRC" --no-owner --no-acl --exclude-table=spatial_ref_sys --exclude-extension=postgis \
  | sed -E -e "/^\\\\(un)?restrict /d" -e "s#file://$LOCAL_ROOT#file:///app/data/rasters#g" \
  | "$PGBIN/psql" "$TARGET" -q
echo "Done."
