#!/usr/bin/env bash
# Back up the database and the data volume (rasters, reports) of the production stack.
#   deploy/backup.sh [backup-dir]          (default ./backups; keeps the last 14 of each)
# Schedule daily, e.g. `crontab -e`:  15 3 * * * cd /opt/geoheat && deploy/backup.sh >> backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=${1:-backups}
STAMP=$(date +%Y%m%d-%H%M%S)
COMPOSE="docker compose -f docker-compose.prod.yml"
mkdir -p "$DIR"

echo "$(date -Is) database → $DIR/geoheat-db-$STAMP.dump"
$COMPOSE exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$DIR/geoheat-db-$STAMP.dump"

echo "$(date -Is) data volume → $DIR/geoheat-data-$STAMP.tar.gz"
$COMPOSE exec -T api tar -C /app/data -czf - rasters reports > "$DIR/geoheat-data-$STAMP.tar.gz"

for pattern in 'geoheat-db-*.dump' 'geoheat-data-*.tar.gz'; do
    ls -1t "$DIR"/$pattern 2>/dev/null | tail -n +15 | xargs -r rm --
done
echo "$(date -Is) done: $(du -sh "$DIR" | cut -f1) in $DIR"
