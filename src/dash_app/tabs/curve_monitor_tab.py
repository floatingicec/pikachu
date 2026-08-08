import dash
from dash import dcc, dash_table, html
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
from datetime import date
import pandas as pd

from src.dash_app.app import app
from src.dashboard.curve_cache_manager import (
    get_monitor_data,
    refresh_preloaded_curves,
    toggle_preload,
)


layout = html.Div(
    [
        html.P(
            "Curve Cache Monitor",
            className="pika-section",
            style={
                "fontSize": "1.5rem",
                "fontWeight": "bold",
                "color": "cyan",
                "marginTop": "20px",
            },
        ),
        html.P(
            "Monitor canonical curve snapshots. Configuration changes and "
            "refreshes are routed through governed boundaries.",
            className="text-muted",
        ),
        dbc.Row(
            [
                dbc.Col(
                    [
                        dbc.Button(
                            "Refresh Preloaded Curves",
                            id="monitor-fetch-btn",
                            color="primary",
                        )
                    ],
                    width=3,
                )
            ],
            className="mb-4 mt-3",
        ),
        html.Div(id="monitor-fetch-status"),
        dcc.Store(id="monitor-fetch-trigger"),
        dcc.Store(id="monitor-load-trigger", data=True),
        html.Div(
            id="monitor-summary",
            className="mb-3",
            style={"fontSize": "1.1rem"},
        ),
        html.H4("Curve Status", className="mt-4 mb-3"),
        dash_table.DataTable(
            id="monitor-datatable",
            columns=[
                {"name": "Curve", "id": "curve_key", "editable": False},
                {"name": "CCY", "id": "currency", "editable": False},
                {"name": "Type", "id": "type", "editable": False},
                {"name": "Days Cached", "id": "days_cached", "editable": False},
                {
                    "name": "Latest Snapshot",
                    "id": "max_date_str",
                    "editable": False,
                },
                {"name": "Status", "id": "status", "editable": False},
            ],
            data=[],
            style_header={
                "backgroundColor": "#1A1B1E",
                "color": "#C1C2C5",
                "fontWeight": "bold",
                "border": "1px solid #2C2E33",
            },
            style_cell={
                "backgroundColor": "#25262B",
                "color": "#C1C2C5",
                "textAlign": "left",
                "border": "1px solid #2C2E33",
                "padding": "10px",
            },
            style_data_conditional=[
                {"if": {"row_index": "odd"}, "backgroundColor": "#1A1B1E"}
            ],
            page_size=20,
            filter_action="native",
            sort_action="native",
            row_selectable="multi",
        ),
    ]
)


@app.callback(
    [
        Output("monitor-summary", "children"),
        Output("monitor-datatable", "data"),
        Output("monitor-datatable", "selected_row_ids"),
    ],
    [
        Input("monitor-load-trigger", "data"),
        Input("monitor-fetch-status", "children"),
    ],
)
def load_monitor_data(_load_trigger, _fetch_status):
    try:
        frame = get_monitor_data()
    except Exception as exc:
        warning = dbc.Alert(
            "Curve status is unavailable from the unified DAO. "
            f"No cache state was inferred: {exc}",
            color="warning",
        )
        return warning, [], []
    if frame.empty:
        warning = dbc.Alert(
            "The unified DAO returned no registered curve status rows.",
            color="warning",
        )
        return warning, [], []

    total = len(frame)
    preloaded = int(frame["preload"].sum())
    with_bbg = int(frame["has_bbg_ticker"].sum())
    up_to_date = int(frame["up_to_date"].sum())
    summary = dcc.Markdown(
        f"**{total}** curves tracked · **{preloaded}** preloaded · "
        f"**{with_bbg}** have provider identifiers · **{up_to_date}** "
        "up to date with today's data"
    )

    display = frame[
        [
            "curve_key",
            "currency",
            "type",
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
    table_data = display[
        [
            "curve_key",
            "currency",
            "type",
            "preload",
            "days_cached",
            "max_date_str",
            "status",
        ]
    ].to_dict("records")
    for row in table_data:
        row["id"] = row["curve_key"]
    selected_ids = display.loc[display["preload"], "curve_key"].tolist()
    return summary, table_data, selected_ids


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
    Output("monitor-fetch-status", "children"),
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
        color="warning" if result.status == "UNSUPPORTED" else "danger",
    )


@app.callback(
    Output("monitor-summary", "className"),
    Input("monitor-datatable", "selected_row_ids"),
    State("monitor-datatable", "data"),
    prevent_initial_call='initial_duplicate',
)
def handle_table_edits(selected_ids, data):
    if data is None or selected_ids is None:
        return dash.no_update
    for row in data:
        curve_key = row["curve_key"]
        is_selected = curve_key in selected_ids
        was_preloaded = bool(row.get("preload", False))
        if is_selected != was_preloaded:
            toggle_preload(curve_key, is_selected)
            row["preload"] = is_selected
    return "mb-3"
