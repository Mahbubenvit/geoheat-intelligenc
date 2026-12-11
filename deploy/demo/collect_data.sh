#!/usr/bin/env bash
# Copy the small files the API needs at run time into deploy/demo/data/rasters, so they can be
# committed and baked into the Render image: AI model reports, satellite history, and the
# analysis runs (GeoTIFFs + cells.geojson, used by the data downloads). Raw satellite scenes stay out.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$ROOT/backend/data/rasters"; DST="$ROOT/deploy/demo/data/rasters"
rm -rf "$DST"; mkdir -p "$DST"
for city in "$SRC"/*/; do
  c="$(basename "$city")"
  for d in ai history analysis; do
    [ -d "$city/$d" ] && mkdir -p "$DST/$c" && rsync -a --exclude lock "$city/$d" "$DST/$c/"
  done
done
echo "Demo data ready: $DST ($(du -sh "$DST" | cut -f1))"
