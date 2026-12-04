"""Stage 8 dashboard data: helpers, sample city, real (synthetic-raster) run, empty city."""

from __future__ import annotations

import numpy as np
import pytest
from sqlalchemy import text

from app.services.dashboard import histogram, regression


def test_histogram_bins_are_aligned_and_count_nodata():
    h = histogram(np.array([0.2, 1.4, 1.6, 2.9, np.nan]), 1.0)
    assert [(b["x0"], b["x1"], b["count"]) for b in h["bins"]] == [(0, 1, 1), (1, 2, 2), (2, 3, 1)]
    assert h["n"] == 4 and h["nodata"] == 1
    wide = histogram(np.linspace(0, 1000, 50), 1.0, max_bins=60)
    assert len(wide["bins"]) <= 60 and wide["step"] > 1
    assert histogram(np.array([np.nan]), 1.0) is None


def test_platform_label():
    from app.services.dashboard import platform_label

    assert platform_label("landsat-9") == "Landsat 9" and platform_label("sentinel-2c") == "Sentinel-2C"
    assert platform_label("SAMPLE") == "SAMPLE" and platform_label(None) is None


def test_regression():
    x = np.linspace(0, 1, 50)
    r = regression(x, 50 - 17 * x)
    assert r["slope"] == pytest.approx(-17) and r["r"] == pytest.approx(-1)
    assert regression(np.ones(50), x) is None


def test_dashboard_for_a_city_without_results(client):
    cid = client.get("/api/cities/search", params={"q": "tokyo"}).json()[0]["id"]
    d = client.get(f"/api/cities/{cid}/dashboard").json()
    assert d["run"] is None and d["histograms"] is None and "No vulnerability index" in d["notes"][0]


def test_dashboard_for_sample_data_is_labelled(client, dresden_id):
    d = client.get(f"/api/cities/{dresden_id}/dashboard").json()
    assert d["run"]["is_sample"] is True and d["notes"][0].startswith("SAMPLE")
    assert d["timeseries"]["temperature"][0]["is_sample"] is True


def test_dashboard_after_real_analysis(client, stored_city):
    from app.services import analysis

    db, cid = stored_city
    out = analysis.run_analysis(db, cid)
    d = client.get(f"/api/cities/{cid}/dashboard").json()
    run = d["run"]
    assert run["is_sample"] is False and run["has_inputs"] is True and run["units"] == out["uhvi"]["units"]
    assert not any(n.startswith("SAMPLE") for n in d["notes"])

    # time series: real rows only (the sample LST row for Dresden is hidden once real data exists)
    ts = d["timeseries"]["temperature"]
    assert {t["sensor"].lower() for t in ts} >= {"landsat", "modis"} and not any(t["is_sample"] for t in ts)
    assert {t["time_of_day"] for t in ts} == {"day", "night"}
    assert len(d["timeseries"]["vegetation"]) == 1

    # distributions: synthetic city is 25 °C (west) / 40 °C (east) / 50 °C core
    lst = d["histograms"]["lst_day_c"]
    assert lst["step"] == 1.0 and lst["n"] + lst["nodata"] == run["units"]
    assert lst["bins"][0]["x0"] <= 25 and lst["bins"][-1]["x1"] >= 40
    assert all(b["class"] for b in d["histograms"]["uhvi"]["bins"])

    # greener cells are cooler; more built-up cells are hotter
    rel = d["lst_vs_ndvi"]
    assert rel["regression"]["slope"] < 0 and rel["lst_change_per_0_1_ndvi"] < 0
    assert len(rel["points"]) == rel["total_points"] <= 1500
    built = [b for b in d["lst_by_builtup"] if b["n"]]
    assert built[0]["mean_lst_c"] < built[-1]["mean_lst_c"]

    # exposure adds up; contributions sum to the class's mean UHVI scale
    pop = sum(c["population"] or 0 for c in d["by_class"])
    assert pop == pytest.approx(d["population_total"], abs=2)
    shares = sum(c["population_share"] or 0 for c in d["by_class"])
    assert shares == pytest.approx(1.0, abs=0.01)
    vh = next(c for c in d["by_class"] if c["class"] == "Very High")
    assert vh["cells"] > 0 and set(vh["contribution"]) == {"H", "P", "G", "B"}

    assert {x["component"] for x in d["drivers"]} == {"H", "P", "G", "B"}
    assert sum(x["cells"] for x in d["drivers"]) == run["scored_units"]
    hs = d["hotspots"]
    assert 0 < len(hs) <= 10 and [h["uhvi"] for h in hs] == sorted((h["uhvi"] for h in hs), reverse=True)
    assert hs[0]["lst_day_c"] >= 40 and -180 <= hs[0]["lon"] <= 180

    # the recompute job carries the inputs over to its new run
    row = db.execute(text("""SELECT count(lst_day_c), count(population_count) FROM vulnerability_results
                             WHERE city_id = :c AND NOT is_sample"""), {"c": cid}).one()
    assert row[0] > 0 and row[1] > 0
