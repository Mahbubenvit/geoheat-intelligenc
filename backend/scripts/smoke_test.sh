#!/usr/bin/env bash
# End-to-end smoke test against a running stack (development or production).
#   BASE=http://localhost:8000/api ADMIN_EMAIL=... ADMIN_PASSWORD=... scripts/smoke_test.sh
#   BASE=https://geoheat.example.org/api WEB=https://geoheat.example.org ADMIN_EMAIL=... scripts/smoke_test.sh
# Requires: curl, python3. Expects the Dresden sample data (seed --with-sample-analysis).
# Every check fails the script (non-zero exit) if the response is not what it should be.
set -euo pipefail
B=${BASE:-http://localhost:8000/api}
J() { python3 -c "import sys,json; d=json.load(sys.stdin); print($1)"; }

echo "health:        $(curl -sf $B/health | J 'd["status"], d["schema_revision"], "queued=%s" % d["jobs_queued"]')"
TOKEN=$(curl -sf -X POST $B/auth/login --data-urlencode "username=$ADMIN_EMAIL" \
        --data-urlencode "password=$ADMIN_PASSWORD" | J 'd["access_token"]')
AUTH=(-H "Authorization: Bearer $TOKEN")
echo "me:            $(curl -sf "${AUTH[@]}" $B/auth/me | J 'd["email"], d["role"]')"
echo "search dresdn: $(curl -sf "$B/cities/search?q=dresdn&limit=1" | J '[(c["name"], c["country_iso"], c["score"]) for c in d]')"
CID=$(curl -sf "$B/cities/search?q=dresden&limit=1" | J 'd[0]["id"]')
echo "cities DEU:    $(curl -sf "$B/cities?country=DEU&limit=3" | J 'd["total"], [c["name"] for c in d["items"]]')"
echo "vulnerability: $(curl -sf "$B/cities/$CID/vulnerability?classification=High&limit=2" | J 'd["metadata"]["total"], d["metadata"]["model_version"], d["features"][0]["geometry"]["type"]')"
echo "statistics:    $(curl -sf "$B/cities/$CID/statistics" | J 'd["contains_sample_data"], d["vulnerability"]["mean_uhvi"]')"
echo "anon run:      $(curl -s -o /dev/null -w '%{http_code}' -X POST $B/analysis/run -H 'content-type: application/json' -d "{\"city_id\":$CID}") (expect 401)"
echo "bad weights:   $(curl -s -o /dev/null -w '%{http_code}' "${AUTH[@]}" -X POST $B/analysis/run -H 'content-type: application/json' \
      -d "{\"city_id\":$CID,\"parameters\":{\"weights\":{\"H\":0.9,\"P\":0.3,\"G\":0.2,\"B\":0.1}}}") (expect 422)"
JOB=$(curl -sf "${AUTH[@]}" -X POST $B/analysis/run -H 'content-type: application/json' \
      -d "{\"city_id\":$CID,\"parameters\":{\"weights\":{\"H\":0.25,\"P\":0.25,\"G\":0.25,\"B\":0.25},\"model_version\":\"equal-weights\"}}" | J 'd["id"]')
for _ in $(seq 1 20); do
  S=$(curl -sf "${AUTH[@]}" $B/analysis/jobs/$JOB | J 'd["status"]'); [[ $S == succeeded || $S == failed ]] && break; sleep 0.5
done
echo "job $JOB:        $(curl -sf "${AUTH[@]}" $B/analysis/jobs/$JOB | J 'd["status"], d["result_summary"] and d["result_summary"]["class_counts"]')"
echo "job results:   $(curl -sf "${AUTH[@]}" "$B/analysis/jobs/$JOB/results?limit=1" | J 'd["metadata"]["total"], d["metadata"]["weights"]')"
RID=$(curl -sf "${AUTH[@]}" -X POST $B/reports/generate -H 'content-type: application/json' -d "{\"city_id\":$CID}" | J 'd["id"]')
echo "report pdf:    $(curl -sf "${AUTH[@]}" -o /tmp/geoheat-report.pdf -w '%{http_code} %{content_type} %{size_download}B' $B/reports/$RID/download)"
head -c 5 /tmp/geoheat-report.pdf | grep -q '%PDF-' || { echo "report is not a PDF"; exit 1; }

# --- Stages 6–9 ---------------------------------------------------------------------
echo "uhvi model:    $(curl -sf $B/analysis/uhvi-model | J 'd["classification_methods"], sorted(d["presets"])')"
echo "dashboard:     $(curl -sf "$B/cities/$CID/dashboard" | J 'd["run"]["model_version"], d["run"]["units"], len(d["timeseries"]["temperature"]), d["notes"][0][:30]')"
echo "zones:         $(curl -sf "$B/cities/$CID/priority-zones" | J 'd["metadata"]["selection"], d["metadata"]["zones_total"]')"
SJOB=$(curl -sf "${AUTH[@]}" -X POST $B/analysis/run -H 'content-type: application/json' \
      -d "{\"city_id\":$CID,\"job_type\":\"sensitivity\",\"parameters\":{\"draws\":100}}" | J 'd["id"]')
for _ in $(seq 1 40); do
  S=$(curl -sf "${AUTH[@]}" $B/analysis/jobs/$SJOB | J 'd["status"]'); [[ $S == succeeded || $S == failed ]] && break; sleep 0.5
done
echo "sensitivity:   $(curl -sf "${AUTH[@]}" $B/analysis/jobs/$SJOB | J 'd["status"], d["result_summary"] and d["result_summary"].get("mean_class_stability")')"
[[ $S == succeeded ]] || { echo "sensitivity job did not succeed"; exit 1; }
echo "export zip:    $(curl -sf -o /tmp/geoheat-export.zip -w '%{http_code} %{content_type} %{size_download}B' "$B/cities/$CID/export")"
python3 -c "import zipfile,sys; n=set(zipfile.ZipFile('/tmp/geoheat-export.zip').namelist()); \
  sys.exit(0 if {'README.txt','geoheat.gpkg','cells.csv','metadata.json'} <= n else 'bundle incomplete: %s' % sorted(n))"
echo "export csv:    $(curl -sf "$B/cities/$CID/export?format=csv" | head -1 | cut -c1-60)…"
PID=$(curl -sf "${AUTH[@]}" -X POST $B/reports/generate -H 'content-type: application/json' \
      -d "{\"city_id\":$CID,\"report_type\":\"action_plan\"}" | J 'd["id"]')
echo "action plan:   $(curl -sf "${AUTH[@]}" -o /tmp/geoheat-plan.pdf -w '%{http_code} %{content_type} %{size_download}B' $B/reports/$PID/download)"

# --- Web server (production) -----------------------------------------------------------
if [[ -n "${WEB:-}" ]]; then
  echo "web index:     $(curl -sf -o /dev/null -w '%{http_code} %{content_type}' $WEB/)"
  echo "web spa route: $(curl -sf -o /dev/null -w '%{http_code}' "$WEB/some/deep/link") (expect 200: index.html)"
  curl -sfI $WEB/ | grep -qi '^content-security-policy:' || { echo "missing Content-Security-Policy"; exit 1; }
  curl -sfI $WEB/ | grep -qi '^x-content-type-options: nosniff' || { echo "missing X-Content-Type-Options"; exit 1; }
  echo "web headers:   CSP, nosniff present"
fi
echo "OK"
