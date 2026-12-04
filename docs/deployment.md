# Deploying GeoHeat Intelligence

This guide puts the whole platform on one Linux server: PostGIS, the API, a background worker, and Caddy
serving the web app with automatic HTTPS. Everything is free and open source. A small VPS is enough to start
(2 vCPU, 4 GB RAM, 40 GB disk); satellite rasters for each city take roughly 50–300 MB.

```
            Internet ──► Caddy (web)  :80/:443   static app + security headers + TLS (Let's Encrypt)
                              │ /api/*, /docs
                              ▼
                         api (uvicorn, N processes) ──► db (PostGIS 16)
                         worker (python -m app.worker) ─┘
                         appdata volume: rasters, reports, cache
```

| File | Purpose |
|---|---|
| `docker-compose.prod.yml` | the four services, volumes and health checks |
| `.env.production.example` | every setting; copy to `.env` |
| `backend/Dockerfile` (target `prod`) | API/worker image: non-root user, only `app/`, `alembic/`, `scripts/` |
| `frontend/Dockerfile` | builds the React app, serves it from Caddy |
| `deploy/Caddyfile` | routing, HTTPS, CSP and other security headers |
| `deploy/backup.sh`, `deploy/restore.sh` | database + data-volume backups |

## 1. Server and DNS

1. Create a server with Ubuntu 24.04 (or any Linux with Docker). Open ports **22, 80 and 443** only.
2. Install Docker Engine with the Compose plugin: <https://docs.docker.com/engine/install/ubuntu/>.
3. Point your domain's **A** record (and **AAAA** if you have IPv6) at the server's IP. Caddy can only get a
   certificate once the name resolves to the server.

## 2. Configure

```bash
sudo mkdir -p /opt/geoheat && sudo chown $USER /opt/geoheat
git clone <your repository> /opt/geoheat
cd /opt/geoheat
cp .env.production.example .env
chmod 600 .env
```

Edit `.env`:

* `SITE_ADDRESS` – your domain, e.g. `heat.example.org`. Use `:80` only for a local test or when another
  proxy terminates TLS.
* `POSTGRES_PASSWORD` and `GEOHEAT_SECRET_KEY` – generate them; the API refuses to start in production with a
  secret shorter than 32 characters:
  `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`
* `GEOHEAT_CORS_ORIGINS` – `https://` plus your domain.
* `GEOHEAT_CONTACT_EMAIL` – a real address. OpenStreetMap's Nominatim and Overpass require one.

## 3. Start

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
curl -s https://heat.example.org/api/health
```

The API container runs `alembic upgrade head` on start (`MIGRATE_ON_START=1`), so the schema is always
current. The worker waits until the API is healthy.

## 4. First admin and data

```bash
C="docker compose -f docker-compose.prod.yml exec"
$C api python -m scripts.fetch_reference
$C api python -m scripts.seed
$C -e GEOHEAT_NEW_USER_PASSWORD='choose-a-strong-password' api python -m scripts.create_user --email you@example.org --name "Your Name" --role admin
```

* `fetch_reference` downloads the two Natural Earth files (countries, populated places) and checks their
  SHA-256. `seed` loads countries and cities from them.
* Leave out `--with-sample-analysis` in production: that flag adds a synthetic demo city.
* Real data for a city, then its analysis (each can also be started from the web app by an analyst):

```bash
$C api python -m scripts.ingest --search Dresden
$C api python -m scripts.ingest --city DEU-DRESDEN --start 2025-06-01 --end 2025-08-31
$C api python -m scripts.analyze --city DEU-DRESDEN --method jenks --sensitivity
```

## 5. Backups

```bash
deploy/backup.sh
deploy/restore.sh backups/geoheat-db-YYYYmmdd-HHMMSS.dump backups/geoheat-data-YYYYmmdd-HHMMSS.tar.gz
```

`backup.sh` writes a `pg_dump` (custom format) and a tarball of the rasters and reports, and keeps the last 14
of each. Schedule it daily with `crontab -e`:

```
15 3 * * * cd /opt/geoheat && deploy/backup.sh >> backups/backup.log 2>&1
```

Copy `backups/` off the server too (for example with `rclone` to another machine). A backup that exists only on
the same disk does not protect against losing the server. Test a restore now and then on a spare machine.

## 6. Updating

```bash
cd /opt/geoheat
deploy/backup.sh
git pull
docker compose -f docker-compose.prod.yml up -d --build
docker image prune -f
```

Migrations run automatically. To roll back code, check out the previous commit and run the same `up`. If the
new release changed the schema, restore the backup you just took.

## 7. Logs and monitoring

```bash
docker compose -f docker-compose.prod.yml logs -f api worker
docker compose -f docker-compose.prod.yml logs --tail 100 web
```

* The API writes one log line per request with its `X-Request-ID`. The same ID is returned to the browser, so
  an error a user reports can be found in the logs.
* `GET /api/health` reports the database status, schema revision and queued jobs. Point a free uptime monitor
  (e.g. Uptime Kuma, self-hosted) at it.
* Docker restarts a container that exits (`restart: unless-stopped`). A failing health check only marks the
  container `unhealthy` in `docker compose ps`; your uptime monitor should alert on that.

## 8. Security checklist

- [ ] `.env` is `chmod 600` and not in git; secrets were generated, not typed.
- [ ] `GEOHEAT_ALLOW_REGISTRATION=false` unless you want open sign-up (new accounts are `viewer` only).
- [ ] Only ports 22, 80 and 443 are open (`ufw allow OpenSSH 80,443/tcp`). The database has no published port.
- [ ] SSH login uses keys only; automatic security updates are on (`unattended-upgrades`).
- [ ] <https://securityheaders.com> rates the site A or better (HSTS, CSP, nosniff, frame-deny, referrer policy).
- [ ] Backups run daily and a copy leaves the server.
- [ ] The admin password is unique; analysts and viewers get their own accounts.

Containers run as a non-root user (uid 10001). The production image has no tests, dev tools or compilers.

## Notes

* **Content-Security-Policy.** The CSP in `deploy/Caddyfile` allows only the app's own origin plus
  `https://tiles.openfreemap.org` for the base map. If you build the frontend with a different
  `VITE_BASEMAP_STYLE`, add that style's tile, glyph and sprite hosts to `connect-src` and `img-src`.
  Otherwise the browser blocks them and the app falls back to its offline background.
* **Upload size.** Caddy accepts request bodies up to 110 MB, enough for the API's 100 MB upload limit.
  Long requests (report generation) may take up to 120 s.
* **Scaling.** Raise `WEB_CONCURRENCY` (about one per CPU core, ~300 MB RAM each). For more analysis
  throughput, run more workers: `docker compose -f docker-compose.prod.yml up -d --scale worker=3`. Jobs are
  claimed with `FOR UPDATE SKIP LOCKED`, so a job never runs twice.
* **Rate limits** are counted per client IP *and per API process*. With `WEB_CONCURRENCY=2` a client can make up
  to about twice `GEOHEAT_RATE_LIMIT_PER_MINUTE`. Caddy forwards the real client IP (`--proxy-headers`).
* **Behind another proxy or a load balancer.** Set `SITE_ADDRESS=:80` and terminate TLS there. Keep the
  forwarded headers.
* **Local rehearsal.** With `SITE_ADDRESS=:80` and `GEOHEAT_CORS_ORIGINS=http://localhost` the same stack runs
  on a laptop at <http://localhost>. The CI workflow does exactly this and runs the smoke test against it.
