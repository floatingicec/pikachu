from dash import html, dcc, dash_table, Input, Output, State, callback
try:
    from dash_extensions.enrich import ServersideOutput
except ImportError:
    ServersideOutput = Output


import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from src.dash_app.app import app
from src.data import dao
from src.dashboard.engines.data_analysis_engine import DataAnalysisEngine

engine = DataAnalysisEngine()

SAMPLE_MODES = [
    {"label": "Database (via DataHub)", "value": "db"},
    {"label": "Upload CSV", "value": "csv"},
]

ANALYSIS_MODES = [
    "Risk Scoring (VAR)",
    "Historical Event Analysis",
    "Momentum Analysis",
    "Stress Test",
    "JPY Intervention Detector",
]


def layout():
    return html.Div([
        DA_STORE,
        html.H3("Data Analysis"),
        html.P("Research workbench powered by the DataHub (DAO) layer.", className="text-muted"),
        html.Hr(),

        dbc.Row([
            dbc.Col([
                html.Label("Data Source"),
                dcc.Dropdown(id="da-source", options=SAMPLE_MODES, value="db", className="text-light"),
            ], md=4),
            dbc.Col([
                html.Label("Database"),
                dcc.Dropdown(id="da-database", className="text-light"),
            ], md=3),
            dbc.Col([
                html.Label("Table"),
                dcc.Dropdown(id="da-table", className="text-light"),
            ], md=3),
            dbc.Col([
                html.Label("Row Limit"),
                dbc.Input(id="da-limit", type="number", value=2000, min=100, max=50000, step=100),
            ], md=2),
        ], className="mb-3"),
        html.Div(id="da-database-catalog-status"),
        html.Div(id="da-table-catalog-status"),

        dbc.Row([
            dbc.Col([
                html.Div(id="da-load-ui", className="mb-2"),
                dbc.Button("Load Data", id="da-load-btn", color="primary"),
            ]),
        ], className="mb-3"),

        html.Div(id="da-status"),

        dcc.Loading(html.Div(id="da-data-preview", className="mb-4")),

        html.Hr(),
        html.H4("Analysis Tools"),
        dcc.Dropdown(
            id="da-analysis-type",
            options=[{"label": m, "value": m} for m in ANALYSIS_MODES],
            value="Risk Scoring (VAR)",
            className="text-light mb-3",
        ),

        html.Div(id="da-analysis-controls"),
        html.Div(id="da-analysis-results"),
    ])


@callback(
    Output("da-database", "options"),
    Output("da-database", "value"),
    Output("da-database-catalog-status", "children"),
    Input("da-source", "value"),
)
def populate_databases(source):
    if source != "db":
        return [], None, html.Div()
    try:
        dbs = dao.admin.databases().require_usable()
    except Exception:
        return (
            [_unavailable_option("Database catalog unavailable")],
            None,
            dbc.Alert(
                "Database catalog unavailable from the unified DAO. "
                "Database-backed analysis is blocked; review Data Hub warnings.",
                color="danger",
            ),
        )
    opts = [{"label": db, "value": db} for db in dbs]
    if not opts:
        return [], None, dbc.Alert(
            "The unified DAO returned an empty database catalog. "
            "Database-backed analysis is blocked.",
            color="warning",
        )
    return opts, opts[0]["value"], html.Div()


@callback(
    Output("da-table", "options"),
    Output("da-table", "value"),
    Output("da-table-catalog-status", "children"),
    Input("da-database", "value"),
)
def populate_tables(db_name):
    if not db_name:
        return [], None, html.Div()
    try:
        tables = dao.admin.tables(db_name).require_usable()
    except Exception:
        return (
            [_unavailable_option("Table catalog unavailable")],
            None,
            dbc.Alert(
                f"Table catalog unavailable for {db_name} from the unified DAO. "
                "Database-backed analysis is blocked.",
                color="danger",
            ),
        )
    opts = [{"label": t, "value": t} for t in tables]
    if not opts:
        return [], None, dbc.Alert(
            f"The unified DAO returned no tables for {db_name}. "
            "Database-backed analysis is blocked.",
            color="warning",
        )
    return opts, opts[0]["value"], html.Div()


def _unavailable_option(label):
    return {
        "label": f"{label} — review Data Hub warnings",
        "value": "__unavailable__",
        "disabled": True,
    }


@callback(
    Output("da-load-ui", "children"),
    Input("da-source", "value"),
)
def render_load_ui(source):
    if source == "csv":
        return dcc.Upload(
            id="da-csv-upload",
            children=html.Div(["Drag & Drop or ", html.A("Select CSV")]),
            style={"width": "100%", "height": "60px", "lineHeight": "60px",
                   "borderWidth": "1px", "borderStyle": "dashed",
                   "borderRadius": "5px", "textAlign": "center"},
        )
    return html.Div()


DA_STORE = dcc.Store(id="da-data-store")


@callback(
    Output("da-data-store", "data"),
    Output("da-status", "children"),
    Input("da-load-btn", "n_clicks"),
    State("da-source", "value"),
    State("da-database", "value"),
    State("da-table", "value"),
    State("da-limit", "value"),
    prevent_initial_call=False,
)
def load_data(n_clicks, source, db_name, table_name, limit):
    if source == "db":
        if not db_name or not table_name:
            return None, dbc.Alert("Select a database and table.", color="warning")
        try:
            df = dao.admin.browse(
                database=db_name,
                table=table_name,
                limit=limit or 2000,
            ).require_usable()
        except Exception as e:
            return None, dbc.Alert(f"Database query failed or data unavailable: {e}", color="danger")
        if df.empty:
            return None, dbc.Alert("No data returned from DataHub.", color="warning")
        msg = dbc.Alert(f"Loaded {len(df)} rows from {db_name}.{table_name} via DataHub.", color="success")
    else:
        return None, dbc.Alert("Upload a CSV file first.", color="warning")

    return df.to_dict("records"), msg


@callback(
    Output("da-data-preview", "children"),
    Input("da-data-store", "data"),
)
def show_preview(store_data):
    if store_data is None:
        return html.Div()
    if isinstance(store_data, list):
        if len(store_data) == 0:
            return html.Div()
        df = pd.DataFrame(store_data)
    elif isinstance(store_data, pd.DataFrame):
        if store_data.empty:
            return html.Div()
        df = store_data
    else:
        return html.Div()
    if df.empty:
        return html.Div()
    return html.Div([
        html.H5(f"Data Preview ({len(df)} rows)"),
        dash_table.DataTable(
            data=df.head(50).to_dict("records"),
            columns=[{"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}}
                     if df[i].dtype in ["float64", "float32"] else {"name": i, "id": i}
                     for i in df.columns],
            page_size=10,
            style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
            style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left"},
            style_table={"overflowX": "auto"},
        ),
    ])


@callback(
    Output("da-analysis-controls", "children"),
    Input("da-analysis-type", "value"),
)
def render_analysis_controls(analysis_type):
    def visibility(mode):
        return {"display": "block" if analysis_type == mode else "none"}

    return html.Div([
        html.Div([
            html.H5("VAR Risk Scoring"),
            dbc.Row([
                dbc.Col([
                    html.Label("Lookback Periods (days)"),
                    dcc.Dropdown(
                        id="da-var-periods",
                        options=[{"label": f"{p}d", "value": p} for p in [1, 5, 10, 20, 60]],
                        value=[5, 20],
                        multi=True,
                        className="text-light",
                    ),
                ], md=4),
                dbc.Col([
                    html.Label("Confidence Level"),
                    dcc.Slider(id="da-var-confidence", min=0.90, max=0.99, value=0.95, step=0.01,
                               marks={0.90: "90%", 0.95: "95%", 0.99: "99%"}),
                ], md=4),
                dbc.Col([
                    html.Label(" "),
                    dbc.Button("Calculate Risk Scores", id="da-var-btn", color="primary", className="w-100 mt-4"),
                ], md=4),
            ]),
        ], style=visibility("Risk Scoring (VAR)")),
        html.Div([
            html.H5("Historical Event Analysis"),
            dbc.Row([
                dbc.Col([
                    html.Label("Event Dates (YYYY-MM-DD, comma separated)"),
                    dbc.Input(id="da-event-dates", value="2023-06-01, 2023-09-01, 2023-12-01"),
                ], md=4),
                dbc.Col([
                    html.Label("Period Window"),
                    dbc.Input(id="da-event-period", value="[-3,-1,0,1,3,5,10]"),
                ], md=3),
                dbc.Col([
                    html.Label("Mode"),
                    dcc.Dropdown(id="da-event-mode", options=[
                        {"label": m, "value": m} for m in ["A", "M", "C", "SD"]
                    ], value="A", className="text-light"),
                ], md=2),
                dbc.Col([
                    html.Label(" "),
                    dbc.Button("Run Analysis", id="da-event-btn", color="primary", className="w-100 mt-4"),
                ], md=3),
            ]),
        ], style=visibility("Historical Event Analysis")),
        html.Div([
            html.H5("Momentum Analysis"),
            dbc.Row([
                dbc.Col([
                    html.Label("Lookback"),
                    dbc.Input(id="da-mom-lb", type="number", value=2500, min=500, max=5000, step=100),
                ], md=3),
                dbc.Col([
                    html.Label("Z-Lookback"),
                    dbc.Input(id="da-mom-zlb", type="number", value=252, min=50, max=500, step=1),
                ], md=3),
                dbc.Col([
                    html.Label("Average Type"),
                    dcc.Dropdown(id="da-mom-avg", options=[
                        {"label": "Simple (S)", "value": "S"},
                        {"label": "Exponential (E)", "value": "E"},
                    ], value="S", className="text-light"),
                ], md=2),
                dbc.Col([
                    html.Label(" "),
                    dbc.Button("Calculate Momentum", id="da-mom-btn", color="primary", className="w-100 mt-4"),
                ], md=4),
            ]),
                ], style=visibility("Momentum Analysis")),
        html.Div([
            html.H5("JPY Intervention Detector"),
            html.P("Identify times when JPY intervention probably happened (Volume Z-Score, Price Move, Momentum Surge).", className="text-muted"),
            dbc.Row([
                dbc.Col([
                    html.Label("Volume Z-Score Threshold"),
                    dcc.Input(id="da-jpy-vol-z", type="number", value=2.0, className="form-control mb-2"),
                ], md=4),
                dbc.Col([
                    html.Label("Price Change % (e.g., -1.5)"),
                    dcc.Input(id="da-jpy-px-pct", type="number", value=-1.5, className="form-control mb-2"),
                ], md=4),
                dbc.Col([
                    html.Label(" "),
                    dbc.Button("Detect Interventions", id="da-jpy-btn", color="danger", className="w-100 mt-4"),
                ], md=4),
            ]),
        ], style=visibility("JPY Intervention Detector")),
        html.Div([
            html.H5("Stress Test"),
            dbc.Row([
                dbc.Col([
                    html.Label("Shock Percentages (comma separated)"),
                    dbc.Input(id="da-stress-shocks", value="-5, -10, -15, -20, -25"),
                ], md=4),
                dbc.Col([
                    html.Label(" "),
                    dbc.Button("Run Stress Test", id="da-stress-btn", color="primary", className="w-100 mt-4"),
                ], md=3),
            ]),
        ], style=visibility("Stress Test")),
    ])


@callback(
    Output("da-analysis-results", "children"),
    Input("da-var-btn", "n_clicks"),
    Input("da-event-btn", "n_clicks"),
    Input("da-mom-btn", "n_clicks"),
    Input("da-stress-btn", "n_clicks"),
    Input("da-jpy-btn", "n_clicks"),
    State("da-data-store", "data"),
    State("da-var-periods", "value"),
    State("da-var-confidence", "value"),
    State("da-event-dates", "value"),
    State("da-event-period", "value"),
    State("da-event-mode", "value"),
    State("da-mom-lb", "value"),
    State("da-mom-zlb", "value"),
    State("da-mom-avg", "value"),
    State("da-stress-shocks", "value"),
    State("da-jpy-vol-z", "value"),
    State("da-jpy-px-pct", "value"),
    prevent_initial_call=False,
)
def run_analysis(var_clicks, event_clicks, mom_clicks, stress_clicks, jpy_clicks,
                 store_data, var_periods, var_confidence,
                 event_dates, event_period, event_mode,
                 mom_lb, mom_zlb, mom_avg, stress_shocks,
                 jpy_vol_z, jpy_px_pct):
    from dash import ctx
    if store_data is None:
        return dbc.Alert("Load data first before running analysis.", color="warning")
    if isinstance(store_data, list):
        if len(store_data) == 0:
            return dbc.Alert("Load data first before running analysis.", color="warning")
        df = pd.DataFrame(store_data)
    elif isinstance(store_data, pd.DataFrame):
        if store_data.empty:
            return dbc.Alert("Load data first before running analysis.", color="warning")
        df = store_data
    else:
        return dbc.Alert("Load data first before running analysis.", color="warning")
    try:
        trigger = ctx.triggered_id
    except Exception:
        trigger = "da-var-btn"

    try:
        if trigger == "da-var-btn":
            periods = periods or [5, 20]
            confidence = confidence or 0.95
            result = engine.run_risk_scoring(df, periods, confidence)
            fig = go.Figure()
            if not result.empty:
                for col in result.columns:
                    fig.add_trace(go.Bar(name=col, x=result.index, y=result[col]))
                fig.update_layout(title="VAR / CVAR by Period", barmode="group",
                                  template="plotly_dark", height=350,
                                  plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
            return html.Div([
                dbc.Alert("Risk scoring complete.", color="success"),
                dash_table.DataTable(
                    data=result.reset_index().to_dict("records"),
                    columns=[{"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}}
                             if result[i].dtype in ["float64", "float32"] else {"name": i, "id": i}
                             for i in result.reset_index().columns],
                    style_header={"backgroundColor": "#222222", "color": "white"},
                    style_cell={"backgroundColor": "#111111", "color": "white"},
                ),
                dcc.Graph(figure=fig),
            ])

        elif trigger == "da-event-btn":
            import ast
            dates = [d.strip() for d in (event_dates or "").split(",") if d.strip()]
            period = ast.literal_eval(event_period or "[-3,-1,0,1,3,5,10]")
            mode = event_mode or "A"
            if not dates:
                return dbc.Alert("Enter at least one event date.", color="warning")
            result = engine.run_historical_event_analysis(df, dates, period, mode)
            return html.Div([
                dbc.Alert("Event analysis complete.", color="success"),
                dash_table.DataTable(
                    data=result.reset_index().to_dict("records"),
                    columns=[{"name": i, "id": i} for i in result.reset_index().columns],
                    style_header={"backgroundColor": "#222222", "color": "white"},
                    style_cell={"backgroundColor": "#111111", "color": "white"},
                ),
            ])

        elif trigger == "da-mom-btn":
            lb = int(mom_lb or 2500)
            zlb = int(mom_zlb or 252)
            avg = mom_avg or "S"
            result = engine.run_momentum_analysis(df, lb, zlb, avg)
            fig = go.Figure()
            if result is not None and not result.empty:
                for col in result.columns[:5]:
                    fig.add_trace(go.Scatter(x=result.index, y=result[col], mode="lines", name=col))
                fig.update_layout(title="Momentum Signals", template="plotly_dark", height=350,
                                  plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
            return html.Div([
                dbc.Alert("Momentum analysis complete.", color="success"),
                dash_table.DataTable(
                    data=result.tail(20).reset_index().to_dict("records"),
                    columns=[{"name": i, "id": i} for i in result.reset_index().columns],
                    style_header={"backgroundColor": "#222222", "color": "white"},
                    style_cell={"backgroundColor": "#111111", "color": "white"},
                ),
                dcc.Graph(figure=fig),
            ])

        elif trigger == "da-stress-btn":
            shocks = [float(s.strip()) for s in (stress_shocks or "-5,-10,-15,-20,-25").split(",")]
            result = engine.run_stress_test(df, shocks)
            fig = go.Figure()
            if not result.empty:
                colors = ["red" if x < 0 else "green" for x in result["shock_pct"]]
                fig.add_trace(go.Bar(x=result["shock_pct"], y=result["loss_amount"],
                                     marker_color=colors))
                fig.update_layout(title="Stress Test Results", xaxis_title="Shock %",
                                  yaxis_title="Loss Amount", template="plotly_dark", height=350,
                                  plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
            return html.Div([
                dbc.Alert("Stress test complete.", color="success"),
                dash_table.DataTable(
                    data=result.to_dict("records"),
                    columns=[{"name": i, "id": i} for i in result.columns],
                    style_header={"backgroundColor": "#222222", "color": "white"},
                    style_cell={"backgroundColor": "#111111", "color": "white"},
                ),
                dcc.Graph(figure=fig),
            ])
    except Exception as e:
        import traceback
        return dbc.Alert(f"Analysis failed: {e}\n{traceback.format_exc()}", color="danger")

    return html.Div()

