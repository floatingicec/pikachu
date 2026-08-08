import pandas as pd
from dash import dash_table, dcc
import dash_bootstrap_components as dbc

from src.dash_app.tabs.trade_idea_funnel_tab import (
    _action_audit_table,
    _audit_status_counts,
    apply_audit_status_update,
)


def _walk(component):
    if isinstance(component, (list, tuple)):
        for child in component:
            yield from _walk(child)
        return
    if component is None:
        return
    yield component
    children = getattr(component, "children", None)
    if children is not None:
        yield from _walk(children)


def test_action_audit_table_renders_recent_workflow_handoffs():
    audit = pd.DataFrame(
        [
            {
                "Created At": "2026-07-20",
                "Action ID": "USDJPY_LONG_Backtest",
                "Candidate": "USDJPY LONG",
                "Priority": "High",
                "Action": "Backtest",
                "Route": "/backtest",
                "Open": "[Open](/backtest?prefill=abc)",
                "Summary": "momentum on USDJPY Curncy",
                "Status": "Staged",
                "Review Note": "",
            },
            {
                "Created At": "2026-07-20",
                "Action ID": "EURUSD_SHORT_Signal",
                "Candidate": "EURUSD SHORT",
                "Priority": "Watch",
                "Action": "Signal",
                "Route": "/signals",
                "Open": "[Open](/signals?prefill=def)",
                "Summary": "MacroRegimeTrend on EURUSD Curncy",
                "Status": "Validated",
                "Review Note": "Good signal stability.",
            }
        ]
    )

    rendered = _action_audit_table(audit, status_filter="All")
    tables = [component for component in _walk(rendered) if isinstance(component, dash_table.DataTable)]

    assert tables
    assert tables[0].data[0]["Candidate"] == "USDJPY LONG"
    assert tables[0].data[0]["Status"] == "Staged"
    open_column = next(column for column in tables[0].columns if column["id"] == "Open")
    assert open_column["presentation"] == "markdown"
    assert tables[0].row_selectable == "single"
    assert tables[0].style_data_conditional[0]["if"]["column_id"] == "Action ID"

    dropdowns = [component for component in _walk(rendered) if isinstance(component, dcc.Dropdown)]
    buttons = [component for component in _walk(rendered) if isinstance(component, dbc.Button)]
    textareas = [component for component in _walk(rendered) if isinstance(component, dbc.Textarea)]
    assert dropdowns
    assert {option["value"] for option in dropdowns[0].options} >= {"Reviewing", "Validated", "Monitoring", "Rejected"}
    assert any(option["value"] == "All" for option in dropdowns[1].options)
    assert any(button.id == "tif-audit-status-btn" for button in buttons)
    assert any(textarea.id == "tif-audit-note" for textarea in textareas)


def test_audit_status_counts_summarize_pm_queue():
    audit = pd.DataFrame(
        [
            {"Status": "Staged"},
            {"Status": "Validated"},
            {"Status": "Validated"},
            {"Status": "Rejected"},
        ]
    )

    counts = _audit_status_counts(audit)

    assert counts == {"Staged": 1, "Reviewing": 0, "Validated": 2, "Monitoring": 0, "Rejected": 1}


def test_action_audit_table_filters_by_status():
    audit = pd.DataFrame(
        [
            {
                "Action ID": "USDJPY_LONG_Backtest",
                "Created At": "2026-07-20",
                "Candidate": "USDJPY LONG",
                "Priority": "High",
                "Action": "Backtest",
                "Route": "/backtest",
                "Open": "[Open](/backtest?prefill=abc)",
                "Summary": "momentum on USDJPY Curncy",
                "Status": "Staged",
                "Review Note": "",
            },
            {
                "Action ID": "EURUSD_SHORT_Signal",
                "Created At": "2026-07-20",
                "Candidate": "EURUSD SHORT",
                "Priority": "Watch",
                "Action": "Signal",
                "Route": "/signals",
                "Open": "[Open](/signals?prefill=def)",
                "Summary": "MacroRegimeTrend on EURUSD Curncy",
                "Status": "Validated",
                "Review Note": "Good signal stability.",
            },
        ]
    )

    rendered = _action_audit_table(audit, status_filter="Validated")
    tables = [component for component in _walk(rendered) if isinstance(component, dash_table.DataTable)]

    assert len(tables[0].data) == 1
    assert tables[0].data[0]["Status"] == "Validated"


def test_apply_audit_status_update_uses_selected_action_id(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.dash_app.tabs.trade_idea_funnel_tab.update_action_audit_status",
        lambda action_id, status, review_note="": calls.append((action_id, status, review_note)),
    )
    monkeypatch.setattr(
        "src.dash_app.tabs.trade_idea_funnel_tab.load_action_audit",
        lambda limit=25: pd.DataFrame(
            [
                {
                    "Action ID": "USDJPY_LONG_Backtest",
                    "Created At": "2026-07-20",
                    "Candidate": "USDJPY LONG",
                    "Priority": "High",
                    "Action": "Backtest",
                    "Route": "/backtest",
                    "Open": "[Open](/backtest?prefill=abc)",
                    "Summary": "momentum on USDJPY Curncy",
                    "Status": "Validated",
                    "Review Note": "Walk-forward was acceptable.",
                }
            ]
        ),
    )

    rendered = apply_audit_status_update(
        1,
        [0],
        [{"Action ID": "USDJPY_LONG_Backtest"}],
        "Validated",
        "Validated",
        "Walk-forward was acceptable.",
    )

    assert calls == [("USDJPY_LONG_Backtest", "Validated", "Walk-forward was acceptable.")]
    tables = [component for component in _walk(rendered) if isinstance(component, dash_table.DataTable)]
    assert tables[0].data[0]["Status"] == "Validated"
    assert tables[0].data[0]["Review Note"] == "Walk-forward was acceptable."
