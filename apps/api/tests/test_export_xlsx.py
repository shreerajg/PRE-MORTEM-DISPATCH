"""Excel (.xlsx) export: workbook shape, data parity with CSV, and formula safety."""

from __future__ import annotations

import csv
import io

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

    return load_workbook(io.BytesIO(res.content), read_only=False)


def test_export_xlsx_endpoint_returns_workbook(client, baseline):
    sid = _create(client, baseline, name="XLSX named")["scenario"]["id"]
    client.post(f"/api/v1/scenarios/{sid}/recover")

    res = client.get(f"/api/v1/scenarios/{sid}/export.xlsx")
    assert res.status_code == 200, res.text
    assert "openxmlformats" in res.headers["content-type"]
    assert "attachment" in res.headers["content-disposition"]
    assert res.headers["content-disposition"].rstrip('"').endswith(".xlsx")

    wb = _load(res)
    assert {"Overview", "Allocations", "Unmet", "KPIs"}.issubset(set(wb.sheetnames))

    alloc = wb["Allocations"]
    assert [c.value for c in alloc[1]] == [
        "plan", "warehouse_id", "destination_id", "product_id", "route_id", "quantity",
    ]
    alloc_rows = list(alloc.iter_rows(min_row=2, values_only=True))
    assert any(r[0] == "baseline" for r in alloc_rows)
    assert any(r[0] == "recovered" for r in alloc_rows)
    # quantities stay numeric so they are usable in Excel
    for r in alloc_rows:
        assert isinstance(r[5], (int, float)), r

    kpi_rows = list(wb["KPIs"].iter_rows(min_row=2, values_only=True))
    assert any(r[0] == "baseline" and r[1] == "fulfillment_rate" for r in kpi_rows)
    assert any(r[0] == "baseline" and r[1] == "risk_breakdown" for r in kpi_rows)

    overview_text = " ".join(
        str(cell) for row in wb["Overview"].iter_rows(values_only=True) for cell in row if cell is not None
    )
    assert f"Scenario: XLSX named ({sid})" in overview_text


def test_export_xlsx_data_matches_csv(client, baseline):
    sid = _create(client, baseline)["scenario"]["id"]
    client.post(f"/api/v1/scenarios/{sid}/recover")

    csv_res = client.get(f"/api/v1/scenarios/{sid}/export")
    xlsx_res = client.get(f"/api/v1/scenarios/{sid}/export.xlsx")
    assert csv_res.status_code == 200
    assert xlsx_res.status_code == 200

    # Sum allocation quantities from CSV (rows that start with a warehouse id).
    csv_rows = list(csv.reader(io.StringIO(csv_res.text)))
    csv_total = sum(float(row[4]) for row in csv_rows if len(row) >= 5 and row[0].startswith("WH-"))

    wb = _load(xlsx_res)
    xlsx_total = sum(r[5] for r in wb["Allocations"].iter_rows(min_row=2, values_only=True))

    assert abs(csv_total - xlsx_total) < 1e-6


def test_export_xlsx_escapes_spreadsheet_formulas():
    from app.services.reporting import export_scenario_xlsx

    payload = export_scenario_xlsx(
        {"id": "scenario-x", "name": '=HYPERLINK("https://example.com")'},
        [
            {
                "id": "plan-x",
                "type": "baseline",
                "allocations": [
                    {
                        "warehouse_id": "+WH-1",
                        "destination_id": " \t@SUM(1,1)",
                        "product_id": "-P",
                        "route_id": "=CMD()",
                        "quantity": 3,
                    }
                ],
                "unmet": [{"destination_id": "DEST-1", "product_id": "PRD-A", "quantity": 2, "priority": 1}],
                "kpis": {"cost_delta": -12.5, "meta": {"backup": True}},
            }
        ],
    )

    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(payload))

    alloc_row = next(r for r in wb["Allocations"].iter_rows(min_row=2, values_only=True))
    assert alloc_row[1] == "'+WH-1"
    assert alloc_row[2] == "' \t@SUM(1,1)"
    assert alloc_row[3] == "'-P"
    assert alloc_row[4] == "'=CMD()"
    assert alloc_row[5] == 3

    unmet_row = next(r for r in wb["Unmet"].iter_rows(min_row=2, values_only=True))
    assert unmet_row[1:] == ("DEST-1", "PRD-A", 2, 1)

    kpi = {(r[0], r[1]): r[2] for r in wb["KPIs"].iter_rows(min_row=2, values_only=True)}
    assert kpi[("baseline", "cost_delta")] == -12.5
    assert kpi[("baseline", "meta")] == '{"backup": true}'
