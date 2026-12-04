"""Background analysis jobs: submit, process, results, failures, cancellation, concurrency."""

import threading

import pytest
from sqlalchemy import text

from app.worker.runner import drain, fail_stale_jobs, process_one

EQUAL = {"H": 0.25, "P": 0.25, "G": 0.25, "B": 0.25}


def submit(client, headers, city_id, weights=None, **extra):
    body = {"city_id": city_id, **extra}
    if weights:
        body["parameters"] = {"weights": weights, "model_version": "test-equal"}
    return client.post("/api/analysis/run", json=body, headers=headers)


def test_job_lifecycle(client, make_user, dresden_id):
    _, h = make_user("analyst")
    r = submit(client, h, dresden_id, EQUAL)
    assert r.status_code == 202 and r.json()["status"] == "queued"
    job_id = r.json()["id"]
    assert r.headers["Location"] == f"/api/analysis/jobs/{job_id}"

    assert drain() == 1
    job = client.get(f"/api/analysis/jobs/{job_id}", headers=h).json()
    assert job["status"] == "succeeded" and job["started_at"] and job["completed_at"]
    summary = job["result_summary"]
    assert summary["units"] == 25 and summary["weights"] == {**EQUAL, "S": 0.0} and summary["is_sample"] is True
    assert sum(summary["class_counts"].values()) == 25

    fc = client.get(f"/api/analysis/jobs/{job_id}/results", headers=h).json()
    assert fc["metadata"]["total"] == 25 and fc["metadata"]["model_version"] == "test-equal"
    for f in fc["features"]:
        p = f["properties"]
        expected = 0.25 * (p["heat_score"] + p["population_score"] + p["vegetation_score"] + p["builtup_score"])
        assert p["final_uhvi"] == pytest.approx(expected, abs=1e-3)
        assert p["is_sample"] is True  # sample inputs → sample outputs

    # The new run becomes the city's "latest" UHVI.
    latest = client.get(f"/api/cities/{dresden_id}/vulnerability").json()["metadata"]
    assert latest["analysis_job_id"] == job_id


@pytest.mark.parametrize("weights", [
    {"H": 0.9, "P": 0.3, "G": 0.2, "B": 0.1},   # sums to 1.5
    {"H": 1.2, "P": -0.2, "G": 0, "B": 0},      # negative
    {"H": 1.0},                                  # others default → sum 1.6
])
def test_invalid_weights_rejected(client, make_user, dresden_id, weights):
    _, h = make_user("analyst")
    r = submit(client, h, dresden_id, weights)
    assert r.status_code == 422


def test_unimplemented_job_type_rejected(client, make_user, dresden_id):
    _, h = make_user("analyst")
    r = client.post("/api/analysis/run", json={"city_id": dresden_id, "job_type": "heat"}, headers=h)
    assert r.status_code == 422


def test_job_without_inputs_fails_with_explanation(client, make_user, berlin_id):
    _, h = make_user("analyst")
    job_id = submit(client, h, berlin_id).json()["id"]
    drain()
    job = client.get(f"/api/analysis/jobs/{job_id}", headers=h).json()
    assert job["status"] == "failed" and "No UHVI component scores" in job["error_message"]
    r = client.get(f"/api/analysis/jobs/{job_id}/results", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "job_not_finished"


def test_jobs_are_private(client, make_user, dresden_id):
    _, a = make_user("analyst")
    _, b = make_user("analyst")
    _, admin = make_user("admin")
    job_id = submit(client, a, dresden_id).json()["id"]
    assert client.get(f"/api/analysis/jobs/{job_id}", headers=b).status_code == 404
    assert client.get(f"/api/analysis/jobs/{job_id}", headers=admin).status_code == 200
    assert client.get("/api/analysis/jobs", headers=b).json()["total"] == 0
    assert client.get("/api/analysis/jobs", headers=admin).json()["total"] == 1


def test_list_jobs_filters(client, make_user, dresden_id, berlin_id):
    _, h = make_user("analyst")
    submit(client, h, dresden_id)
    submit(client, h, berlin_id)
    drain()
    assert client.get("/api/analysis/jobs", params={"status": "failed"}, headers=h).json()["total"] == 1
    assert client.get("/api/analysis/jobs", params={"city_id": dresden_id}, headers=h).json()["total"] == 1


def test_cancel(client, make_user, dresden_id):
    _, h = make_user("analyst")
    job_id = submit(client, h, dresden_id).json()["id"]
    r = client.post(f"/api/analysis/jobs/{job_id}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert drain() == 0  # cancelled jobs are never picked up
    again = client.post(f"/api/analysis/jobs/{job_id}/cancel", headers=h)
    assert again.status_code == 409


def test_active_job_quota(client, make_user, dresden_id):
    _, h = make_user("analyst")
    for _ in range(5):
        assert submit(client, h, dresden_id).status_code == 202
    r = submit(client, h, dresden_id)
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_active_jobs"


def test_project_job_must_match_city(client, make_user, dresden_id, berlin_id):
    _, h = make_user("analyst")
    pid = client.post("/api/projects", json={"name": "p", "city_id": dresden_id}, headers=h).json()["id"]
    assert submit(client, h, berlin_id, project_id=pid).status_code == 422
    assert submit(client, h, dresden_id, project_id=pid).status_code == 202
    assert client.get("/api/analysis/jobs", params={"project_id": pid}, headers=h).json()["total"] == 1


def test_concurrent_workers_never_run_a_job_twice(client, make_user, dresden_id, seeded_engine):
    _, h = make_user("analyst")
    ids = [submit(client, h, dresden_id).json()["id"] for _ in range(4)]
    claimed: list[int] = []
    lock = threading.Lock()

    def work():
        while (jid := process_one()) is not None:
            with lock:
                claimed.append(jid)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == sorted(ids)
    with seeded_engine.connect() as c:
        per_job = c.execute(text("SELECT analysis_job_id, count(*) FROM vulnerability_results "
                                 "WHERE analysis_job_id = ANY(:i) GROUP BY 1"), {"i": ids}).all()
    assert len(per_job) == 4 and all(n == 25 for _, n in per_job)


def test_stale_running_jobs_are_failed(client, make_user, dresden_id, seeded_engine):
    _, h = make_user("analyst")
    job_id = submit(client, h, dresden_id).json()["id"]
    with seeded_engine.begin() as c:
        c.execute(text("UPDATE analysis_jobs SET status='running', started_at = now() - interval '3 hours' "
                       "WHERE id = :j"), {"j": job_id})
    assert fail_stale_jobs() == 1
    job = client.get(f"/api/analysis/jobs/{job_id}", headers=h).json()
    assert job["status"] == "failed" and "resubmit" in job["error_message"]
