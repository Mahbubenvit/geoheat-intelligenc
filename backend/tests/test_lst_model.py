"""Surface-temperature model: training report and the endpoint that serves it."""

from __future__ import annotations

import pytest

pytest.importorskip("sklearn")


def test_report_is_null_before_training(client, dresden_id):
    r = client.get(f"/api/cities/{dresden_id}/ai-model")
    assert r.status_code == 200 and r.json() is None


def test_train_and_serve_report(client, stored_city):
    from app.services import analysis, lst_model

    db, cid = stored_city
    with pytest.raises(lst_model.ModelError, match="No real analysis"):
        lst_model.train(db, cid)
    analysis.run_analysis(db, cid, resolution_m=100)
    with pytest.raises(lst_model.ModelError, match="Too little data"):
        lst_model.train(db, cid, block_km=100, cell_m=100)

    report = lst_model.train(db, cid, block_km=0.5, cell_m=100, trees=20)
    by_name = {m["name"]: m for m in report["models"]}
    assert by_name[lst_model.CHOSEN]["rmse_c"] <= by_name["Guess the average (baseline)"]["rmse_c"]
    assert len(report["cells"]) == report["cells_used"] <= report["cells_total"]

    served = client.get(f"/api/cities/{cid}/ai-model").json()
    assert served["outdated"] is False and served["cells_used"] == report["cells_used"]
    analysis.run_analysis(db, cid, resolution_m=100)
    assert client.get(f"/api/cities/{cid}/ai-model").json()["outdated"] is True
