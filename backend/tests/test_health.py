from tests.conftest import head_revision


def test_health_reports_postgis_revision_and_queue(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["postgis_version"].startswith("3.")
    assert body["schema_revision"] == head_revision()
    assert body["jobs_queued"] == 0
