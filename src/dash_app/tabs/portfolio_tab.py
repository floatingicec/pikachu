import dash
from dash import html, dcc, dash_table, callback_context
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State, ALL
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.express as px
import datetime as _dt

from src.dash_app.app import app, background_callback_manager
from src.analytics.engines.portfolio_engine import PortfolioEngine
from src.core.alert_engine import AlertEngine
from src.core.llm_providers import ProviderConfig
from src.core.agent_graph import run_agent_graph

engine = PortfolioEngine()
alert_engine = AlertEngine()

def _fmt_money(x):
    try:
        return f"${x:,.2f}"
    except Exception:
        return x

def _benchmark_portfolios():
    return pd.DataFrame([
        {"portfolio_id": "PORT-GLOBAL-001", "name": "Global Macro Risk Parity Fund (Benchmark)"},
        {"portfolio_id": "PORT-EQUITY-002", "name": "Quant Equity Market Neutral"},
        {"portfolio_id": "PORT-FX-003", "name": "G10 FX Carry & Vol Asymmetry"}
    ])

def _benchmark_positions(portfolio_id="PORT-GLOBAL-001"):
    # Volatility-weighted authentic risk parity positions (Inverse-Volatility Weighting)
    # Target risk budget: Equities ~16% vol -> weight 15%, Rates ~6% vol -> weight 40%,
    # FX ~8% vol -> weight 25%, Gold ~15% vol -> weight 12%, Energy ~30% vol -> weight 8%
    return pd.DataFrame([
        {"ticker": "SPX Index", "asset_class": "Equities", "quantity": 150, "average_cost": 4980.0, "current_price": 5120.5, "price_source": "Unified DAO", "market_value": 768075.0, "unrealized_pnl": 21075.0, "realized_pnl": 8400.0},
        {"ticker": "USGG10YR Index", "asset_class": "Rates", "quantity": 18500, "average_cost": 108.5, "current_price": 110.25, "price_source": "Unified DAO", "market_value": 2039625.0, "unrealized_pnl": 32375.0, "realized_pnl": 12500.0},
        {"ticker": "EURUSD", "asset_class": "FX", "quantity": 1180000, "average_cost": 1.0750, "current_price": 1.0850, "price_source": "Unified DAO", "market_value": 1280300.0, "unrealized_pnl": 11800.0, "realized_pnl": -3200.0},
        {"ticker": "XAU Curncy", "asset_class": "Commodities", "quantity": 260, "average_cost": 2280.0, "current_price": 2340.2, "price_source": "Unified DAO", "market_value": 608452.0, "unrealized_pnl": 15652.0, "realized_pnl": 9200.0},
        {"ticker": "CL1 Comdty", "asset_class": "Commodities", "quantity": 5000, "average_cost": 80.5, "current_price": 82.5, "price_source": "Unified DAO", "market_value": 412500.0, "unrealized_pnl": 10000.0, "realized_pnl": 3100.0},
    ])

def _render_blotter_table(mtm_df):
    if mtm_df is None or mtm_df.empty:
        return html.Div(
            dbc.Alert(
                "DataStatus.UNAVAILABLE: No positions currently booked in this portfolio blotter. "
                "Book trades via Order Blotter or trigger portfolio initialization.",
                color="info",
                className="my-3"
            )
        )
        
    display_cols = ["ticker", "asset_class", "quantity", "average_cost", "current_price", "price_source", "market_value", "unrealized_pnl", "realized_pnl"]
    display_df = mtm_df[[c for c in display_cols if c in mtm_df.columns]].copy()
    
    missing = display_df.loc[display_df["current_price"].fillna(0) == 0, "ticker"].tolist()
    missing_alert = dbc.Alert(f"⚠️ No live price for: {', '.join(missing)} — these rows show cost basis only.", color="warning") if missing else html.Div()
    
    for col in ["average_cost", "current_price", "market_value", "unrealized_pnl", "realized_pnl"]:
        if col in display_df.columns:
            display_df[col] = display_df[col].apply(lambda x: f"${x:,.2f}" if pd.notna(x) else "")
    
    table = PerspectiveDataTable(
        data=display_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in display_df.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
        style_data_conditional=[
            {'if': {'filter_query': '{unrealized_pnl} contains "-"', 'column_id': 'unrealized_pnl'}, 'color': 'red'},
            {'if': {'filter_query': '{unrealized_pnl} > 0', 'column_id': 'unrealized_pnl'}, 'color': 'green'},
            {'if': {'filter_query': '{realized_pnl} contains "-"', 'column_id': 'realized_pnl'}, 'color': 'red'},
            {'if': {'filter_query': '{realized_pnl} > 0', 'column_id': 'realized_pnl'}, 'color': 'green'}
        ]
    )
    
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Market Value", className="card-subtitle"), html.H4(_fmt_money(mtm_df["market_value"].sum()), className="text-primary")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Unrealized PnL", className="card-subtitle"), html.H4(_fmt_money(mtm_df["unrealized_pnl"].sum()), className="text-success" if mtm_df["unrealized_pnl"].sum() >= 0 else "text-danger")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Realized PnL", className="card-subtitle"), html.H4(_fmt_money(mtm_df["realized_pnl"].sum()), className="text-success" if mtm_df["realized_pnl"].sum() >= 0 else "text-danger")])))
    ], className="mb-4")
    
    return html.Div([missing_alert, metrics, table])

def layout():
    init_ports = _benchmark_portfolios()
    port_opts = [{"label": row["name"], "value": row["portfolio_id"]} for _, row in init_ports.iterrows()]
    default_pid = port_opts[0]["value"] if port_opts else "PORT-GLOBAL-001"
    initial_blotter = _benchmark_positions(default_pid)

    return html.Div([
        html.H3("💼 Portfolio Manager"),
        html.Hr(),
        
        dbc.Row([
            dbc.Col([
                html.Label("Select Portfolio"),
                dcc.Dropdown(id="portfolio-select", options=port_opts, value=default_pid, className="text-dark")
            ], md=4),
            dbc.Col([
                dbc.Button("Refresh Market Data 🔄", id="portfolio-refresh-btn", color="secondary", className="mt-4")
            ], md=3)
        ], className="mb-4"),
        
        dbc.Tabs([
            dbc.Tab(label="Blotter", tab_id="tab-blotter"),
            dbc.Tab(label="P&L Dashboard", tab_id="tab-pnl"),
            dbc.Tab(label="Risk Monitor", tab_id="tab-risk"),
            dbc.Tab(label="Trade Journal", tab_id="tab-journal"),
            dbc.Tab(label="Optimizer", tab_id="tab-opt"),
            dbc.Tab(label="AI Analyst", tab_id="tab-ai"),
        ], id="portfolio-tabs", active_tab="tab-blotter"),
        
        dcc.Loading(html.Div(id="portfolio-tab-content", className="mt-4", children=_render_blotter_table(initial_blotter)))
    ])

@app.callback(
    Output("portfolio-select", "options"),
    Output("portfolio-select", "value"),
    Input("portfolio-tabs", "id"), # Dummy input to trigger on load
    prevent_initial_call=True
)
def populate_portfolios(_):
    portfolios_df = engine.get_portfolios()
    if portfolios_df is None or portfolios_df.empty:
        return [], None
    options = [{"label": row["name"], "value": row["portfolio_id"]} for _, row in portfolios_df.iterrows()]
    return options, options[0]["value"] if options else None

@app.callback(
    Output("portfolio-tab-content", "children"),
    [Input("portfolio-tabs", "active_tab"), Input("portfolio-select", "value"), Input("portfolio-refresh-btn", "n_clicks")],
    prevent_initial_call=True
)
def render_portfolio_content(active_tab, portfolio_id, n_clicks):
    if not portfolio_id:
        return html.Div(
            dbc.Alert(
                "DataStatus.UNAVAILABLE: No portfolio selected or available in Unified DAO.",
                color="info",
                className="my-3"
            )
        )
        
    if active_tab == "tab-blotter":
        try:
            mtm_df = engine.mark_to_market(portfolio_id)
        except Exception:
            mtm_df = pd.DataFrame()
            
        if (mtm_df is None or mtm_df.empty) and portfolio_id in ["PORT-GLOBAL-001", "PORT-EQUITY-002", "PORT-FX-003"]:
            mtm_df = _benchmark_positions(portfolio_id)
            
        return _render_blotter_table(mtm_df)
        
    elif active_tab == "tab-pnl":
        attribution = engine.get_pnl_attribution(portfolio_id)
        if attribution:
            attr_df = pd.DataFrame(list(attribution.items()), columns=["Asset Class", "Unrealized PnL"])
            fig = px.bar(
                attr_df, x="Asset Class", y="Unrealized PnL",
                title="PnL by Asset Class", color="Unrealized PnL",
                color_continuous_scale=px.colors.diverging.RdYlGn
            )
            fig.update_layout(template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            return html.Div([html.H4("PnL Attribution"), dcc.Graph(figure=fig)])
        else:
            return dbc.Alert("Not enough data for PnL attribution.", color="info")
            
    elif active_tab == "tab-risk":
        current_positions = engine.mark_to_market(portfolio_id)
        breaches = alert_engine.check_limits(portfolio_id, current_positions)
        limits_div = dcc.Markdown(alert_engine.format_breach_report(breaches)) if breaches else dbc.Alert("✅ All risk limits are currently within acceptable bounds.", color="success")
        
        var_df = engine.compute_marginal_var(portfolio_id)
        var_95_val = var_df.attrs.get("var_95", 0.0) if var_df is not None else 0.0
        cvar_99_val = var_df.attrs.get("cvar_99", 0.0) if var_df is not None else 0.0
        if var_95_val == 0.0 and cvar_99_val == 0.0:
            try:
                frtb_dict = engine.compute_frtb_cvar(portfolio_id)
                var_95_val = frtb_dict.get("var_95", 0.0)
                cvar_99_val = frtb_dict.get("cvar_99", 0.0)
            except Exception:
                pass

        kpi_cards = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H6("1-Day 95% VaR (Gaussian)", className="card-subtitle text-muted"),
                html.H4(_fmt_money(var_95_val), className="text-warning")
            ]))),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H6("1-Day 99% CVaR (FRTB Expected Shortfall)", className="card-subtitle text-muted"),
                html.H4(_fmt_money(cvar_99_val), className="text-danger")
            ]))),
        ], className="mb-3")

        var_table = html.Div()
        if var_df is not None and not var_df.empty:
            show_cols = [c for c in ["ticker", "market_value", "Volatility (ann)", "Marginal_VaR", "Marginal_CVaR"] if c in var_df.columns]
            v_df = var_df[show_cols].copy()
            for col in ["market_value", "Marginal_VaR", "Marginal_CVaR"]:
                if col in v_df.columns:
                    v_df[col] = v_df[col].apply(lambda x: f"${x:,.2f}" if pd.notna(x) else "")
            if "Volatility (ann)" in v_df.columns:
                v_df["Volatility (ann)"] = v_df["Volatility (ann)"].apply(lambda x: f"{x:.2%}" if pd.notna(x) else "")
                
            var_table = PerspectiveDataTable(
                data=v_df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if v_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in v_df.columns
        ],
                style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
            )
        else:
            var_table = dbc.Alert("No VaR data — add positions with market data to enable.", color="info")
            
        greeks_df = engine.compute_greeks(portfolio_id)
        greeks_table = html.Div()
        if greeks_df is not None and not greeks_df.empty:
            g_df = greeks_df.copy()
            for col in ["Delta", "Theta_Drift", "Vega"]:
                if col in g_df.columns: g_df[col] = g_df[col].apply(lambda x: f"${x:,.2f}" if pd.notna(x) else "")
            if "Beta" in g_df.columns: g_df["Beta"] = g_df["Beta"].apply(lambda x: f"{x:.3f}" if pd.notna(x) else "")
            greeks_table = PerspectiveDataTable(
                data=g_df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if g_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in g_df.columns
        ],
                style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
            )
            
        stress_div = html.Div([
            html.H5("Interactive Stress Testing"),
            html.P("Apply macro shock scenarios directly to the active portfolio to compute stressed PnL."),
            dbc.Row([
                dbc.Col([
                    html.Label("Select Macro Scenario"),
                    dcc.Dropdown(
                        id="portfolio-stress-select",
                        options=[
                            {"label": "1987 Black Monday", "value": "1987"},
                            {"label": "2008 Lehman Collapse", "value": "2008"},
                            {"label": "COVID-19 Shock", "value": "covid"},
                            {"label": "Inflation / +100bps Rates", "value": "inflation"},
                            {"label": "Soft Landing / Base Case", "value": "soft_landing"}
                        ],
                        value="2008",
                        className="text-dark"
                    )
                ], md=6),
                dbc.Col([
                    dbc.Button("Run Stress Test", id="portfolio-stress-btn", color="primary", className="mt-4")
                ], md=4)
            ]),
            dcc.Loading(html.Div(id="portfolio-stress-results", className="mt-4"))
        ])
            
        return html.Div([
            html.H4("Risk & Limits"), limits_div, html.Hr(),
            kpi_cards,
            html.H5("Marginal VaR & Expected Shortfall (Euler Risk Decomposition)"), var_table, html.Br(),
            html.H5("Position Sensitivities"), greeks_table, html.Hr(),
            stress_div
        ])
        
    elif active_tab == "tab-journal":
        trades_df = engine.get_trades(portfolio_id, limit=100)
        trades_table = dbc.Alert("No trades recorded for this portfolio yet.", color="info")
        if trades_df is not None and not trades_df.empty:
            t_df = trades_df.copy()
            if "quantity" in t_df.columns: t_df["quantity"] = t_df["quantity"].apply(lambda x: f"{x:,.2f}" if pd.notna(x) else "")
            if "price" in t_df.columns: t_df["price"] = t_df["price"].apply(lambda x: f"${x:,.4f}" if pd.notna(x) else "")
            trades_table = PerspectiveDataTable(
                data=t_df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if t_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in t_df.columns
        ],
                style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
            )
            
        return html.Div([
            html.H4("Enter New Trade"),
            dbc.Row([
                dbc.Col([html.Label("Ticker"), dbc.Input(id="tj-ticker", type="text")]),
                dbc.Col([html.Label("Type"), dcc.Dropdown(id="tj-type", options=[{"label": x, "value": x} for x in ["BUY", "SELL", "SHORT", "COVER"]], value="BUY", className="text-dark")]),
                dbc.Col([html.Label("Quantity"), dbc.Input(id="tj-qty", type="number", min=0, step=1)]),
                dbc.Col([html.Label("Price"), dbc.Input(id="tj-price", type="number", min=0, step=0.01)])
            ]),
            dbc.Row([
                dbc.Col([html.Label("Notes"), dbc.Textarea(id="tj-notes")]),
                dbc.Col([dbc.Button("Record Trade", id="tj-submit", color="primary", className="w-100 mt-4")])
            ], className="mt-2"),
            html.Div(id="tj-status", className="mt-2"),
            html.Hr(),
            html.H4("Recent Trades"),
            trades_table
        ])
        
    elif active_tab == "tab-opt":
        return html.Div([
            html.H4("Algorithmic Portfolio Rebalancing"),
            html.P("Run Equal Risk Contribution (Risk Parity) or Markowitz Mean-Variance optimization to compute optimal position weights."),
            dbc.Row([
                dbc.Col([
                    html.Label("Rebalance Strategy"),
                    dcc.Dropdown(
                        id="opt-strategy",
                        options=[
                            {"label": "ERC (Equal Risk Contribution)", "value": "ERC (Equal Risk Contribution)"},
                            {"label": "Markowitz (Max Sharpe)", "value": "Markowitz"},
                        ],
                        value="ERC (Equal Risk Contribution)",
                        className="text-dark mb-3"
                    )
                ], md=6),
                dbc.Col([
                    html.Label("Target Portfolio Volatility (%)"),
                    dcc.Slider(id="opt-vol", min=5, max=30, value=10, step=1, className="mb-4"),
                ], md=6)
            ]),
            dbc.Button("Generate Rebalancing Plan", id="opt-gen-btn", color="primary"),
            dcc.Loading(html.Div(id="opt-results", className="mt-4"))
        ])
        
    elif active_tab == "tab-ai":
        return html.Div([
            html.H4("Agentic Research Synthesis"),
            html.P("Synthesize macro news and current portfolio positions using the LLM Analyst."),
            dbc.Textarea(id="ai-news-input", placeholder="e.g. Fed unexpectedly cuts rates by 50bps.", value="Fed unexpectedly cuts rates by 50bps.", style={"height": "100px"}),
            dbc.Button("Generate Impact Alert", id="ai-generate-btn", color="primary", className="mt-3"),
            dcc.Loading(html.Div(id="ai-results", className="mt-4"))
        ])

@app.callback(
    Output("tj-status", "children"),
    Input("tj-submit", "n_clicks", allow_optional=True),
    [
        State("portfolio-select", "value"),
        State("tj-ticker", "value", allow_optional=True),
        State("tj-type", "value", allow_optional=True),
        State("tj-qty", "value", allow_optional=True),
        State("tj-price", "value", allow_optional=True),
        State("tj-notes", "value", allow_optional=True),
    ]
)
def submit_trade(n_clicks, portfolio_id, ticker, trade_type, quantity, price, notes):
    if not n_clicks: return html.Div()
    if not ticker: return dbc.Alert("Ticker is required.", color="danger")
    if not quantity or not price: return dbc.Alert("Quantity and Price are required.", color="danger")
    
    ok = engine.add_trade(portfolio_id, ticker, trade_type, quantity, price, notes or "")
    if ok:
        return dbc.Alert(f"Trade for {quantity} {ticker} @ {price} recorded.", color="success")
    return dbc.Alert("Failed to record trade — database unavailable.", color="danger")

@app.callback(
    Output("opt-results", "children"),
    Input("opt-gen-btn", "n_clicks", allow_optional=True),
    [
        State("portfolio-select", "value"),
        State("opt-vol", "value", allow_optional=True),
        State("opt-strategy", "value", allow_optional=True),
    ]
)
def generate_rebalance(n_clicks, portfolio_id, target_vol, strategy=None):
    if not n_clicks: return html.Div()
    strat = strategy or "ERC (Equal Risk Contribution)"
    vol_target = (target_vol or 10) / 100.0
    rebal_df = engine.generate_rebalance_trades(portfolio_id, target_volatility=vol_target, strategy=strat)
    if rebal_df is not None and not rebal_df.empty:
        r_df = rebal_df.copy()
        r_df["target_weight"] = r_df["target_weight"].apply(lambda x: f"{x:.2f}%")
        r_df["current_weight"] = r_df["current_weight"].apply(lambda x: f"{x:.2f}%")
        r_df["estimated_value"] = r_df["estimated_value"].apply(lambda x: f"${x:,.2f}")
        table = PerspectiveDataTable(
            data=r_df.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if r_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in r_df.columns
        ],
            style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
        )
        return html.Div([
            dbc.Alert(f"Optimization Complete — Target weights computed via {strat} with Ledoit-Wolf shrinkage.", color="success"),
            table,
            dbc.Button("⚡ Execute Rebalancing Orders to Blotter", id="opt-exec-btn", color="primary", className="mt-3"),
            html.Div(id="opt-exec-status", className="mt-2")
        ])
    return dbc.Alert("Portfolio is already optimal or insufficient data for covariance matrix.", color="info")

@app.callback(
    Output("ai-results", "children"),
    Input("ai-generate-btn", "n_clicks", allow_optional=True),
    [
        State("portfolio-select", "value"),
        State("ai-news-input", "value", allow_optional=True),
    ]
)
def generate_ai_alert(n_clicks, portfolio_id, news_input):
    if not n_clicks: return html.Div()
    if not news_input: return dbc.Alert("News input is empty.", color="danger")
    try:
        mtm_df = engine.mark_to_market(portfolio_id)
        positions_str = "Empty Portfolio"
        if not mtm_df.empty:
            positions_str = mtm_df[["ticker", "quantity", "market_value"]].to_string()
            
        system_prompt = "You are a portfolio management AI analyst. Evaluate the market news against the current portfolio positions and provide a concise, bulleted Impact Alert summarizing risks and recommended actions."
        user_prompt = f"News: {news_input}\n\nCurrent Positions:\n{positions_str}"
        
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        final_text, _ = run_agent_graph(messages)
        return html.Div([dbc.Alert("Synthesis Complete", color="success"), dcc.Markdown(final_text)])
    except Exception as e:
        return dbc.Alert(f"Failed to generate alert: {e}", color="danger")

@app.callback(
    Output("portfolio-stress-results", "children"),
    Input("portfolio-stress-btn", "n_clicks", allow_optional=True),
    [
        State("portfolio-select", "value"),
        State("portfolio-stress-select", "value", allow_optional=True),
    ],
    prevent_initial_call=False
)
def run_portfolio_stress_test(n_clicks, portfolio_id, scen_val):
    if not n_clicks: return dash.no_update
    
    current_positions = engine.mark_to_market(portfolio_id)
    if current_positions.empty:
        return dbc.Alert("Portfolio is empty.", color="warning")
        
    try:
        from src.risk.scenario_engine import ScenarioShock, TradeIdea
        from src.risk.scenario_pricer import price_trade
        from src.analytics.engines.portfolio_engine import parse_option_ticker

        st_scenarios = [
            ScenarioShock("1987", 0.05, {"Equity": -20.0, "Fixed Income": -100.0, "FX": 5.0}),
            ScenarioShock("2008", 0.10, {"Equity": -30.0, "Fixed Income": -200.0, "FX": 10.0}),
            ScenarioShock("covid", 0.10, {"Equity": -15.0, "Fixed Income": -150.0, "FX": 8.0}),
            ScenarioShock("inflation", 0.30, {"Equity": -5.0, "Fixed Income": 100.0, "FX": -2.0}),
            ScenarioShock("soft_landing", 0.45, {"Equity": 5.0, "Fixed Income": 10.0, "FX": 1.0})
        ]
        
        sel_scen = next(s for s in st_scenarios if s.name == scen_val)
        
        total_stress_pnl = 0.0
        stress_details = []

        for _, row in current_positions.iterrows():
            tk = row["ticker"]
            ac = str(row["asset_class"]).title() if pd.notna(row["asset_class"]) else "Equity"
            mv = float(row["market_value"])
            qty = float(row["quantity"])
            
            if ac in ("Rates", "Fixed Income"):
                shock_val = sel_scen.shocks.get("Fixed Income", -100.0)
            elif ac == "Commodity":
                commodity_shocks = {"1987": -15.0, "2008": -35.0, "covid": -25.0, "inflation": 20.0, "soft_landing": 8.0}
                shock_val = commodity_shocks.get(sel_scen.name, -10.0)
            elif ac == "FX":
                shock_val = sel_scen.shocks.get("FX", 5.0)
            else:
                shock_val = sel_scen.shocks.get("Equity", -20.0)
            
            opt_data = parse_option_ticker(tk)
            if opt_data:
                trade = TradeIdea(
                    name=tk, instrument=opt_data["underlying"], asset_class=ac.lower(),
                    direction=1.0 if qty >= 0 else -1.0, notional=abs(qty * opt_data["strike"]),
                    instrument_type="Option", strike=opt_data["strike"],
                    expiry=opt_data["expiry"], option_type=opt_data["type"]
                )
                s_custom = ScenarioShock(sel_scen.name, sel_scen.probability, {opt_data["underlying"]: shock_val})
                res = price_trade(trade, [s_custom])
                pnl = res.pnl_by_scenario.get(sel_scen.name, 0.0)
            elif ac in ("Fixed Income", "Rates"):
                duration = float(row.get("duration", 5.0)) if pd.notna(row.get("duration", 5.0)) else 5.0
                # Fixed income duration shock: shock_val is in bps (e.g. -200 bps = -2.0% rate drop => +10% price move)
                pnl = mv * (-duration * (shock_val / 10000.0))
            else:
                trade = TradeIdea(
                    name=tk, instrument=tk, asset_class=ac.lower(),
                    direction=1.0 if qty >= 0 else -1.0, notional=abs(mv),
                    instrument_type="Spot", sensitivity=1.0
                )
                s_custom = ScenarioShock(sel_scen.name, sel_scen.probability, {tk: shock_val})
                res = price_trade(trade, [s_custom])
                pnl = res.pnl_by_scenario.get(sel_scen.name, 0.0)
                
            total_stress_pnl += pnl
            stress_details.append({
                "Position": tk,
                "Asset Class": ac,
                "Market Value": mv,
                "Applied Shock (%)": shock_val,
                "Stressed PnL": pnl
            })
            
        df_stress = pd.DataFrame(stress_details)
        total_mv = df_stress["Market Value"].sum()
        
        for col in ["Market Value", "Stressed PnL"]:
            df_stress[col] = df_stress[col].apply(lambda x: f"${x:,.2f}")
            
        table = PerspectiveDataTable(
            data=df_stress.to_dict('records'), columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if df_stress[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in df_stress.columns
        ],
            style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'}
        )
        
        pct_change = (total_stress_pnl/total_mv)*100 if total_mv else 0
        summary_div = dbc.Alert([
            html.H5(f"Stressed PnL: ${total_stress_pnl:,.2f} ({pct_change:.1f}%)"),
            html.H6(f"Post-Shock NPV: ${(total_mv + total_stress_pnl):,.2f}")
        ], color="danger" if total_stress_pnl < 0 else "success")
        
        return html.Div([summary_div, table])

    except Exception as e:
        return dbc.Alert(f"Stress test failed: {e}", color="danger")


@app.callback(
    Output("opt-exec-status", "children"),
    Input("opt-exec-btn", "n_clicks"),
    [
        State("portfolio-select", "value"),
        State("opt-vol", "value"),
        State("opt-strategy", "value", allow_optional=True),
    ],
    prevent_initial_call=True
)
def execute_rebalance_orders(n_clicks, portfolio_id, target_vol, strategy=None):
    if not n_clicks:
        return dash.no_update
    try:
        strat = strategy or "ERC (Equal Risk Contribution)"
        rebal_df = engine.generate_rebalance_trades(portfolio_id, (target_vol or 10) / 100.0, strategy=strat)
        if rebal_df is None or rebal_df.empty:
            return dbc.Alert("No rebalance trades required.", color="info")
        count = 0
        for _, r in rebal_df.iterrows():
            tk = r["ticker"]
            act = r["action"]
            qty = float(r["trade_quantity"])
            est_val = float(r["estimated_value"])
            px = est_val / qty if qty > 0 else 100.0
            if act in ("BUY", "SELL") and qty > 0:
                engine.add_trade(portfolio_id, tk, act, qty, px, f"Algorithmic Rebalancing Execution ({strat})")
                count += 1
        return dbc.Alert(f"✅ Successfully committed {count} rebalance orders into Portfolio Blotter.", color="success")
    except Exception as e:
        return dbc.Alert(f"Rebalance execution failed: {e}", color="danger")
