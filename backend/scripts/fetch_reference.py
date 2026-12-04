"""Download the Natural Earth reference files that `scripts.seed` loads.

    python -m scripts.fetch_reference            # into GEOHEAT_DATA_CACHE_DIR (default ./data/cache)

Files are pinned to Natural Earth vector release v5.1.2 (public domain) and checked
against SHA-256 checksums, so every installation seeds exactly the same cities.
Existing files with the right checksum are kept.
"""

from __future__ import annotations

import hashlib
import sys

import httpx

from app.core.config import get_settings

BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"
FILES = {
    "ne_50m_admin_0_countries.geojson": "3e458fc036ad0a66411f2c1e6cac49c5d7bfb81cb1123bc513b22511a2b7fdeb",
    "ne_10m_populated_places_simple.geojson": "fd3fa867a320cbd5c5b6bb5bc550afeec2939fb2cef688e508007282a55ac42f",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    target = get_settings().data_cache_dir
    target.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for name, digest in FILES.items():
            path = target / name
            if path.exists() and sha256(path.read_bytes()) == digest:
                print(f"{name}: present")
                continue
            print(f"{name}: downloading …", flush=True)
            r = client.get(BASE + name)
            r.raise_for_status()
            if sha256(r.content) != digest:
                sys.exit(f"{name}: checksum mismatch – refusing to use it")
            tmp = path.with_suffix(".part")
            tmp.write_bytes(r.content)
            tmp.replace(path)
            print(f"{name}: {len(r.content) / 1e6:.1f} MB, checksum OK")
    print(f"Reference data ready in {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
