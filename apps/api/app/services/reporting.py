from __future__ import annotations

import csv
import io
from typing import Any, Dict, List


_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _spreadsheet_safe(value):
    """Escape untrusted text that spreadsheet apps could evaluate as a formula.

    Only string values are escaped, so numeric KPI values (including negative
    deltas) remain numeric in downstream spreadsheet tools.
    """
    if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def _normalize_plan(plan):
    """Return ``(pid, ptype, allocations, unmet, kpis)`` for a plan dict or object."""
    if isinstance(plan, dict):
        pid = plan.get("id", "plan")
        ptype = plan.get("type", "unknown")
        data = plan.get("data", plan)
        allocations = data.get("allocations", plan.get("allocations", []))
        unmet = data.get("unmet", plan.get("unmet", []))
        kpis = data.get("kpis", plan.get("kpis", {}))
    else:
        pid = getattr(plan, "id", "plan")
        ptype = getattr(plan, "type", "unknown")
        allocations = getattr(plan, "allocations", [])
        unmet = getattr(plan, "unmet", [])
        kpis = getattr(plan, "kpis", {})
    return pid, ptype, allocations, unmet, kpis


def export_scenario_csv(scenario, plans) -> bytes:
    """
    Generate CSV content for allocations, unmet, kpis.
    scenario: dict with at least id
    plans: list of plan dicts or AllocationResult-like dicts, or dict mapping type->plan
    Returns bytes ready for response.
    CSV sections separated by blank lines and section headers.
    """
    output = io.StringIO()
    writer = csv.writer(output)

    # Normalize scenario
    if isinstance(scenario, dict):
        scen_id = scenario.get("id", "scenario")
        scen_name = scenario.get("name")
    else:
        scen_id = getattr(scenario, "id", "scenario")
        scen_name = getattr(scenario, "name", None)
    if scen_name:
        writer.writerow([
            f"Scenario: {_spreadsheet_safe(scen_name)} ({_spreadsheet_safe(scen_id)})"
        ])
    else:
        writer.writerow([_spreadsheet_safe(f"Scenario: {scen_id}")])
    writer.writerow([])

    # Normalize plans to list
    if isinstance(plans, dict):
        plan_list = list(plans.values())
    elif isinstance(plans, list):
        plan_list = plans
    else:
        plan_list = [plans]

    for plan in plan_list:
        pid, ptype, allocations, unmet, kpis = _normalize_plan(plan)

        writer.writerow([
            f"Plan: {_spreadsheet_safe(pid)} ({_spreadsheet_safe(ptype)})"
        ])
        # Allocations section
        writer.writerow(["Allocations"])
        writer.writerow(["warehouse_id", "destination_id", "product_id", "route_id", "quantity"])
        for a in allocations or []:
            if isinstance(a, dict):
                writer.writerow([
                    _spreadsheet_safe(a.get("warehouse_id", "")),
                    _spreadsheet_safe(a.get("destination_id", "")),
                    _spreadsheet_safe(a.get("product_id", "")),
                    _spreadsheet_safe(a.get("route_id", "")),
                    a.get("quantity", ""),
                ])
            else:
                writer.writerow([
                    _spreadsheet_safe(getattr(a, "warehouse_id", "")),
                    _spreadsheet_safe(getattr(a, "destination_id", "")),
                    _spreadsheet_safe(getattr(a, "product_id", "")),
                    _spreadsheet_safe(getattr(a, "route_id", "")),
                    getattr(a, "quantity", ""),
                ])
        writer.writerow([])
        # Unmet section
        writer.writerow(["Unmet"])
        writer.writerow(["destination_id", "product_id", "quantity", "priority"])
        for u in unmet or []:
            if isinstance(u, dict):
                writer.writerow([
                    _spreadsheet_safe(u.get("destination_id", "")),
                    _spreadsheet_safe(u.get("product_id", "")),
                    u.get("quantity", ""),
                    u.get("priority", ""),
                ])
            else:
                writer.writerow([
                    _spreadsheet_safe(getattr(u, "destination_id", "")),
                    _spreadsheet_safe(getattr(u, "product_id", "")),
                    getattr(u, "quantity", ""),
                    getattr(u, "priority", ""),
                ])
        writer.writerow([])
        # KPIs section
        writer.writerow(["KPIs"])
        if isinstance(kpis, dict):
            writer.writerow(["metric", "value"])
            for k, v in kpis.items():
                # ensure no dict nesting explosion
                if isinstance(v, dict):
                    import json
                    writer.writerow([k, json.dumps(v)])
                else:
                    writer.writerow([_spreadsheet_safe(k), _spreadsheet_safe(v)])
        else:
            # KPISnapshot object
            writer.writerow(["metric", "value"])
            try:
                kd = kpis.model_dump() if hasattr(kpis, "model_dump") else dict(kpis)
                for k, v in kd.items():
                    if isinstance(v, dict):
                        import json
                        writer.writerow([k, json.dumps(v)])
                    else:
                        writer.writerow([_spreadsheet_safe(k), _spreadsheet_safe(v)])
            except Exception:
                writer.writerow(["kpis", str(kpis)])
        writer.writerow([])
        writer.writerow([])

    content = output.getvalue()
    return content.encode("utf-8")


def export_scenario_xlsx(scenario, plans) -> bytes:
    """Render a scenario and its plans as an Excel workbook (.xlsx).

    Mirrors :func:`export_scenario_csv` as four sheets:

    * ``Overview`` — scenario identity and the baseline/disrupted/recovered plan list
    * ``Allocations`` — every shipment, one row per plan
    * ``Unmet`` — gaps with destination, product, quantity and priority
    * ``KPIs`` — flattened metric/value pairs for each plan

    String cells beginning with a spreadsheet-formula prefix are escaped with a
    leading apostrophe so Excel never evaluates untrusted data as formulas; numeric
    KPI values (including negative deltas) stay numeric.
    """
    import json

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    if isinstance(scenario, dict):
        scen_id = scenario.get("id", "scenario")
        scen_name = scenario.get("name")
    else:
        scen_id = getattr(scenario, "id", "scenario")
        scen_name = getattr(scenario, "name", None)

    if isinstance(plans, dict):
        plan_list = list(plans.values())
    elif isinstance(plans, list):
        plan_list = plans
    else:
        plan_list = [plans]

    normalized = [_normalize_plan(p) for p in plan_list]

    wb = Workbook()
    ws = wb.active
    ws.title = "Overview"

    header_font = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="EEF2F7")

    def _write_headers(sheet, headers):
        sheet.append(list(headers))
        for col, _ in enumerate(headers, start=1):
            cell = sheet.cell(row=1, column=col)
            cell.font = header_font
            cell.fill = header_fill
        sheet.freeze_panes = "A2"

    # --- Overview -----------------------------------------------------------
    ws["A1"] = _spreadsheet_safe("Pre-Mortem Dispatch — Scenario Export")
    ws["A1"].font = Font(bold=True, size=13)
    if scen_name:
        ws["A2"] = _spreadsheet_safe(f"Scenario: {scen_name} ({scen_id})")
    else:
        ws["A2"] = _spreadsheet_safe(f"Scenario: {scen_id}")
    ws.append([])
    _write_headers(ws, ["plan_type", "plan_id"])
    for pid, ptype, _a, _u, _k in normalized:
        ws.append([_spreadsheet_safe(ptype), _spreadsheet_safe(pid)])

    # --- Allocations --------------------------------------------------------
    ws_alloc = wb.create_sheet("Allocations")
    _write_headers(ws_alloc, ["plan", "warehouse_id", "destination_id", "product_id", "route_id", "quantity"])
    for _pid, ptype, allocations, _u, _k in normalized:
        for a in allocations or []:
            if isinstance(a, dict):
                ws_alloc.append([
                    _spreadsheet_safe(ptype),
                    _spreadsheet_safe(a.get("warehouse_id", "")),
                    _spreadsheet_safe(a.get("destination_id", "")),
                    _spreadsheet_safe(a.get("product_id", "")),
                    _spreadsheet_safe(a.get("route_id", "")),
                    a.get("quantity", ""),
                ])
            else:
                ws_alloc.append([
                    _spreadsheet_safe(ptype),
                    _spreadsheet_safe(getattr(a, "warehouse_id", "")),
                    _spreadsheet_safe(getattr(a, "destination_id", "")),
                    _spreadsheet_safe(getattr(a, "product_id", "")),
                    _spreadsheet_safe(getattr(a, "route_id", "")),
                    getattr(a, "quantity", ""),
                ])

    # --- Unmet --------------------------------------------------------------
    ws_unmet = wb.create_sheet("Unmet")
    _write_headers(ws_unmet, ["plan", "destination_id", "product_id", "quantity", "priority"])
    for _pid, ptype, _a, unmet, _k in normalized:
        for u in unmet or []:
            if isinstance(u, dict):
                ws_unmet.append([
                    _spreadsheet_safe(ptype),
                    _spreadsheet_safe(u.get("destination_id", "")),
                    _spreadsheet_safe(u.get("product_id", "")),
                    u.get("quantity", ""),
                    u.get("priority", ""),
                ])
            else:
                ws_unmet.append([
                    _spreadsheet_safe(ptype),
                    _spreadsheet_safe(getattr(u, "destination_id", "")),
                    _spreadsheet_safe(getattr(u, "product_id", "")),
                    getattr(u, "quantity", ""),
                    getattr(u, "priority", ""),
                ])

    # --- KPIs ---------------------------------------------------------------
    ws_kpi = wb.create_sheet("KPIs")
    _write_headers(ws_kpi, ["plan", "metric", "value"])
    for _pid, ptype, _a, _u, kpis in normalized:
        if isinstance(kpis, dict):
            items = kpis.items()
        else:
            try:
                items = (kpis.model_dump() if hasattr(kpis, "model_dump") else dict(kpis)).items()
            except Exception:
                items = [("kpis", str(kpis))]
        for metric, value in items:
            if isinstance(value, dict):
                value = json.dumps(value)
            ws_kpi.append([
                _spreadsheet_safe(ptype),
                _spreadsheet_safe(str(metric)),
                _spreadsheet_safe(value),
            ])

    # --- Column widths ------------------------------------------------------
    def _fit(sheet, min_w=10, max_w=42):
        for col in sheet.columns:
            letter = get_column_letter(col[0].column)
            longest = max((len(str(cell.value)) if cell.value is not None else 0) for cell in col)
            sheet.column_dimensions[letter].width = min(max(longest + 2, min_w), max_w)

    for sheet in (ws, ws_alloc, ws_unmet, ws_kpi):
        _fit(sheet)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def export_all_scenarios_xlsx(items) -> bytes:
    """Render every scenario into one Excel workbook.

    ``items`` is a list of dicts shaped as ``{"scenario": scen, "plans": [plan, ...]}``
    (plans in display order, baseline → recovered). The workbook has an Overview sheet
    plus one sheet per scenario with sectioned Allocations / Unmet / KPIs rows — the
    same data as a single-scenario export, flattened onto one sheet per run.
    """
    import json

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    header_font = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="EEF2F7")

    def _write_headers(sheet, headers):
        sheet.append(list(headers))
        for col, _ in enumerate(headers, start=1):
            cell = sheet.cell(row=1, column=col)
            cell.font = header_font
            cell.fill = header_fill
        sheet.freeze_panes = "A2"

    def _plan_list(plans):
        if isinstance(plans, dict):
            return list(plans.values())
        if isinstance(plans, list):
            return plans
        return [plans]

    def _sheet_title(key, used):
        base = (str(key) or "scenario").strip()
        for ch in "[]:*?/\\":
            base = base.replace(ch, "_")
        title = base[:28] or "scenario"
        candidate = title
        index = 2
        while candidate in used:
            suffix = f"_{index}"
            candidate = f"{title[: 28 - len(suffix)]}{suffix}"
            index += 1
        used.add(candidate)
        return candidate

    wb = Workbook()
    overview = wb.active
    overview.title = "Overview"
    overview["A1"] = "Pre-Mortem Dispatch — All Scenarios Export"
    overview["A1"].font = Font(bold=True, size=13)
    overview.append([])
    _write_headers(
        overview,
        ["scenario_id", "name", "status", "baseline_plan_id", "disrupted_plan_id", "recovered_plan_id", "notes"],
    )

    used_sheets = {"Overview"}
    for item in items or []:
        scen = item.get("scenario", {})
        scenario_id = scen.get("id", "scenario") if isinstance(scen, dict) else getattr(scen, "id", "scenario")
        scenario_name = scen.get("name") if isinstance(scen, dict) else getattr(scen, "name", None)
        status = scen.get("status") if isinstance(scen, dict) else getattr(scen, "status", None)
        notes = scen.get("notes") if isinstance(scen, dict) else getattr(scen, "notes", None)
        overview.append([
            _spreadsheet_safe(scenario_id),
            _spreadsheet_safe(scenario_name) if scenario_name else None,
            _spreadsheet_safe(status) if status else None,
            _spreadsheet_safe(scen.get("baseline_plan_id")) if isinstance(scen, dict) else None,
            _spreadsheet_safe(scen.get("disrupted_plan_id")) if isinstance(scen, dict) else None,
            _spreadsheet_safe(scen.get("recovered_plan_id")) if isinstance(scen, dict) else None,
            _spreadsheet_safe(notes) if notes else None,
        ])

        normalized = [_normalize_plan(p) for p in _plan_list(item.get("plans"))]
        ws = wb.create_sheet(_sheet_title(scenario_id, used_sheets))
        if scenario_name:
            ws["A1"] = _spreadsheet_safe(f"Scenario: {scenario_name} ({scenario_id})")
        else:
            ws["A1"] = _spreadsheet_safe(f"Scenario: {scenario_id}")
        ws["A1"].font = Font(bold=True, size=12)

        ws.append([])
        _write_headers(ws, ["plan_type", "plan_id"])
        for pid, ptype, _a, _u, _k in normalized:
            ws.append([_spreadsheet_safe(ptype), _spreadsheet_safe(pid)])
        ws.append([])

        _write_headers(ws, ["plan", "warehouse_id", "destination_id", "product_id", "route_id", "quantity"])
        for _pid, ptype, allocations, _u, _k in normalized:
            for a in allocations or []:
                if isinstance(a, dict):
                    ws.append([
                        _spreadsheet_safe(ptype),
                        _spreadsheet_safe(a.get("warehouse_id", "")),
                        _spreadsheet_safe(a.get("destination_id", "")),
                        _spreadsheet_safe(a.get("product_id", "")),
                        _spreadsheet_safe(a.get("route_id", "")),
                        a.get("quantity", ""),
                    ])
                else:
                    ws.append([
                        _spreadsheet_safe(ptype),
                        _spreadsheet_safe(getattr(a, "warehouse_id", "")),
                        _spreadsheet_safe(getattr(a, "destination_id", "")),
                        _spreadsheet_safe(getattr(a, "product_id", "")),
                        _spreadsheet_safe(getattr(a, "route_id", "")),
                        getattr(a, "quantity", ""),
                    ])
        ws.append([])

        _write_headers(ws, ["plan", "destination_id", "product_id", "quantity", "priority"])
        for _pid, ptype, _a, unmet, _k in normalized:
            for u in unmet or []:
                if isinstance(u, dict):
                    ws.append([
                        _spreadsheet_safe(ptype),
                        _spreadsheet_safe(u.get("destination_id", "")),
                        _spreadsheet_safe(u.get("product_id", "")),
                        u.get("quantity", ""),
                        u.get("priority", ""),
                    ])
                else:
                    ws.append([
                        _spreadsheet_safe(ptype),
                        _spreadsheet_safe(getattr(u, "destination_id", "")),
                        _spreadsheet_safe(getattr(u, "product_id", "")),
                        getattr(u, "quantity", ""),
                        getattr(u, "priority", ""),
                    ])
        ws.append([])

        _write_headers(ws, ["plan", "metric", "value"])
        for _pid, ptype, _a, _u, kpis in normalized:
            if isinstance(kpis, dict):
                items_iter = kpis.items()
            else:
                try:
                    items_iter = (kpis.model_dump() if hasattr(kpis, "model_dump") else dict(kpis)).items()
                except Exception:
                    items_iter = [("kpis", str(kpis))]
            for metric, value in items_iter:
                if isinstance(value, dict):
                    value = json.dumps(value)
                ws.append([
                    _spreadsheet_safe(ptype),
                    _spreadsheet_safe(str(metric)),
                    _spreadsheet_safe(value),
                ])

    def _fit(sheet, min_w=10, max_w=42):
        for col in sheet.columns:
            letter = get_column_letter(col[0].column)
            longest = max((len(str(cell.value)) if cell.value is not None else 0) for cell in col)
            sheet.column_dimensions[letter].width = min(max(longest + 2, min_w), max_w)

    for sheet in wb.worksheets:
        _fit(sheet)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def export_all_scenarios_csv(items) -> bytes:
    """Render every scenario as one CSV file.

    ``items`` is a list of dicts shaped as ``{"scenario": scen, "plans": [plan, ...]}``
    (plans in display order, baseline → recovered). Each scenario is a ``Scenario:``
    header followed by the per-plan ``Allocations`` / ``Unmet`` / ``KPIs`` sections,
    using the same data and formula escaping as :func:`export_scenario_csv`.
    """
    output = io.StringIO()
    writer = csv.writer(output)

    for item in items or []:
        scen = item.get("scenario", {})
        if isinstance(scen, dict):
            scen_id = scen.get("id", "scenario")
            scen_name = scen.get("name")
        else:
            scen_id = getattr(scen, "id", "scenario")
            scen_name = getattr(scen, "name", None)
        if scen_name:
            writer.writerow([
                f"Scenario: {_spreadsheet_safe(scen_name)} ({_spreadsheet_safe(scen_id)})"
            ])
        else:
            writer.writerow([_spreadsheet_safe(f"Scenario: {scen_id}")])
        writer.writerow([])

        plans = item.get("plans")
        if isinstance(plans, dict):
            plan_list = list(plans.values())
        elif isinstance(plans, list):
            plan_list = plans
        else:
            plan_list = [plans]

        for plan in plan_list:
            pid, ptype, allocations, unmet, kpis = _normalize_plan(plan)
            writer.writerow([
                f"Plan: {_spreadsheet_safe(pid)} ({_spreadsheet_safe(ptype)})"
            ])
            writer.writerow(["Allocations"])
            writer.writerow(["warehouse_id", "destination_id", "product_id", "route_id", "quantity"])
            for a in allocations or []:
                if isinstance(a, dict):
                    writer.writerow([
                        _spreadsheet_safe(a.get("warehouse_id", "")),
                        _spreadsheet_safe(a.get("destination_id", "")),
                        _spreadsheet_safe(a.get("product_id", "")),
                        _spreadsheet_safe(a.get("route_id", "")),
                        a.get("quantity", ""),
                    ])
                else:
                    writer.writerow([
                        _spreadsheet_safe(getattr(a, "warehouse_id", "")),
                        _spreadsheet_safe(getattr(a, "destination_id", "")),
                        _spreadsheet_safe(getattr(a, "product_id", "")),
                        _spreadsheet_safe(getattr(a, "route_id", "")),
                        getattr(a, "quantity", ""),
                    ])
            writer.writerow([])
            writer.writerow(["Unmet"])
            writer.writerow(["destination_id", "product_id", "quantity", "priority"])
            for u in unmet or []:
                if isinstance(u, dict):
                    writer.writerow([
                        _spreadsheet_safe(u.get("destination_id", "")),
                        _spreadsheet_safe(u.get("product_id", "")),
                        u.get("quantity", ""),
                        u.get("priority", ""),
                    ])
                else:
                    writer.writerow([
                        _spreadsheet_safe(getattr(u, "destination_id", "")),
                        _spreadsheet_safe(getattr(u, "product_id", "")),
                        getattr(u, "quantity", ""),
                        getattr(u, "priority", ""),
                    ])
            writer.writerow([])
            writer.writerow(["KPIs"])
            writer.writerow(["metric", "value"])
            if isinstance(kpis, dict):
                items_iter = kpis.items()
            else:
                try:
                    items_iter = (kpis.model_dump() if hasattr(kpis, "model_dump") else dict(kpis)).items()
                except Exception:
                    items_iter = [("kpis", str(kpis))]
            for metric, value in items_iter:
                if isinstance(value, dict):
                    import json
                    value = json.dumps(value)
                writer.writerow([
                    _spreadsheet_safe(str(metric)),
                    _spreadsheet_safe(value),
                ])
            writer.writerow([])
            writer.writerow([])

    content = output.getvalue()
    return content.encode("utf-8")
