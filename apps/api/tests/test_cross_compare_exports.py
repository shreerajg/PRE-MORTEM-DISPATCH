"""Cross-scenario comparison, all-scenarios CSV export, and analytics CSV export."""

from __future__ import annotations

import csv
import io

CLOSURE = {"type": "route_closure", "params": {"route_id": "RT-03"}}
SHORTAGE = {"type": "inventory_shortage", "params": {"warehouse_id": "WH-01", "product_id": "PRD-A", "reduction_pct": 30}}


def _create(client, baseline, disruption=CLOSURE, name=None):
    payload = {"baseline_plan_id": baseline["id"], "disruption": disruption}
    if name is not None:
        payload["name"] = name
    res = client.post("/api/v1/scenarios", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def test_cross_scenario_compare(client, baseline):
    a = _create(client, baseline, name="Scenario A")["scenario"]["id"]
    b = _create(client, baseline, disruption=SHORTAGE, name="Scenario B")["scenario"]["id"]

    res = client.get("/api/v1/scenarios/compare", params={"a": a, "b": b})
    assert res.status_code == 200, res.text
    body = res.json()

    assert set(body["a"]["kpis"]) == {"baseline", "disrupted", "recovered"}
    assert body["a"]["scenario"]["id"] == a
    assert body["b"]["scenario"]["id"] == b
    assert "disrupted" in body["deltas"]
    assert isinstance(body["narrative"], str) and body["narrative"]


def test_cross_scenario_compare_missing_404(client, baseline):
    a = _create(client, baseline)["scenario"]["id"]
    assert client.get("/api/v1/scenarios/compare", params={"a": a, "b": "nope"}).status_code == 404


def test_export_all_scenarios_csv_endpoint(client, baseline):
    _create(client, baseline, name="Scenario A")
    _create(client, baseline, name="Scenario B")

    res = client.get("/api/v1/scenarios/export-all.csv")
    assert res.status_code == 200, res.text
    assert "text/csv" in res.headers["content-type"]
    assert "attachment" in res.headers["content-disposition"]

    rows = list(csv.reader(io.StringIO(res.text)))
    flat = [c for row in rows for c in row]
    assert any("Scenario A" in c for c in flat)
    assert any("Scenario B" in c for c in flat)
    assert "Allocations" in flat
    assert "KPIs" in flat


def test_analytics_overview_csv_endpoint(client, baseline):
    _create(client, baseline)
    sid = _create(client, baseline)["scenario"]["id"]
    client.post(f"/api/v1/scenarios/{sid}/recover")

    res = client.get("/api/v1/analytics/overview/export.csv")
    assert res.status_code == 200, res.text
    assert "text/csv" in res.headers["content-type"]
    assert "attachment" in res.headers["content-disposition"]

    rows = list(csv.reader(io.StringIO(res.text)))
    flat = [c for row in rows for c in row]
    assert "summary" in flat
    assert "trend" in flat
    assert "scenarios_analyzed" in flat
    assert "disruption_type" in flat
