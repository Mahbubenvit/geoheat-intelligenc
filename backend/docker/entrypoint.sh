#!/bin/sh
# Container entrypoint: optionally apply database migrations, then run the command.
set -e
if [ "${MIGRATE_ON_START:-0}" = "1" ]; then
    echo "entrypoint: alembic upgrade head"
    alembic upgrade head
fi
exec "$@"
