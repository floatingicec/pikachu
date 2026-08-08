import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from datetime import date, timedelta
from src.dashboard.engines.bond_pricing_engine import BondPricingEngine
from src.data import dao


def _load_issuance_calendar(*, data_access=None):
    data_access = data_access or dao
    return data_access.datasets.load(
        "bonds.issuance.calendar",
        filters={"limit": 500},
    ).require_usable()


def _load_issuance_volume(days=365, *, data_access=None):
    data_access = data_access or dao
    limit = max(1, min(10_000, int(days)))
    return data_access.datasets.load(
        "bonds.issuance.volume",
        filters={"limit": limit},
    ).require_usable()

def layout():
    return dbc.Container([
        html.H2("📄 Bond Issuance & Pricing", className="mb-4 text-primary"),
        html.P("Global government and corporate bond issuance schedules, historical volume, and fixed-rate bond pricing.", className="lead text-muted"),
        
        dbc.Tabs([
            dbc.Tab(label="Issuance & Calendar", tab_id="bond-issuance-tab", children=[
                html.Div([
                    dbc.Row([
                        dbc.Col([
                            dbc.Button("Load Canonical Issuance Calendar", id="bond-calendar-btn", color="primary")
                        ], width=4),
                        dbc.Col([
                            dbc.Button("Load Canonical Historical Volume", id="bond-volume-btn", color="secondary")
                        ], width=4)
                    ], className="mb-4 mt-4"),
                    
                    dcc.Loading(html.Div(id="bond-calendar-div", className="mb-4")),
                    dcc.Loading(html.Div(id="bond-volume-div"))
                ])
            ]),
            dbc.Tab(label="Bond Pricing Calculator", tab_id="bond-pricing-tab", children=[
                html.Div([
                    dbc.Card([
                        dbc.CardBody([
                            dbc.Row([
                                dbc.Col([
                                    html.Label("Face Value"),
                                    dcc.Input(id="bp-face", type="number", value=100.0, step=1, className="form-control")
                                ], width=3),
                                dbc.Col([
                                    html.Label("Coupon Rate (%)"),
                                    dcc.Input(id="bp-coupon", type="number", value=3.5, step=0.01, className="form-control")
                                ], width=3),
                                dbc.Col([
                                    html.Label("Yield to Maturity (%)"),
                                    dcc.Input(id="bp-ytm", type="number", value=4.0, step=0.01, className="form-control")
                                ], width=3),
                                dbc.Col([
                                    html.Label("Coupon Frequency"),
                                    dcc.Dropdown(
                                        id="bp-freq",
                                        options=[
                                            {"label": "Annual", "value": "annual"},
                                            {"label": "Semi-Annual", "value": "semiannual"},
                                            {"label": "Quarterly", "value": "quarterly"},
                                            {"label": "Monthly", "value": "monthly"}
                                        ],
                                        value="semiannual"
                                    )
                                ], width=3)
                            ], className="mb-3"),
                            dbc.Row([
                                dbc.Col([
                                    html.Label("Issue Date"),
                                    dcc.DatePickerSingle(
                                        id='bp-issue',
                                        date=date.today() - timedelta(days=365*5),
                                        display_format='YYYY-MM-DD',
                                        className="d-block"
                                    )
                                ], width=3),
                                dbc.Col([
                                    html.Label("Maturity Date"),
                                    dcc.DatePickerSingle(
                                        id='bp-maturity',
                                        date=date.today() + timedelta(days=365*5),
                                        display_format='YYYY-MM-DD',
                                        className="d-block"
                                    )
                                ], width=3),
                                dbc.Col([
                                    html.Label("Settlement Date"),
                                    dcc.DatePickerSingle(
                                        id='bp-settle',
                                        date=date.today(),
                                        display_format='YYYY-MM-DD',
                                        className="d-block"
                                    )
                                ], width=3),
                            ]),
                            dbc.Row([
                                dbc.Col([
                                    dbc.Button("Calculate Price", id="bp-calc-btn", color="primary", className="mt-4")
                                ], width=12)
                            ])
                        ])
                    ], className="mt-4 bg-dark border-secondary"),
                    dcc.Loading(html.Div(id="bp-output", className="mt-4"))
                ])
            ])
        ], active_tab="bond-issuance-tab")
    ], fluid=True, className="mt-4")


@callback(
    Output("bond-calendar-div", "children"),
    Input("bond-calendar-btn", "n_clicks")
)
def fetch_calendar(cal_clicks):
    from dash import ctx
    trigger = ctx.triggered_id
        
    if trigger == "bond-calendar-btn":
        try:
            df = _load_issuance_calendar()
            if df is None or df.empty:
                return dbc.Alert(
                    "Canonical issuance calendar is empty.",
                    color="warning",
                )
            
            table = dash_table.DataTable(
                data=df.to_dict('records'),
                columns=[{"name": str(i), "id": str(i)} for i in df.columns],
                style_table={'overflowX': 'auto', 'maxHeight': '500px', 'overflowY': 'auto'},
                style_cell={'textAlign': 'left'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
                style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
                sort_action="native",
                filter_action="native"
            )
            return html.Div([
                html.H4("Upcoming Bond Issuance"),
                dbc.Alert(
                    "Data Source: Unified DAO / bonds.issuance.calendar",
                    color="info",
                ),
                table
            ])
        except Exception as e:
            return dbc.Alert(
                f"Issuance calendar is blocked: {e}. "
                "No direct-provider or synthetic calendar was substituted.",
                color="danger",
            )
            
    return html.Div()

@callback(
    Output("bond-volume-div", "children"),
    Input("bond-volume-btn", "n_clicks"),
    prevent_initial_call=False
)
def fetch_volume(vol_clicks):
    try:
        df = _load_issuance_volume(365)
        if df is None or df.empty:
            return dbc.Alert(
                "Canonical issuance-volume history is empty.",
                color="warning",
            )
        
        date_columns = [
            column
            for column in df.columns
            if "date" in str(column).lower() or "time" in str(column).lower()
        ]
        x_values = (
            pd.to_datetime(df[date_columns[0]], errors="coerce")
            if date_columns
            else df.index
        )
        numeric_columns = [
            column
            for column in df.columns
            if column not in date_columns
            and pd.api.types.is_numeric_dtype(df[column])
        ]
        if not numeric_columns:
            return dbc.Alert(
                "Canonical issuance-volume history has no numeric volume fields.",
                color="warning",
            )
        fig = go.Figure()
        for col in numeric_columns:
            fig.add_trace(go.Bar(x=x_values, y=df[col], name=col))
            
        fig.update_layout(title="Historical Bond Issuance Volume", barmode='stack', height=450, template="plotly_dark")
        return html.Div(
            [
                dbc.Alert(
                    "Data Source: Unified DAO / bonds.issuance.volume",
                    color="info",
                ),
                dcc.Graph(figure=fig),
            ]
        )
    except Exception as e:
        return dbc.Alert(
            f"Issuance-volume history is blocked: {e}. "
            "No direct-provider or synthetic history was substituted.",
            color="danger",
        )

@callback(
    Output("bp-output", "children"),
    Input("bp-calc-btn", "n_clicks"),
    State("bp-face", "value"),
    State("bp-coupon", "value"),
    State("bp-ytm", "value"),
    State("bp-freq", "value"),
    State("bp-issue", "date"),
    State("bp-maturity", "date"),
    State("bp-settle", "date"),
    prevent_initial_call=False
)
def calculate_bond_price(n_clicks, face, coupon, ytm, freq, issue, maturity, settle):
    if not all([face, coupon is not None, ytm is not None, freq, issue, maturity, settle]):
        return dbc.Alert("Please fill in all pricing fields.", color="warning")
        
    try:
        engine = BondPricingEngine()
        
        engine.set_data('face_value', face)
        engine.set_data('coupon_rate', coupon / 100.0)  # Convert % to decimal
        engine.set_data('yield_to_maturity', ytm / 100.0) # Convert % to decimal
        engine.set_data('coupon_frequency', freq)
        engine.set_data('issue_date', issue)
        engine.set_data('maturity_date', maturity)
        engine.set_data('settlement_date', settle)
        
        results = engine.price()
        
        return dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("Clean Price"),
                    dbc.CardBody(html.H3(f"{results.get('clean_price', 0):.4f}"))
                ], color="primary", inverse=True)
            ], width=3),
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("Dirty Price"),
                    dbc.CardBody(html.H3(f"{results.get('dirty_price', 0):.4f}"))
                ], color="info", inverse=True)
            ], width=3),
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("Accrued Interest"),
                    dbc.CardBody(html.H3(f"{results.get('accrued_amount', 0):.4f}"))
                ], color="success", inverse=True)
            ], width=3),
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader("DV01"),
                    dbc.CardBody(html.H3(f"{results.get('dv01', 0):.4f}"))
                ], color="warning", inverse=True)
            ], width=3)
        ])
        
    except Exception as e:
        import traceback
        return dbc.Alert([
            html.H5("Error calculating bond price"),
            html.Pre(traceback.format_exc())
        ], color="danger")

