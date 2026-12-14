"""Scenario fork, notes, and all-scenarios Excel export."""

from __future__ import annotations

import io

import pytest

CLOSURE = {"type": "route_closure", "params": {"route_id": "RT-03"}}


def _create(client, baseline, name=None):
    payload = {"baseline_plan_id": baseline["id"], "disruption": CLOSURE}
    if name is not None:
        payload["name"] = name
    res = client.post("/api/v1/scenarios", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def _load(res):
    from openpyxl import load_workbook

    return load_workbook(io.BytesIO(res.content), read_only=True)


def test_duplicate_scenario_copies_baseline_and_disruptions(client, baseline):
    body = _create(client, baseline, name="Q4 lane failure")
    sid = body["scenario"]["id"]

    res = client.post(f"/api/v1/scenarios/{sid}/duplicate")
    assert res.status_code == 200, res.text
    dup = res.json()

    assert dup["scenario"]["id"] != sid
    assert dup["scenario"]["baseline_plan_id"] == baseline["id"]
    assert dup["scenario"]["disruption"] == body["scenario"]["disruption"]
    assert dup["scenario"]["name"] == "Q4 lane failure (copy)"

    # A duplicate is a fresh run: it gets its own disrupted plan, same model.
    assert dup["scenario"]["disrupted_plan_id"] != body["scenario"]["disrupted_plan_id"]
    assert (
        dup["disrupted_plan"]["kpis"]["fulfillment_rate"]
        == pytest.approx(body["disrupted_plan"]["kpis"]["fulfillment_rate"])
    )

    # Duplicating a copy increments the numeric suffix.
    dup2 = client.post(f"/api/v1/scenarios/{dup['scenario']['id']}/duplicate").json()
    assert dup2["scenario"]["name"] == "Q4 lane failure (copy 2)"


def test_duplicate_unknown_scenario_404(client):
    assert client.post("/api/v1/scenarios/nope/duplicate").status_code == 404


def test_scenario_notes_set_and_clear(client, baseline):
    sid = _create(client, baseline)["scenario"]["id"]

    res = client.patch(f"/api/v1/scenarios/{sid}/notes", json={"notes": "  Watch RT-03 lane  "})
    assert res.status_code == 200, res.text
    assert res.json()["scenario"]["notes"] == "Watch RT-03 lane"

    listed = client.get("/api/v1/scenarios/", params={"limit": 100}).json()["scenarios"]
    row = next(s for s in listed if s["id"] == sid)
    assert row["notes"] == "Watch RT-03 lane"

    blank = client.patch(f"/api/v1/scenarios/{sid}/notes", json={"notes": "   "})
    assert blank.status_code == 200, blank.text
    assert blank.json()["scenario"]["notes"] is None

    assert client.patch("/api/v1/scenarios/nope/notes", json={"notes": "x"}).status_code == 404


def test_export_all_scenarios_xlsx_endpoint(client, baseline):
    body_a = _create(client, baseline, name="Scenario A")
    sid_a = body_a["scenario"]["id"]
    client.post(f"/api/v1/scenarios/{sid_a}/recover")
    _create(client, baseline, name="Scenario B")

    res = client.get("/api/v1/scenarios/export-all.xlsx")
    assert res.status_code == 200, res.text
    assert "openxmlformats" in res.headers["content-type"]
    assert "attachment" in res.headers["content-disposition"]

    wb = _load(res)
    assert "Overview" in wb.sheetnames
    assert len(wb.sheetnames) >= 3  # Overview + Scenario A + Scenario B

    overview_rows = list(wb["Overview"].iter_rows(min_row=2, values_only=True))
    assert sid_a in [r[0] for r in overview_rows]

    # At least one scenario sheet carries allocation rows for a plan type.
    alloc_found = False
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            if row and row[0] in ("baseline", "disrupted", "recovered") and len(row) >= 6:
                alloc_found = True
    assert alloc_found
