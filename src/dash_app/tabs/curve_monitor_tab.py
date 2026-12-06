import dash
from dash import dcc, html
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
from datetime import date
import pandas as pd

from src.dash_app.app import app
from src.dash_app.components.ag_grid import create_ag_grid
from src.analytics.curves.curve_cache_manager import (
    get_monitor_data,
    purge_curve_cache,
    refresh_preloaded_curves,
    toggle_preload,
)


layout = html.Div(
    [
        dbc.Row(
            [
                dbc.Col(
                    [
                        html.Label(
                            "Curve scope",
                            htmlFor="monitor-scope-filter",
                            className="text-muted small",
                        ),
                        dcc.Dropdown(
                            id="monitor-scope-filter",
                            options=[
                                {"label": "All registered curves", "value": "all"},
                                {
                                    "label": "Asia default curves (refreshable)",
                                    "value": "asia-defaults",
                                },
                                {"label": "All Asia curves", "value": "asia"},
                            ],
                            value="all",
                            clearable=False,
                            className="text-dark",
                        ),
                    ],
                    width=3,
                ),
                dbc.Col(
                    [
                        html.Label(
                            "Quick filter",
                            htmlFor="monitor-status-filter",
                            className="text-muted small",
                        ),
                        dcc.Dropdown(
                            id="monitor-status-filter",
                            options=[
                                {"label": "All statuses", "value": "all"},
                                {"label": "Preloaded", "value": "preloaded"},
                                {"label": "Stale", "value": "stale"},
                                {"label": "Never fetched", "value": "never-fetched"},
                                {
                                    "label": "Missing provider ticker",
                                    "value": "missing-provider",
                                },
                            ],
                            value="all",
                            clearable=False,
                            className="text-dark",
                        ),
                    ],
                    width=3,
                ),
                dbc.Col(
                    [
                        dbc.Button(
                            "Refresh Preloaded Curves",
                            id="monitor-fetch-btn",
                            color="primary",
                        ),
                        dbc.Button(
                            "Refresh Selected",
                            id="monitor-refresh-selected-btn",
                            color="info",
                            className="ms-2",
                        ),
                        dbc.Button(
                            "Purge Local Cache",
                            id="monitor-purge-btn",
                            color="warning",
                            outline=True,
                            className="ms-2",
                        ),
                    ],
                    width=3,
                ),
                dbc.Col(
                    [
                        dbc.Checkbox(
                            id="monitor-select-all-checkbox",
                            label="Select all visible",
                            value=False,
                            className="mt-2 d-inline-block align-middle text-light",
                        ),
                        dbc.Button(
                            "Apply preload changes",
                            id="monitor-apply-btn",
                            color="success",
                            size="sm",
                            className="ms-3 align-middle",
                            disabled=True,
                        ),
                    ],
                    width=3,
                ),
            ],
            className="mb-4 mt-3",
        ),
        html.Div(id="monitor-fetch-status"),
        html.Div(
            id="monitor-selection-status",
            className="text-muted small mb-2",
            children="Selection changes are staged until you apply them.",
        ),
        dcc.Store(id="monitor-fetch-trigger"),
        dcc.Store(id="monitor-load-trigger", data=True),
        dcc.Loading(
            id="monitor-loading",
            type="dot",
            color="#00FFFF",
            children=html.Div(
                [
                    html.Div(
                        id="monitor-summary",
                        className="mb-3",
                        style={"fontSize": "1.1rem"},
                    ),
                    html.H4("Curve Status", className="mt-4 mb-3"),
                    create_ag_grid(
                        [],
                        id="monitor-datatable",
                        title="Curve Cache Status & Preload Selection",
                        height=520,
                        page_size=20,
                        floating_filter=True,
                        quick_filter=True,
                        row_selection="multiple",
                        selected_rows=[],
                        csv_filename="curve_cache_monitor.csv",
                        column_defs=[
                            {"field": "curve_key", "headerName": "CURVE", "pinned": "left", "minWidth": 135, "tooltipField": "curve_key"},
                            {"field": "region", "headerName": "REGION", "minWidth": 95},
                            {"field": "currency", "headerName": "CCY", "minWidth": 82},
                            {"field": "type", "headerName": "TYPE", "minWidth": 95},
                            {"field": "default_scope", "headerName": "DEFAULT SET", "minWidth": 115},
                            {"field": "days_cached", "headerName": "DAYS CACHED", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "minWidth": 112},
                            {"field": "max_date_str", "headerName": "LATEST SNAPSHOT", "minWidth": 130},
                            {"field": "status", "headerName": "STATUS", "cellRenderer": "StitchStatusPill", "minWidth": 145},
                        ],
                    ),
                ]
            ),
        ),
    ]
)


@app.callback(
    [
        Output("monitor-summary", "children"),
        Output("monitor-datatable", "rowData"),
        Output("monitor-datatable", "selectedRows"),
        Output("monitor-fetch-btn", "children"),
    ],
    [
        Input("monitor-load-trigger", "data"),
        Input("monitor-fetch-status", "children"),
        Input("monitor-scope-filter", "value"),
        Input("monitor-status-filter", "value"),
    ],
)
def load_monitor_data(_load_trigger, _fetch_status, scope="all", status_filter="all"):
    try:
        frame = get_monitor_data()
    except Exception as exc:
        warning = dbc.Alert(
            "Curve status is unavailable from the unified DAO. "
            f"No cache state was inferred: {exc}",
            color="warning",
        )
        return warning, [], [], "Refresh preloaded curves"
    if frame.empty:
        warning = dbc.Alert(
            "The unified DAO returned no registered curve status rows.",
            color="warning",
        )
        return warning, [], [], "Refresh preloaded curves"

    visible_frame = _filter_curve_scope(frame, scope, status_filter)
    if visible_frame.empty:
        warning = dbc.Alert(
            "No curves match the selected monitor scope.",
            color="warning",
        )
        return warning, [], [], f"Refresh {int(frame['preload'].sum())} preloaded curves"

    total = len(visible_frame)
    preloaded = int(visible_frame["preload"].sum())
    with_bbg = int(visible_frame["has_bbg_ticker"].sum())
    up_to_date = int(visible_frame["up_to_date"].sum())
    stale_count = int((~visible_frame["up_to_date"] & visible_frame["max_date"].notna()).sum())
    never_count = int(visible_frame["max_date"].isna().sum())
    missing_ticker = max(0, total - with_bbg)
    fresh_ratio = up_to_date / max(1, total)
    if fresh_ratio >= 0.80:
        sla_color, sla_label = "success", "Healthy Cache SLA"
    elif fresh_ratio >= 0.25:
        sla_color, sla_label = "warning", "Degraded Cache SLA — Stale Snapshots Detected"
    else:
        sla_color, sla_label = "danger", "Critical Cache SLA — Stale Curve Snapshots"

    summary = dbc.Alert([
        html.Div([
            dbc.Badge(sla_label, color=sla_color, className="me-2 fs-6"),
            html.Span(
                f"{total} curves tracked · {up_to_date} fresh (<=3d) · {stale_count} stale · {never_count} never fetched · "
                f"{with_bbg} with provider IDs ({missing_ticker} missing ID) · {preloaded} preloaded",
                className="fw-semibold",
            ),
        ])
    ], color=sla_color, className="mb-0 py-2")

    display = visible_frame[
        [
            "curve_key",
            "region",
            "currency",
            "type",
            "refresh_priority",
            "has_bbg_ticker",
            "preload",
            "days_cached",
            "max_date",
            "staleness_days",
            "up_to_date",
        ]
    ].copy()
    display["max_date_str"] = display["max_date"].apply(
        lambda value: (
            value.isoformat()
            if pd.notna(value) and isinstance(value, date)
            else "—"
        )
    )
    display["status"] = display.apply(
        lambda row: (
            "Current"
            if row["up_to_date"]
            else (
                f"{row['staleness_days']}d stale"
                if row["staleness_days"] > 0
                else "Never fetched"
            )
        ),
        axis=1,
    )
    display["default_scope"] = display.apply(
        lambda row: "Asia default" if _is_asia_default(row) else "",
        axis=1,
    )
    table_data = display[
        [
            "curve_key",
            "region",
            "currency",
            "type",
            "default_scope",
            "preload",
            "days_cached",
            "max_date_str",
            "status",
        ]
    ].to_dict("records")
    for row in table_data:
        row["id"] = row["curve_key"]
    # Filtering is intentionally read-only.  Selecting/deselecting table rows
    # remains the explicit action that changes the persisted preload set.
    selected_rows = [row for row in table_data if bool(row.get("preload", False))]
    return summary, table_data, selected_rows, f"Refresh {int(frame['preload'].sum())} preloaded curves"


def _is_asia_default(row) -> bool:
    """Whether a registry row is part of the refreshable Asia default set."""
    return (
        str(row.get("region", "")) == "Asia"
        and int(row.get("refresh_priority", 999) or 999) < 999
        and bool(row.get("has_bbg_ticker"))
    )


def _filter_curve_scope(
    frame: pd.DataFrame,
    scope: str | None,
    status_filter: str | None = "all",
) -> pd.DataFrame:
    """Filter curve status rows by scope and common status shortcuts."""
    normalized_scope = scope or "all"
    if normalized_scope == "asia-defaults":
        visible = frame.loc[frame.apply(_is_asia_default, axis=1)].copy()
    elif normalized_scope == "asia":
        visible = frame.loc[frame["region"].astype(str) == "Asia"].copy()
    else:
        visible = frame.copy()

    normalized_status = status_filter or "all"
    if normalized_status == "preloaded":
        return visible.loc[visible["preload"].astype(bool)].copy()
    if normalized_status == "stale":
        return visible.loc[visible["staleness_days"] > 0].copy()
    if normalized_status == "never-fetched":
        return visible.loc[visible["max_date"].isna()].copy()
    if normalized_status == "missing-provider":
        return visible.loc[~visible["has_bbg_ticker"].astype(bool)].copy()
    return visible


@app.callback(
    Output("monitor-datatable", "selectedRows", allow_duplicate=True),
    Input("monitor-select-all-checkbox", "value"),
    State("monitor-datatable", "rowData"),
    prevent_initial_call=True,
)
def select_visible_curves(select_all_checked=None, deselect_clicks=None, data=None):
    """Select or deselect every row currently visible using master checkbox."""
    rows = data if data is not None else (deselect_clicks if isinstance(deselect_clicks, list) else [])
    if not rows:
        return []
    try:
        triggered = getattr(dash.ctx, "triggered_id", None)
    except Exception:
        triggered = None
    if triggered == "monitor-select-all-btn" or select_all_checked is True or (select_all_checked == 1 and deselect_clicks is None):
        return list(rows)
    if triggered == "monitor-deselect-all-btn" or select_all_checked is False:
        return []
    if select_all_checked:
        return list(rows)
    return []


@app.callback(
    [
        Output("monitor-fetch-status", "children", allow_duplicate=True),
        Output("monitor-fetch-trigger", "data"),
    ],
    Input("monitor-fetch-btn", "n_clicks"),
    prevent_initial_call='initial_duplicate',
)
def trigger_fetch(n_clicks):
    if not n_clicks:
        return dash.no_update, dash.no_update
    message = dbc.Alert(
        [
            dbc.Spinner(size="sm", color="info", spinnerClassName="me-2"),
            html.Span(
                "Submitting a governed curve refresh through the unified DAO..."
            ),
        ],
        color="info",
    )
    return message, n_clicks


@app.callback(
    Output("monitor-fetch-status", "children", allow_duplicate=True),
    Input("monitor-fetch-trigger", "data"),
    prevent_initial_call='initial_duplicate',
)
def execute_fetch(trigger_data):
    if not trigger_data:
        return dash.no_update
    try:
        result = refresh_preloaded_curves()
    except Exception as exc:
        return dbc.Alert(
            f"Curve refresh failed at the unified DAO boundary: {exc}",
            color="danger",
        )
    if result.status == "COMPLETED":
        return dbc.Alert(
            f"Governed curve refresh completed; {result.records_updated} "
            "records were updated.",
            color="success",
        )
    detail = result.message or "No additional detail was supplied."
    return dbc.Alert(
        f"Governed curve refresh {result.status.lower()}: {detail}",
        color="warning" if result.status in {"UNSUPPORTED", "PARTIAL"} else "danger",
    )


@app.callback(
    Output("monitor-fetch-status", "children", allow_duplicate=True),
    Input("monitor-purge-btn", "n_clicks"),
    prevent_initial_call=True,
)
def purge_local_cache(n_clicks):
    if not n_clicks:
        return dash.no_update
    result = purge_curve_cache()
    return dbc.Alert(result["message"], color="success" if result["cleared"] else "info")


@app.callback(
    [
        Output("monitor-selection-status", "children", allow_duplicate=True),
        Output("monitor-apply-btn", "disabled"),
    ],
    Input("monitor-datatable", "selectedRows"),
    State("monitor-datatable", "rowData"),
    prevent_initial_call=True,
)
def update_selection_state(selected_rows, data):
    """Explain staged changes without persisting them on every checkbox click."""
    selected = _selected_curve_ids(selected_rows, data)
    current = {
        row["id"] for row in (data or []) if row.get("id") and row.get("preload")
    }
    changed = selected.symmetric_difference(current)
    if changed:
        return (
            f"{len(selected)} selected · {len(changed)} changes staged. "
            "Click Apply preload changes to save.",
            False,
        )
    return f"{len(selected)} selected · No unsaved preload changes.", True


@app.callback(
    [
        Output("monitor-selection-status", "children"),
        Output("monitor-load-trigger", "data"),
    ],
    Input("monitor-apply-btn", "n_clicks"),
    [
        State("monitor-datatable", "selectedRows"),
        State("monitor-datatable", "rowData"),
    ],
    prevent_initial_call=True,
)
def apply_preload_changes(n_clicks, selected_rows, data):
    """Persist the current table selection only after explicit confirmation."""
    if not n_clicks or not data:
        return dash.no_update, dash.no_update
    selected = _selected_curve_ids(selected_rows, data)
    changed = 0
    for row in data:
        curve_key = row["curve_key"]
        desired = curve_key in selected
        if desired != bool(row.get("preload", False)):
            toggle_preload(curve_key, desired)
            changed += 1
    if not changed:
        return "No preload changes to apply.", dash.no_update
    return (
        dbc.Alert(
            f"Applied preload settings for {changed} curve{'s' if changed != 1 else ''}.",
            color="success",
        ),
        n_clicks,
    )


def _selected_curve_ids(selected_rows, data) -> set[str]:
    """Translate AG Grid selectedRows dicts (or legacy integer indices) into curve keys."""
    rows = data or []
    out: set[str] = set()
    for item in (selected_rows or []):
        if isinstance(item, dict):
            cid = item.get("id") or item.get("curve_key")
            if cid:
                out.add(str(cid))
        elif isinstance(item, int) and 0 <= item < len(rows):
            cid = rows[item].get("id") or rows[item].get("curve_key")
            if cid:
                out.add(str(cid))
    return out
@app.callback(
    Output("monitor-fetch-status", "children", allow_duplicate=True),
    [
        Input("monitor-fetch-btn", "n_clicks"),
        Input("monitor-refresh-selected-btn", "n_clicks")
    ],
    [
        State("monitor-datatable", "selectedRows"),
        State("monitor-datatable", "rowData")
    ],
    prevent_initial_call=True,
)
def handle_refresh(fetch_clicks, selected_clicks, selected_rows, data):
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update
    
    triggered_id = ctx.triggered[0]['prop_id'].split('.')[0]
    
    try:
        from src.analytics.curves.curve_cache_manager import refresh_preloaded_curves, refresh_selected_curves
        
        if triggered_id == "monitor-fetch-btn":
            result = refresh_preloaded_curves()
        elif triggered_id == "monitor-refresh-selected-btn":
            curve_ids = sorted(_selected_curve_ids(selected_rows, data))
            if not curve_ids:
                return dbc.Alert("No curves selected.", color="warning")
            result = refresh_selected_curves(tuple(curve_ids))
        else:
            return dash.no_update
            
        if result.status == "COMPLETED":
            return dbc.Alert(
                f"Governed curve refresh completed; {result.records_updated} "
                "records were updated.",
                color="success",
            )
        detail = result.message or "No additional detail was supplied."
        return dbc.Alert(
            f"Governed curve refresh {result.status.lower()}: {detail}",
            color="warning" if result.status in {"UNSUPPORTED", "PARTIAL"} else "danger",
        )
    except Exception as exc:
        return dbc.Alert(
            f"Curve refresh failed at the unified DAO boundary: {exc}",
            color="danger",
        )
