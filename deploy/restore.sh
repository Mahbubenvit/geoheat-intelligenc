#!/usr/bin/env bash
# Restore a backup made by deploy/backup.sh into the running production stack.
#   deploy/restore.sh backups/geoheat-db-YYYYmmdd-HHMMSS.dump [backups/geoheat-data-YYYYmmdd-HHMMSS.tar.gz]
# The database is replaced: everything written since the backup is lost.
set -euo pipefail
cd "$(dirname "$0")/.."
DB_DUMP=${1:?usage: deploy/restore.sh <db.dump> [data.tar.gz]}
DATA=${2:-}
COMPOSE="docker compose -f docker-compose.prod.yml"
read -r -p "Replace the current database with $DB_DUMP? Type 'yes': " ok
[ "$ok" = "yes" ] || { echo "aborted"; exit 1; }

$COMPOSE stop api worker web
$COMPOSE exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < "$DB_DUMP"
if [ -n "$DATA" ]; then
    $COMPOSE run --rm --no-deps -T --entrypoint sh api -c 'tar -C /app/data -xzf -' < "$DATA"
fi
$COMPOSE up -d
echo "restored – check: curl -s http://localhost/api/health"
