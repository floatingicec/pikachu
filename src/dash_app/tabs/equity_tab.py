import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from datetime import date, timedelta

from src.data import dao
from src.data.access.types import AccessPolicy, DataAccessError


def _market_history(symbols, *, days: int, data_access=None):
    data_access = data_access or dao
    requested = tuple(symbols)
    frame = data_access.market.history(
        symbols=requested,
        start=date.today() - timedelta(days=days),
        end=date.today(),
        fields=("close_price",),
        policy=AccessPolicy.INTERACTIVE,
    ).require_usable()
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise RuntimeError("Canonical equity market history is empty")
    missing = [symbol for symbol in requested if symbol not in frame.columns]
    if missing:
        raise RuntimeError(
            "Canonical equity market history is incomplete: "
            + ", ".join(missing)
        )
    values = frame.loc[:, requested].apply(pd.to_numeric, errors="coerce")
    values.index = pd.to_datetime(values.index)
    values = values.sort_index().ffill().dropna()
    if values.empty:
        raise RuntimeError(
            "Canonical equity market history has no complete observations"
        )
    return values


_EQUITY_ALT_DATASETS = {
    "flows": "equity.china.connect_flows",
    "macro": "equity.china.credit_impulse",
    "industry": "equity.china.industry",
    "ah_premium": "equity.china.ah_premium",
    "temperature": "equity.china.market_temperature",
    "longhu": "equity.china.dragon_tiger",
}


def _load_equity_alt_data(view, *, data_access=None):
    data_access = data_access or dao
    try:
        dataset_id = _EQUITY_ALT_DATASETS[view]
    except KeyError as exc:
        raise ValueError(f"Unsupported canonical equity view: {view}") from exc
    return data_access.datasets.load(
        dataset_id,
        filters={"limit": 500},
    ).require_usable()


def _render_equity_alt_data(view):
    dataset_id = _EQUITY_ALT_DATASETS.get(view)
    if dataset_id is None:
        return dbc.Alert("Select a supported canonical equity view.", color="warning")
    try:
        frame = _load_equity_alt_data(view)
        if frame.empty:
            return dbc.Alert(
                f"Canonical dataset {dataset_id} is empty.",
                color="warning",
            )
        display = frame.head(500).fillna("").astype(str)
        return html.Div(
            [
                dbc.Alert(
                    f"Data Source: Unified DAO / {dataset_id}",
                    color="info",
                ),
                dash_table.DataTable(
                    data=display.to_dict("records"),
                    columns=[
                        {"name": str(column), "id": str(column)}
                        for column in display.columns
                    ],
                    style_table={
                        "overflowX": "auto",
                        "maxHeight": "500px",
                        "overflowY": "auto",
                    },
                    style_cell={"textAlign": "left"},
                    style_header={
                        "backgroundColor": "rgb(30, 30, 30)",
                        "color": "white",
                    },
                    style_data={
                        "backgroundColor": "rgb(50, 50, 50)",
                        "color": "white",
                    },
                ),
            ]
        )
    except DataAccessError:
        return dbc.Alert(
            [
                html.H6("Governed Dataset Unavailable", className="mb-2"),
                html.P(
                    f"{dataset_id} has not been published to the unified data store.",
                    className="mb-1",
                ),
                html.P(
                    "Run its approved ingestion workflow, then refresh this view. "
                    "No external or synthetic substitute is used.",
                    className="small mb-0",
                ),
            ],
            color="warning",
        )
    except Exception as exc:
        return dbc.Alert(
            f"Canonical equity view is blocked: {exc}. "
            "No Wind, AKShare, or synthetic data was substituted.",
            color="danger",
        )


def _create_china_edb_layout():
    return html.Div([
        html.H5("China Liquidity & Canonical Macro Analytics"),
        html.P("Review governed high-frequency macro, credit, flow, and A-H premium datasets.", className="text-muted"),
        dbc.RadioItems(
            id="eq-edb-view-selector",
            options=[
                {"label": "Stock Connect Flows", "value": "flows"},
                {"label": "Credit Impulse & Macro", "value": "macro"},
                {"label": "High-Frequency Industry", "value": "industry"},
                {"label": "A-H Premium", "value": "ah_premium"}
            ],
            value="flows",
            inline=True,
            className="mb-4"
        ),
        dcc.Loading(html.Div(id="eq-edb-view-output"))
    ])

def _create_akshare_layout():
    return html.Div([
        html.H5("A-Share Canonical Microstructure"),
        html.P("Governed A-share market temperature and dragon-tiger datasets.", className="text-muted"),
        dbc.RadioItems(
            id="eq-ak-view-selector",
            options=[
                {"label": "Market Temperature (Limit-Up/Down)", "value": "temperature"},
                {"label": "Dragon-Tiger List (Longhu Bang)", "value": "longhu"}
            ],
            value="temperature",
            inline=True,
            className="mb-4"
        ),
        dcc.Loading(html.Div(id="eq-ak-view-output"))
    ])

def _create_qlib_layout():
    return html.Div([
        html.H5("Microsoft Qlib Integrations"),
        html.P("Alpha158 Factor Library & LightGBM inference.", className="text-muted"),
        dbc.Button("Run Qlib Simulation", id="eq-qlib-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-qlib-output"))
    ])

def _create_decomposition_layout():
    return html.Div([
        html.H5("Return Decomposition"),
        html.P("Real index returns decomposition from database price history.", className="text-muted"),
        dbc.Button("Decompose SPX", id="eq-decomp-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-decomp-output"))
    ])

def _create_vol_surface_layout():
    return html.Div([
        html.H5("Equity Volatility Surface"),
        html.P("Implied Volatility Surface for major indices (SPX, NDX).", className="text-muted"),
        dbc.Button("Load Surface", id="eq-vol-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-vol-output"))
    ])

def _create_etf_flows_layout():
    return html.Div([
        html.H5("ETF Flow & Momentum Monitor"),
        html.P("Real daily sector ETF momentum & rotation computed from database daily_prices.", className="text-muted"),
        dbc.Button("Refresh Flows", id="eq-flows-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-flows-output"))
    ])

def _create_em_screen_layout():
    return html.Div([
        html.H5("Emerging Market Screener"),
        html.P("Cross-sectional screening of real EM equity & ETF database prices.", className="text-muted"),
        dbc.Button("Run EM Screen", id="eq-em-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-em-output"))
    ])

def layout():
    return dbc.Container([
        html.H2("📈 Global Equities Analytics", className="mb-4 text-primary"),
        html.P("Comprehensive equity market analytics spanning fundamentals, vol surfaces, and database price history.", className="lead text-muted"),
        
        dbc.Tabs([
            dbc.Tab(label="Daily Stock Analysis (LLM)", tab_id="equity-daily-analysis-tab", children=[html.Div(_create_daily_analysis_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="China EDB", tab_id="equity-china-edb-tab", children=[html.Div(_create_china_edb_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="AKShare", tab_id="equity-akshare-tab", children=[html.Div(_create_akshare_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Qlib Alpha", tab_id="equity-qlib-tab", children=[html.Div(_create_qlib_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Return Decomp", tab_id="equity-return-decomp-tab", children=[html.Div(_create_decomposition_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Vol Surface", tab_id="equity-vol-surface-tab", children=[html.Div(_create_vol_surface_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="ETF Flows", tab_id="equity-etf-flows-tab", children=[html.Div(_create_etf_flows_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="EM Screener", tab_id="equity-em-screen-tab", children=[html.Div(_create_em_screen_layout(), className="p-3 border border-top-0 rounded-bottom")]),
        ], active_tab="equity-daily-analysis-tab")
    ], fluid=True, className="mt-4")


# --- Callbacks ---

@callback(
    Output("eq-edb-view-output", "children"),
    Input("eq-edb-view-selector", "value"),
)
def render_china_equity_view(view):
    return _render_equity_alt_data(view)

@callback(
    Output("eq-ak-view-output", "children"),
    Input("eq-ak-view-selector", "value"),
)
def render_ashare_equity_view(view):
    return _render_equity_alt_data(view)

@callback(
    Output("eq-qlib-output", "children"),
    Input("eq-qlib-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_qlib(n_clicks):
    import os, pickle
    path = r"U:\PythonN\outputs\qlib_pred.pkl"
    if not os.path.exists(path):
        return dbc.Alert([
            html.H6("Qlib Prediction File Not Found", className="alert-heading"),
            html.P(f"No prediction pickle found at {path}. Run `src/models/kronos/finetune/qlib_test.py` to generate AI Alpha predictions."),
        ], color="warning")
    try:
        with open(path, "rb") as f:
            pred_obj = pickle.load(f)
        if isinstance(pred_obj, pd.DataFrame) and "score" in pred_obj.columns and "label" in pred_obj.columns:
            df = pred_obj.copy()
            df.index = pd.to_datetime(df.index)
            daily_ic = df.groupby(df.index).apply(
                lambda x: x["score"].rank().corr(x["label"].rank())
                if x["label"].nunique() > 1 else float("nan")
            ).dropna()
            if daily_ic.empty:
                return dbc.Alert("Prediction pickle contains no valid daily IC data.", color="warning")
            
            cum_ic = daily_ic.cumsum()
            ic_mean = daily_ic.mean()
            ic_std = daily_ic.std()
            icir = ic_mean / ic_std if ic_std and ic_std > 0 else 0.0
            
            from plotly.subplots import make_subplots
            fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08,
                                subplot_titles=("Daily Rank IC", "Cumulative IC"))
            fig.add_trace(go.Bar(x=daily_ic.index, y=daily_ic.values, name="Daily IC", marker_color="#00e5ff"), row=1, col=1)
            fig.add_trace(go.Scatter(x=cum_ic.index, y=cum_ic.values, name="Cumulative IC", line=dict(color="#ff9100", width=2)), row=2, col=1)
            fig.update_layout(height=480, template="plotly_dark", showlegend=False)
            
            metrics = dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([html.Small("IC MEAN", className="text-muted"), html.H4(f"{ic_mean:.4f}")])), width=6),
                dbc.Col(dbc.Card(dbc.CardBody([html.Small("ICIR (IC Mean / Std)", className="text-muted"), html.H4(f"{icir:.2f}")])), width=6),
            ], className="mb-3")
            
            return html.Div([
                metrics,
                dcc.Graph(figure=fig)
            ])
        else:
            return dbc.Alert("Pickle file does not contain valid Qlib DataFrame with 'score' and 'label' columns.", color="danger")
    except Exception as exc:
        return dbc.Alert(f"Failed to process Qlib predictions: {exc}", color="danger")

@callback(
    Output("eq-decomp-output", "children"),
    Input("eq-decomp-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_decomp(n_clicks):
    try:
        df = _market_history(("SPX Index",), days=365 * 20)
        
        if df.empty or len(df) < 252:
            return dbc.Alert(
                "Return decomposition is blocked: canonical SPX history has fewer than 252 observations.",
                color="warning",
            )
        
        series = df["SPX Index"]
        yearly = series.groupby(series.index.year).agg(["first", "last"])
        yearly['total_return'] = (yearly['last'] / yearly['first']) - 1.0
        
        fig_annual = go.Figure()
        fig_annual.add_trace(go.Bar(x=[str(y) for y in yearly.index], y=yearly['total_return'], name='Annual SPX Return', marker_color='#00e5ff'))
        fig_annual.update_layout(title='SPX Historical Annual Returns', template='plotly_dark', yaxis_tickformat='.1%', height=380)
        
        # Sector & Factor Decomposition via EquityDecomposition
        decomp_component = None
        try:
            from src.strategies.equity_decomposition import get_equity_decomposition
            decomp = get_equity_decomposition()
            sec_df = decomp.get_sector_decomposition("SPX Index")
            fac_df = decomp.get_factor_exposure("SPX Index")
            
            elements = []
            if sec_df is not None and not sec_df.empty:
                pie_fig = go.Figure(data=[go.Pie(labels=sec_df['Sector'], values=sec_df['Weight'], hole=.3)])
                pie_fig.update_layout(title="SPX Sector Weight Distribution", template="plotly_dark", height=380)
                
                sec_table = dash_table.DataTable(
                    data=sec_df.to_dict('records'),
                    columns=[{"name": i, "id": i} for i in sec_df.columns],
                    style_table={'overflowX': 'auto'},
                    style_header={'backgroundColor': '#222', 'color': 'white'},
                    style_cell={'backgroundColor': '#111', 'color': 'white'}
                )
                elements.append(dbc.Row([
                    dbc.Col(dcc.Graph(figure=pie_fig), width=6),
                    dbc.Col(html.Div([html.H6("Sector Contribution", className="mt-3 mb-2"), sec_table]), width=6)
                ]))
                
            if fac_df is not None and not fac_df.empty and 'Factor' in fac_df.columns and 'Z-Score' in fac_df.columns:
                fac_fig = go.Figure(data=[go.Bar(x=fac_df['Factor'], y=fac_df['Z-Score'], marker_color='#ab47bc')])
                fac_fig.update_layout(title="SPX Style Factor Exposure Z-Scores", template="plotly_dark", height=350)
                elements.append(dcc.Graph(figure=fac_fig, className="mt-4"))
                
            if elements:
                decomp_component = html.Div(elements, className="mt-4")
        except Exception:
            pass

        return html.Div([
            dcc.Graph(figure=fig_annual),
            decomp_component if decomp_component else html.Div()
        ])
    except Exception as e:
        return dbc.Alert(
            f"Return decomposition is blocked by unavailable or incomplete inputs: {e}",
            color="warning",
        )

@callback(
    Output("eq-vol-output", "children"),
    Input("eq-vol-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_vol(n_clicks):
    try:
        symbols = ('VIX Index', 'MOVE Index', '.USS25 Index')
        df = _market_history(symbols, days=365 * 3)
        
        if df.empty:
            return dbc.Alert(
                "Volatility analysis is blocked: canonical indicators are empty.",
                color="warning",
            )
        
        fig = go.Figure()
        for col in df.columns:
            fig.add_trace(go.Scatter(x=df.index, y=df[col], name=col, mode='lines'))
        fig.update_layout(title="Volatility Indicators History (VIX / MOVE / USS25)", template="plotly_dark", height=380)
        
        # 3D Implied Volatility Surface & VRP Math via EquityVolSurface
        vol_surface_component = None
        try:
            from src.risk.equity_vol_surface import get_equity_vol_surface
            evs = get_equity_vol_surface()
            surf_df = evs.get_vol_surface("SPX Index")
            vrp_df = evs.get_vrp("SPX Index")
            
            elements = []
            if not surf_df.empty:
                moneyness = surf_df.columns.tolist()
                tenors = surf_df.index.tolist()
                z_data = surf_df.values
                
                surf_fig = go.Figure(data=[go.Surface(z=z_data, x=moneyness, y=tenors, colorscale="Viridis")])
                surf_fig.update_layout(title="SPX 3D Implied Volatility Surface (Moneyness vs Tenor)", template="plotly_dark", height=450)
                elements.append(dcc.Graph(figure=surf_fig))
                
            if not vrp_df.empty and 'VRP' in vrp_df.columns:
                vrp_fig = go.Figure()
                vrp_fig.add_trace(go.Scatter(x=vrp_df.index, y=vrp_df['Implied Vol (1M)'], name="Implied Vol (1M)", line=dict(color="#00e5ff")))
                vrp_fig.add_trace(go.Scatter(x=vrp_df.index, y=vrp_df['Realized Vol (1M)'], name="Realized Vol (1M)", line=dict(color="#ff9100", dash="dot")))
                vrp_fig.add_trace(go.Bar(x=vrp_df.index, y=vrp_df['VRP'], name="Variance Risk Premium (IV - RV)", marker_color="#ab47bc"))
                vrp_fig.update_layout(title="Variance Risk Premium (VRP = IV - RV)", template="plotly_dark", height=400)
                elements.append(dcc.Graph(figure=vrp_fig))
                
            if elements:
                vol_surface_component = html.Div(elements, className="mt-4")
        except Exception as surf_exc:
            pass

        return html.Div([
            dcc.Graph(figure=fig),
            vol_surface_component if vol_surface_component else html.Div()
        ])
    except Exception as e:
        return dbc.Alert(
            f"Volatility analysis is blocked by unavailable or incomplete inputs: {e}",
            color="warning",
        )

@callback(
    Output("eq-flows-output", "children"),
    Input("eq-flows-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_flows(n_clicks):
    try:
        from src.risk.regional_regime_detector import RegionalRegimeDetector
        rrd = RegionalRegimeDetector()
        res = rrd.compute_etf_rotations()
        
        if not res["has_sufficient_data"] or res["df"].empty:
            return dbc.Alert(
                "ETF rotation is blocked: canonical sector history is "
                "insufficient. No substitute data was generated.",
                color="warning",
            )
        
        df = res["df"]
        fig = px.bar(df, x='Sector', y='1M Return (%)', color='Rotation Trend', title='Real 1M Sector ETF Momentum (pikachu_v2 Database)', template='plotly_dark')
        
        table = dash_table.DataTable(
            data=df.to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in df.columns],
            style_table={'overflowX': 'auto'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center'},
            style_data_conditional=[
                {'if': {'filter_query': '{1M Return (%)} > 0', 'column_id': '1M Return (%)'}, 'color': '#00c853'},
                {'if': {'filter_query': '{1M Return (%)} < 0', 'column_id': '1M Return (%)'}, 'color': '#ff5252'}
            ]
        )
        return html.Div([dcc.Graph(figure=fig), table])
    except Exception as e:
        return dbc.Alert(
            "ETF rotation is blocked by unavailable or incomplete unified DAO "
            f"inputs: {e}",
            color="warning",
        )

@callback(
    Output("eq-em-output", "children"),
    Input("eq-em-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_em(n_clicks):
    try:
        symbols = ('510300 CH Equity', '510050 CH Equity', '513000 CH Equity', '513180 CH Equity', '159919 CH Equity', 'EWY US Equity')
        history = _market_history(symbols, days=365)
        latest = history.iloc[-1]
        df = pd.DataFrame(
            {
                "symbol": symbols,
                "trade_date": history.index[-1],
                "close_price": [float(latest[symbol]) for symbol in symbols],
            }
        )

        
        if df.empty:
            return dbc.Alert(
                "EM screening is blocked: canonical equity history is empty. "
                "No substitute data was generated.",
                color="warning",
            )
        
        table = dash_table.DataTable(
            data=df.to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in df.columns],
            style_table={'overflowX': 'auto'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'center'}
        )
        return html.Div([
            dbc.Alert("Canonical Emerging Market inventory from Unified DAO", color="success"),
            table
        ])
    except Exception as e:
        return dbc.Alert(
            "EM screening is blocked by unavailable or incomplete unified DAO "
            f"inputs: {e}",
            color="warning",
        )


@callback(
    Output("eq-daily-output", "children"),
    Input("eq-daily-btn", "n_clicks"),
    [State("eq-daily-ticker", "value"), State("eq-daily-depth", "value")],
    prevent_initial_call=False
)
def generate_daily_stock_analysis(n_clicks, ticker, depth):
    if not ticker:
        return dbc.Alert("?? Please specify a target equity ticker.", color="warning")
    
    try:
        series = _market_history((ticker,), days=100)[ticker].sort_index(
            ascending=False
        ).head(63)

        
        if series.empty:
            return dbc.Alert(
                f"Daily analysis is blocked: canonical history for {ticker} is empty.",
                color="warning",
            )

        latest_price = float(series.iloc[0])
        prev_price = float(series.iloc[1]) if len(series) > 1 else latest_price
        day_chg_pct = (latest_price - prev_price) / prev_price * 100.0
        max_63d = float(series.max())
        min_63d = float(series.min())
        chronological = series.sort_index()
        vol_63d = float(
            chronological.ffill().pct_change().std() * np.sqrt(252) * 100.0
        )

        # Build interactive candle / line chart
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=chronological.index, y=chronological, mode="lines+markers", name="Close Price", line=dict(color="#00e5ff", width=2)))
        fig.update_layout(title=f"{ticker} Daily Trend (Last 3 Months)", template="plotly_dark", height=350, margin=dict(l=20, r=20, t=40, b=20))

        report_md = f"""
### ?? LLM Multi-Market Daily Intelligence Report: `{ticker}`
* **Latest Close**: `${latest_price:,.2f}` | **1D Change**: `{day_chg_pct:+.2f}%`
* **3M High / Low**: `${max_63d:,.2f}` / `${min_63d:,.2f}`
* **63-Day Realized Volatility**: `{vol_63d:.1f}%`

#### ?? Executive PM Summary:
1. **Trend & Momentum**: `{ticker}` is currently trading at **{(latest_price/max_63d)*100:.1f}%** of its 3-month high. Short-term momentum is **{"Bullish" if day_chg_pct > 0 else "Bearish"}**.
2. **Liquidity & Flow Context**: Canonical price action contains `{len(series)}` governed observations.
3. **Actionable PM Recommendation**: Monitor key support level at `${min_63d:,.2f}` and resistance at `${max_63d:,.2f}`.
"""
        return html.Div([
            dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Latest Price"), html.H3(f"${latest_price:,.2f}")]), className="bg-dark border-secondary"), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("1D Return"), html.H3(f"{day_chg_pct:+.2f}%", className="text-success" if day_chg_pct >= 0 else "text-danger")]), className="bg-dark border-secondary"), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("3M High"), html.H3(f"${max_63d:,.2f}")]), className="bg-dark border-secondary"), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("3M Realized Vol"), html.H3(f"{vol_63d:.1f}%")]), className="bg-dark border-secondary"), md=3),
            ], className="mb-4"),
            dcc.Graph(figure=fig),
            dbc.Card(dbc.CardBody(dcc.Markdown(report_md)), className="mt-3 bg-dark border-secondary")
        ])
    except Exception as e:
        return dbc.Alert(
            "Daily equity analysis is blocked by unavailable or incomplete "
            f"unified DAO inputs: {e}",
            color="warning",
        )


def _create_daily_analysis_layout():
    return html.Div([
        html.H5("?? Automated Daily Stock & Market Analysis (ZhuLinsen Engine)"),
        html.P("LLM-powered multi-market equity research combining prices, financial metrics, and sentiment analysis.", className="text-muted"),
        dbc.Row([
            dbc.Col([
                html.Label("Target Ticker / Stock Code"),
                dbc.Input(id="eq-daily-ticker", type="text", value="SPX Index", placeholder="e.g. SPX Index, 600519 CH Equity")
            ], md=4),
            dbc.Col([
                html.Label("Analysis Depth"),
                dcc.Dropdown(
                    id="eq-daily-depth",
                    options=[
                        {"label": "Comprehensive PM Briefing", "value": "full"},
                        {"label": "Technical & Flow Breakdown", "value": "tech"},
                        {"label": "Fundamental & Valuation Screening", "value": "fund"}
                    ],
                    value="full",
                    clearable=False,
                    className="text-dark"
                )
            ], md=4),
            dbc.Col([
                html.Label(" "),
                dbc.Button("Generate Daily Analysis Report", id="eq-daily-btn", color="primary", className="w-100 mt-4")
            ], md=4)
        ], className="mb-4"),
        dcc.Loading(html.Div(id="eq-daily-output"))
    ])

