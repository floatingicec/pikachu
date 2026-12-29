import logging
import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State, ALL
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import datetime as _dt

from src.dash_app.app import app, background_callback_manager
from src.analytics.engines.portfolio_engine import PortfolioEngine
from src.analytics.engines.portfolio_optimizers import parse_bl_views_text
from src.core.alert_engine import AlertEngine
from src.core.llm_executor import run_bounded_llm
from src.core.llm_providers import ProviderConfig
from src.core.agent_graph import run_agent_graph
from src.core.trade_ticket import extract_active_ticket
from src.core.copilot_commands import DESK_COMMAND_SPECS, consume_copilot_page_command
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

engine = PortfolioEngine()
alert_engine = AlertEngine()

_OPTIMIZER_ROUTES = {"/skfolio", "/risk-parity", "/cvar-tail"}
_PORTFOLIO_ROUTES = ("/portfolio", "/skfolio", "/risk-parity", "/cvar-tail", "/risk")
_OPTIMIZER_STRATEGY_MAP = {"erc": "ERC", "markowitz": "MARKOWITZ", "hrp": "HRP", "nco": "NCO", "cvar": "CVAR", "black_litterman": "BLACK_LITTERMAN"}

_STRATEGY_OPTIONS = [
    {"label": "ERC (Equal Risk Contribution / Risk Parity)", "value": "ERC"},
    {"label": "Markowitz (Max Sharpe Mean-Variance)", "value": "MARKOWITZ"},
    {"label": "HRP (Hierarchical Risk Parity)", "value": "HRP"},
    {"label": "NCO (Nested Clustered Optimization)", "value": "NCO"},
    {"label": "CVaR (Min 95% Tail Risk LP)", "value": "CVAR"},
    {"label": "Black-Litterman (Equilibrium + Macro Views)", "value": "BLACK_LITTERMAN"},
]

_COV_ESTIMATOR_OPTIONS = [
    {"label": "Ledoit-Wolf Shrinkage (Recommended)", "value": "ledoit_wolf"},
    {"label": "OAS (Oracle Approximating Shrinkage)", "value": "oas"},
    {"label": "EWMA (Exponentially Weighted)", "value": "ewma"},
    {"label": "Sample Covariance (PSD Regularized)", "value": "sample"},
]

def _fmt_money(x):
    try:
        return f"${x:,.2f}"
    except Exception:
        return x

def _render_blotter_table(mtm_df):
    if mtm_df is None or mtm_df.empty:
        return html.Div(
            dbc.Alert(
                [
                    dbc.Badge("Ready", color="info", className="me-2"),
                    html.Span(
                        "No positions currently booked in this portfolio blotter. "
                        "Select a portfolio above or book trades via Trade Journal / Order Blotter."
                    ),
                ],
                color="dark",
                className="my-3 border border-info",
            )
        )
        
    display_cols = ["ticker", "asset_class", "quantity", "average_cost", "current_price", "price_source", "market_value", "unrealized_pnl", "realized_pnl"]
    display_df = mtm_df[[c for c in display_cols if c in mtm_df.columns]].copy()
    
    missing = display_df.loc[display_df["current_price"].fillna(0) == 0, "ticker"].tolist()
    missing_alert = dbc.Alert(f"⚠️ No live price for: {', '.join(missing)} — these rows show cost basis only.", color="warning") if missing else html.Div()
    
    for col in ["average_cost", "current_price", "market_value", "unrealized_pnl", "realized_pnl"]:
        if col in display_df.columns:
            display_df[col] = display_df[col].apply(lambda x: f"${x:,.2f}" if pd.notna(x) else "")
    
    from src.dash_app.components.ag_grid import create_ag_grid
    table = create_ag_grid(
        display_df,
        id="portfolio-holdings-ag",
        title="Mark-to-Market Positions",
        auto_height=len(display_df) <= 15,
        height=420,
        pagination=len(display_df) > 15,
        page_size=20,
        floating_filter=True,
        quick_filter=True,
        csv_filename="portfolio_holdings_mtm.csv",
        pin_left=tuple(c for c in ("ticker", "symbol") if c in display_df.columns)[:1],
        pnl_cols=tuple(c for c in ("unrealized_pnl", "realized_pnl") if c in display_df.columns),
    )
    
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Market Value", className="card-subtitle"), html.H4(_fmt_money(mtm_df["market_value"].sum()), className="text-primary mb-0")]), className="h-100")),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Unrealized PnL", className="card-subtitle"), html.H4(_fmt_money(mtm_df["unrealized_pnl"].sum()), className="text-success mb-0" if mtm_df["unrealized_pnl"].sum() >= 0 else "text-danger mb-0")]), className="h-100")),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Total Realized PnL", className="card-subtitle"), html.H4(_fmt_money(mtm_df["realized_pnl"].sum()), className="text-success mb-0" if mtm_df["realized_pnl"].sum() >= 0 else "text-danger mb-0")]), className="h-100"))
    ], className="g-2 mb-3 align-items-stretch")
    
    return html.Div([missing_alert, metrics, table])

def _load_initial_portfolios():
    try:
        df = engine.get_portfolios()
        if df is not None and not df.empty:
            opts = [{"label": row["name"], "value": row["portfolio_id"]} for _, row in df.iterrows()]
            return opts, opts[0]["value"]
    except Exception as exc:
        logger.warning("Initial portfolio fetch unavailable: %s", exc)
    return [], None


def _default_strategy_for_path(pathname):
    norm = (pathname or "").strip().lower().rstrip("/")
    if norm == "/cvar-tail":
        return "CVAR"
    if norm == "/skfolio":
        return "HRP"
    return "ERC"


def _render_optimizer_controls_row(default_strat):
    return dbc.Row([
        dbc.Col([
            html.Label("Optimization Strategy"),
            dcc.Dropdown(
                id="opt-strategy",
                options=_STRATEGY_OPTIONS,
                value=default_strat,
                clearable=False,
                className="text-dark mb-3",
            ),
        ], md=5),
        dbc.Col([
            html.Label("Covariance Shrinkage Estimator"),
            dcc.Dropdown(
                id="opt-cov-estimator",
                options=_COV_ESTIMATOR_OPTIONS,
                value="ledoit_wolf",
                clearable=False,
                className="text-dark mb-3",
            ),
        ], md=4),
        dbc.Col([
            html.Label("Target Portfolio Volatility (%)"),
            dcc.Slider(id="opt-vol", min=5, max=30, value=10, step=1, className="mb-4"),
        ], md=3),
    ])


def _render_optimizer_views_row():
    return dbc.Row([
        dbc.Col([
            html.Label("Black-Litterman Views (one per line: TICKER: +8% @ 80% or LONG > SHORT: +4% @ 70%)"),
            dbc.Textarea(
                id="opt-bl-views",
                placeholder="SPX: +8% @ 80%\nGLD: +6% @ 70%\nSPX > US10Y: +4% @ 65%",
                style={"height": "88px"},
                className="mb-2",
            ),
        ], md=8),
        dbc.Col([
            html.Label("Research RAG View Grounding"),
            dbc.Switch(
                id="opt-use-rag-views",
                label="Load Macro/RAG Views (SidecarStore)",
                value=False,
                className="mt-2 mb-3",
            ),
            dbc.Button("Generate Rebalancing Plan", id="opt-gen-btn", color="primary", className="w-100"),
        ], md=4),
    ], className="mb-3")


def _render_optimizer_tab(portfolio_id, pathname=None, default_strategy=None):
    notice = html.Div()
    if not portfolio_id:
        notice = dbc.Alert(
            f"DataStatus.{DataStatus.UNAVAILABLE.value}: No live portfolio selected in Unified DAO. "
            "Create or select a portfolio to run rebalancing trades.",
            color="warning",
            className="mb-3",
        )
    return html.Div([
        html.H4("Institutional Portfolio Optimization (skfolio / Black-Litterman / HRP / NCO / CVaR)"),
        html.P(
            "Optimize portfolio weights across ERC, Markowitz, HRP, NCO, exact Rockafellar-Uryasev CVaR LP, "
            "and Black-Litterman with Ledoit-Wolf/OAS covariance shrinkage and Macro/RAG sidecar views."
        ),
        notice,
        _render_optimizer_controls_row(default_strategy or _default_strategy_for_path(pathname)),
        _render_optimizer_views_row(),
        dcc.Loading(html.Div(id="opt-results", className="mt-4")),
    ])


def _render_opt_kpi_cards(rebal_df):
    opt_out = rebal_df.attrs.get("optimization_output")
    exp_ret = opt_out.expected_return if opt_out else rebal_df.attrs.get("expected_return", 0.0)
    exp_vol = opt_out.expected_vol if opt_out else rebal_df.attrs.get("expected_vol", 0.0)
    cvar_95 = opt_out.cvar_95 if opt_out else rebal_df.attrs.get("cvar_95", 0.0)
    max_rc_dev = rebal_df.attrs.get("max_rc_deviation", 0.0)
    backend = opt_out.backend if opt_out else rebal_df.attrs.get("backend", "scipy_native")
    cov_method = opt_out.covariance_method if opt_out else rebal_df.attrs.get("covariance_method", "ledoit_wolf")

    return dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.H6("Expected Return (Ann.)", className="card-subtitle text-muted"),
            html.H4(f"{exp_ret * 100:.2f}%", className="text-success" if exp_ret >= 0 else "text-danger"),
        ])), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.H6("Expected Volatility (Ann.)", className="card-subtitle text-muted"),
            html.H4(f"{exp_vol * 100:.2f}%", className="text-info"),
        ])), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.H6("Daily 95% CVaR (Tail Risk)", className="card-subtitle text-muted"),
            html.H4(f"{cvar_95 * 100:.2f}%", className="text-warning"),
        ])), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.H6("Risk Contribution Dev / Engine", className="card-subtitle text-muted"),
            html.H5(f"{max_rc_dev * 100:.2f}% | {cov_method}", className="text-primary mb-0"),
            html.Small(f"Backend: {backend}", className="text-muted"),
        ])), md=3),
    ], className="mb-3")


def _render_risk_contrib_chart(rebal_df):
    rc_map = rebal_df.attrs.get("risk_contributions") or {}
    w_map = rebal_df.attrs.get("target_weights") or {}
    if not rc_map:
        return html.Div()
    tickers = list(rc_map.keys())
    fig = go.Figure(data=[
        go.Bar(name="Target Weight (%)", x=tickers, y=[w_map.get(t, 0.0) * 100.0 for t in tickers]),
        go.Bar(name="Risk Contribution (%)", x=tickers, y=[rc_map.get(t, 0.0) * 100.0 for t in tickers]),
    ])
    fig.update_layout(
        title="Target Allocation vs Euler Risk Contribution (%)",
        barmode="group",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        height=320,
        margin=dict(l=30, r=20, t=45, b=30),
    )
    return dcc.Graph(id="opt-risk-contrib-chart", figure=fig, className="mb-3")


def _render_opt_views_section(views_applied):
    if not views_applied:
        return html.Div()
    items = []
    for v in views_applied:
        label = f"{v['long_ticker']} > {v['short_ticker']}" if v.get("long_ticker") else str(v.get("ticker", ""))
        src = f" [{v['source']}]" if v.get("source") else ""
        items.append(
            dbc.Badge(
                f"{label}: {v['expected_return'] * 100:+.1f}% @ {v['confidence'] * 100:.0f}%{src}",
                color="info",
                className="me-2 mb-1",
            )
        )
    return html.Div([html.Small("Applied Black-Litterman Views: ", className="text-muted me-2"), *items], className="mb-3")


def layout():
    port_opts, default_pid = _load_initial_portfolios()
    initial_blotter = pd.DataFrame()

    return html.Div([
        html.H3("💼 Portfolio Manager"),
        html.Div(id="portfolio-global-ticket-banner", className="mb-2"),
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
    Output("portfolio-tabs", "active_tab"),
    Input("url", "pathname"),
    prevent_initial_call=False,
)
def sync_portfolio_tab_from_url(pathname):
    norm = (pathname or "").strip().lower().rstrip("/")
    if norm in _OPTIMIZER_ROUTES:
        return "tab-opt"
    if norm == "/risk":
        return "tab-risk"
    return dash.no_update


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

def _resolve_portfolio_option_value(portfolio_name, options):
    """Resolve portfolio name to dropdown option value (exact label -> substring -> exact value)."""
    target = str(portfolio_name or "").strip()
    valid = [o for o in (options or []) if isinstance(o, dict) and o.get("value") is not None]
    if not target or not valid:
        return None
    low = target.lower()
    for pred in (
        lambda o: str(o.get("label") or "").strip().lower() == low,
        lambda o: low in str(o.get("label") or "").strip().lower(),
        lambda o: str(o["value"]).strip() == target,
    ):
        found = next((o["value"] for o in valid if pred(o)), None)
        if found is not None:
            return found
    return None


@app.callback(
    Output("portfolio-tabs", "active_tab", allow_duplicate=True),
    Output("portfolio-select", "value", allow_duplicate=True),
    [Input("copilot-page-command", "data"), Input("url", "pathname")],
    [State("portfolio-select", "options")],
    prevent_initial_call=True,
)
def apply_portfolio_copilot_command(cmd, pathname, port_opts):
    """Apply typed Copilot focus command (subtab, portfolio_name) on /portfolio routes."""
    norm_path = str(pathname or "").strip().lower().rstrip("/") or "/"
    parsed = consume_copilot_page_command(cmd, "/portfolio") if norm_path in _PORTFOLIO_ROUTES else None
    if parsed is None:
        return dash.no_update, dash.no_update
    subtab = parsed.get("subtab")
    tab_val = subtab if subtab in DESK_COMMAND_SPECS["/portfolio"]["subtabs"] else dash.no_update
    resolved = _resolve_portfolio_option_value((parsed.get("params") or {}).get("portfolio_name"), port_opts)
    return tab_val, (resolved if resolved is not None else dash.no_update)


@app.callback(
    Output("portfolio-tab-content", "children"),
    [Input("portfolio-tabs", "active_tab"), Input("portfolio-select", "value"), Input("portfolio-refresh-btn", "n_clicks")],
    [State("url", "pathname", allow_optional=True), State("copilot-page-command", "data", allow_optional=True)],
    prevent_initial_call=False
)
def render_portfolio_content(active_tab, portfolio_id, n_clicks, pathname=None, copilot_cmd=None):
    if active_tab == "tab-opt":
        parsed_cmd = consume_copilot_page_command(copilot_cmd, "/portfolio")
        opt_key = str((parsed_cmd or {}).get("params", {}).get("optimizer") or "").strip().lower()
        return _render_optimizer_tab(
            portfolio_id,
            pathname=pathname,
            default_strategy=_OPTIMIZER_STRATEGY_MAP.get(opt_key),
        )

    if not portfolio_id:
        return html.Div(
            dbc.Alert(
                f"DataStatus.{DataStatus.UNAVAILABLE.value}: No portfolio selected or available in Unified DAO.",
                color="info",
                className="my-3"
            )
        )
        
    if active_tab == "tab-blotter":
        try:
            mtm_df = engine.mark_to_market(portfolio_id)
        except Exception as exc:
            logger.warning("mark_to_market failed for %s: %s", portfolio_id, exc)
            mtm_df = pd.DataFrame()
        return html.Div([_render_blotter_table(mtm_df), _render_idea_promotion_card()])
        
    elif active_tab == "tab-pnl":
        attribution = engine.get_pnl_attribution(portfolio_id)
        parts = []
        if attribution:
            attr_df = pd.DataFrame(list(attribution.items()), columns=["Asset Class", "Unrealized PnL"])
            fig = px.bar(
                attr_df, x="Asset Class", y="Unrealized PnL",
                title="PnL by Asset Class", color="Unrealized PnL",
                color_continuous_scale=px.colors.diverging.RdYlGn
            )
            fig.update_layout(template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            parts.extend([html.H4("PnL Attribution"), dcc.Graph(figure=fig)])
        else:
            parts.append(dbc.Alert("Not enough data for asset-class PnL attribution.", color="info"))
        parts.append(_render_factor_pnl_explain_section(portfolio_id))
        return html.Div(parts)
            
    elif active_tab == "tab-risk":
        try:
            current_positions = engine.mark_to_market(portfolio_id)
        except Exception as exc:
            logger.warning("Risk Monitor mark_to_market failed for %s: %s", portfolio_id, exc)
            current_positions = pd.DataFrame()

        try:
            breaches = alert_engine.check_limits(portfolio_id, current_positions)
            limits_div = (
                dcc.Markdown(alert_engine.format_breach_report(breaches))
                if breaches
                else dbc.Alert("✅ All risk limits are currently within acceptable bounds.", color="success")
            )
        except Exception as exc:
            logger.warning("Risk limit rules check unavailable for portfolio %s: %s", portfolio_id, exc)
            limits_div = dbc.Alert(
                f"DataStatus.UNAVAILABLE: Risk limit rules ('risk.limits.by_portfolio') are not configured in Unified DAO ({exc}). "
                "Portfolio VaR, CVaR, Greeks, and Stress Testing remain active below.",
                color="warning",
            )

        try:
            var_df = engine.compute_marginal_var(portfolio_id)
        except Exception as exc:
            logger.warning("Marginal VaR computation failed for portfolio %s: %s", portfolio_id, exc)
            var_df = None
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
                
            from src.dash_app.components.ag_grid import create_ag_grid
            var_table = create_ag_grid(
                v_df,
                id="portfolio-var-ag",
                title="Marginal VaR & Expected Shortfall",
                auto_height=len(v_df) <= 12,
                height=340,
                pagination=len(v_df) > 12,
                floating_filter=False,
                csv_filename="portfolio_marginal_var.csv",
                pin_left=("ticker",) if "ticker" in v_df.columns else (),
            )
        else:
            var_table = dbc.Alert("No VaR data — add positions with market data to enable.", color="info")
            
        try:
            greeks_df = engine.compute_greeks(portfolio_id)
        except Exception as exc:
            logger.warning("Greeks computation failed for portfolio %s: %s", portfolio_id, exc)
            greeks_df = pd.DataFrame()
        greeks_table = dbc.Alert("No position sensitivities available.", color="info")
        if greeks_df is not None and not greeks_df.empty:
            g_df = greeks_df.copy()
            for col in ["Delta", "Theta_Drift", "Vega"]:
                if col in g_df.columns: g_df[col] = g_df[col].apply(lambda x: f"${x:,.2f}" if pd.notna(x) else "")
            if "Beta" in g_df.columns: g_df["Beta"] = g_df["Beta"].apply(lambda x: f"{x:.3f}" if pd.notna(x) else "")
            from src.dash_app.components.ag_grid import create_ag_grid
            greeks_table = create_ag_grid(
                g_df,
                id="portfolio-greeks-ag",
                title="Position Sensitivities (Greeks)",
                auto_height=len(g_df) <= 12,
                height=340,
                pagination=len(g_df) > 12,
                floating_filter=False,
                csv_filename="portfolio_greeks.csv",
                pnl_cols=tuple(c for c in ("Delta", "Theta_Drift") if c in g_df.columns),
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
            _render_risk_ledger_section(portfolio_id), html.Hr(),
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
            from src.dash_app.components.ag_grid import create_ag_grid
            trades_table = create_ag_grid(
                t_df,
                id="portfolio-trades-ag",
                title="Recent Trade Journal",
                height=380,
                page_size=20,
                floating_filter=True,
                quick_filter=True,
                csv_filename="portfolio_trades_journal.csv",
                status_cols=tuple(c for c in ("trade_type", "side", "type") if c in t_df.columns),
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

def _render_opt_rebalance_table(rebal_df):
    rc_map = rebal_df.attrs.get("risk_contributions") or {}
    r_df = rebal_df.copy()
    r_df["risk_contribution"] = r_df["ticker"].map(lambda tk: f"{rc_map.get(tk, 0.0) * 100:.2f}%")
    r_df["target_weight"] = r_df["target_weight"].apply(lambda x: f"{x:.2f}%")
    r_df["current_weight"] = r_df["current_weight"].apply(lambda x: f"{x:.2f}%")
    r_df["estimated_value"] = r_df["estimated_value"].apply(lambda x: f"${x:,.2f}")
    from src.dash_app.components.ag_grid import create_ag_grid
    return create_ag_grid(
        r_df,
        id="portfolio-rebalance-ag",
        title="Optimized Rebalance Schedule",
        auto_height=len(r_df) <= 15,
        height=360,
        pagination=len(r_df) > 15,
        floating_filter=False,
        csv_filename="portfolio_rebalance.csv",
        status_cols=tuple(c for c in ("action", "side") if c in r_df.columns),
    )


@app.callback(
    Output("opt-results", "children"),
    Input("opt-gen-btn", "n_clicks", allow_optional=True),
    [
        State("portfolio-select", "value"),
        State("opt-vol", "value", allow_optional=True),
        State("opt-strategy", "value", allow_optional=True),
        State("opt-cov-estimator", "value", allow_optional=True),
        State("opt-bl-views", "value", allow_optional=True),
        State("opt-use-rag-views", "value", allow_optional=True),
    ],
)
def generate_rebalance(
    n_clicks,
    portfolio_id,
    target_vol,
    strategy=None,
    cov_estimator=None,
    bl_views_text=None,
    use_rag_views=False,
):
    if not n_clicks:
        return html.Div()
    if not portfolio_id:
        return dbc.Alert(f"DataStatus.{DataStatus.UNAVAILABLE.value}: Select a portfolio first.", color="warning")
    strat, cov_est = strategy or "ERC", cov_estimator or "ledoit_wolf"
    parsed_views, parse_warnings = parse_bl_views_text(bl_views_text)
    rebal_df = engine.generate_rebalance_trades(
        portfolio_id,
        target_volatility=(target_vol or 10) / 100.0,
        strategy=strat,
        cov_estimator=cov_est,
        views=parsed_views or None,
        use_rag_views=bool(use_rag_views),
    )
    if rebal_df is None or rebal_df.empty:
        return dbc.Alert(
            f"DataStatus.{DataStatus.UNAVAILABLE.value}: Insufficient live holdings or DAO market history.",
            color="warning",
        )
    opt_out = rebal_df.attrs.get("optimization_output")
    summary = (
        f"Optimization Complete — Strategy: {opt_out.method if opt_out else strat} | "
        f"Covariance: {opt_out.covariance_method if opt_out else cov_est} | "
        f"Backend: {opt_out.backend if opt_out else 'scipy_native'}"
    )
    all_warnings = list(parse_warnings) + list(rebal_df.attrs.get("warnings") or [])
    warn_banner = dbc.Alert(" | ".join(all_warnings), color="warning", className="mb-3") if all_warnings else html.Div()
    return html.Div([
        dbc.Alert(summary, color="success"),
        warn_banner,
        _render_opt_kpi_cards(rebal_df),
        _render_opt_views_section(rebal_df.attrs.get("views_applied") or []),
        _render_risk_contrib_chart(rebal_df),
        _render_opt_rebalance_table(rebal_df),
        dbc.Button("⚡ Execute Rebalancing Orders to Blotter", id="opt-exec-btn", color="primary", className="mt-3"),
        html.Div(id="opt-exec-status", className="mt-2"),
    ])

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
        final_text, _ = run_bounded_llm(
            run_agent_graph,
            messages,
            timeout_seconds=45.0,
            label="Portfolio AI Analyst",
        )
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
                    name=tk,
                    instrument=opt_data["underlying"],
                    asset_class=ac.lower(),
                    direction=1.0 if qty >= 0 else -1.0,
                    notional=abs(qty * opt_data["strike"]),
                    sensitivity=1.0,
                    sensitivity_unit="spot",
                    instrument_type="Option",
                    strike=opt_data["strike"],
                    expiry=opt_data["expiry"],
                    option_type=opt_data["type"],
                )
                s_custom = ScenarioShock(sel_scen.name, sel_scen.probability, {opt_data["underlying"]: shock_val})
                res = price_trade(trade, [s_custom])
                pnl = res.pnl_by_scenario.get(sel_scen.name, 0.0)
            elif ac in ("Fixed Income", "Rates"):
                duration = float(row.get("duration", 5.0)) if pd.notna(row.get("duration", 5.0)) else 5.0
                trade = TradeIdea(
                    name=tk,
                    instrument=tk,
                    asset_class="rates",
                    direction=1.0 if mv >= 0 else -1.0,
                    notional=abs(mv),
                    sensitivity=duration,
                    sensitivity_unit="duration",
                    instrument_type="Spot",
                )
                s_custom = ScenarioShock(sel_scen.name, sel_scen.probability, {tk: shock_val})
                res = price_trade(trade, [s_custom])
                pnl = res.pnl_by_scenario.get(sel_scen.name, 0.0)
            else:
                trade = TradeIdea(
                    name=tk,
                    instrument=tk,
                    asset_class=ac.lower(),
                    direction=1.0 if qty >= 0 else -1.0,
                    notional=abs(mv),
                    sensitivity=1.0,
                    sensitivity_unit="spot",
                    instrument_type="Spot",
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
            
        from src.dash_app.components.ag_grid import create_ag_grid
        table = create_ag_grid(
            df_stress,
            id="portfolio-stress-ag",
            title="Scenario Stress Impact by Position",
            auto_height=len(df_stress) <= 15,
            height=360,
            pagination=len(df_stress) > 15,
            floating_filter=False,
            csv_filename="portfolio_stress_test.csv",
            pnl_cols=("Stressed PnL", "Applied Shock (%)"),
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
        State("opt-cov-estimator", "value", allow_optional=True),
        State("opt-bl-views", "value", allow_optional=True),
        State("opt-use-rag-views", "value", allow_optional=True),
    ],
    prevent_initial_call=True
)
def execute_rebalance_orders(
    n_clicks,
    portfolio_id,
    target_vol,
    strategy=None,
    cov_estimator=None,
    bl_views_text=None,
    use_rag_views=False,
):
    if not n_clicks:
        return dash.no_update
    try:
        strat = strategy or "ERC"
        cov_est = cov_estimator or "ledoit_wolf"
        parsed_views, _ = parse_bl_views_text(bl_views_text)
        rebal_df = engine.generate_rebalance_trades(
            portfolio_id,
            (target_vol or 10) / 100.0,
            strategy=strat,
            cov_estimator=cov_est,
            views=parsed_views or None,
            use_rag_views=bool(use_rag_views),
        )
        if rebal_df is None or rebal_df.empty:
            return dbc.Alert(f"DataStatus.{DataStatus.UNAVAILABLE.value}: No rebalance trades available.", color="warning")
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


@app.callback(
    Output("portfolio-global-ticket-banner", "children"),
    Input("global-state", "data"),
    prevent_initial_call=False,
)
def hydrate_portfolio_ticket_banner(global_state):
    """Surface active TradeTicket from dcc.Store('global-state') for stress-test & blotter staging."""
    ticket = extract_active_ticket(global_state)
    if ticket is None:
        return html.Div()
    scen_dict = ticket.to_scenario_trade_dict()
    return dbc.Alert(
        [
            html.Strong(f"Active TradeTicket [{ticket.ticket_id}] ({ticket.source_tab}): "),
            html.Span(
                f"{ticket.direction} {ticket.symbol} | ${ticket.notional / 1e6:.2f}M | "
                f"Asset Class: {scen_dict['asset_class']} | Horizon: {ticket.horizon_days}D | "
                f"Strategy: {ticket.strategy} "
            ),
            dcc.Link("Open XVA", href="/xva", className="btn btn-outline-info btn-sm ms-2 py-0"),
            dcc.Link("Open Backtest", href="/backtest", className="btn btn-outline-warning btn-sm ms-1 py-0"),
        ],
        color="info",
        className="py-2 small mb-2",
    )


def _render_idea_promotion_card():
    """Fail-open card allowing one-click promotion of active Trade Tracker / Idea rows into Blotter."""
    try:
        from src.data import dao as _p_dao
        from src.risk.portfolio_risk_ledger import list_promotable_ideas
        ideas = list_promotable_ideas(_p_dao)
    except Exception:
        ideas = []
    opts = [{"label": x["label"], "value": f"{x['source_table']}|{x['idea_id']}"} for x in ideas]
    return dbc.Card([
        dbc.CardHeader(html.Span("🔗 Promote Tracked / Active Trade Ideas → Portfolio Blotter", className="fw-semibold small")),
        dbc.CardBody([
            dbc.Row([
                dbc.Col(dcc.Dropdown(
                    id="portfolio-idea-select", options=opts, value=opts[0]["value"] if opts else None,
                    placeholder="No active tracked ideas available..." if not opts else "Select idea to book...",
                    className="text-dark",
                ), md=6),
                dbc.Col(dbc.Input(
                    id="portfolio-idea-qty", type="number", min=0, step=1,
                    placeholder="Override qty (optional)",
                ), md=3),
                dbc.Col(dbc.Button(
                    "Book Idea to Blotter", id="portfolio-promote-idea-btn", color="info",
                    size="sm", className="w-100 mt-1", disabled=not bool(opts),
                ), md=3),
            ], className="g-2 align-items-center"),
            html.Div(id="portfolio-promote-idea-status", className="mt-2"),
        ]),
    ], className="mt-3 border-secondary")


def _render_factor_pnl_explain_section(portfolio_id):
    """Render 1D Greek Factor P&L Explain (Delta, Gamma, Vega, Theta/Carry, Residual)."""
    try:
        from src.risk.portfolio_risk_ledger import compute_factor_pnl_explain
        exp = compute_factor_pnl_explain(engine, int(portfolio_id))
    except Exception as exc:
        return dbc.Alert(f"Factor P&L Explain unavailable: {exc}", color="warning", className="mt-3")
    if not exp.get("available"):
        return dbc.Alert("No positions available for 1D Greek Factor P&L Explain.", color="info", className="mt-3")
    tot = exp["totals"]
    wf = go.Figure(go.Waterfall(
        x=["Delta", "Gamma", "Vega", "Theta / Carry", "Residual", "Actual 1D P&L"],
        measure=["relative", "relative", "relative", "relative", "relative", "total"],
        y=[tot["delta_pnl"], tot["gamma_pnl"], tot["vega_pnl"], tot["theta_carry_pnl"], tot["unexplained_pnl"], tot["actual_1d_pnl"]],
        text=[_fmt_money(tot[k]) for k in ("delta_pnl", "gamma_pnl", "vega_pnl", "theta_carry_pnl", "unexplained_pnl", "actual_1d_pnl")],
        textposition="outside",
        increasing={"marker": {"color": "#00c853"}},
        decreasing={"marker": {"color": "#ff1744"}},
        totals={"marker": {"color": "#00d4ff"}},
    ))
    wf.update_layout(
        title=f"1D Factor P&L Explain (As-Of {exp['as_of_date']} · Residual {exp['unexplained_pct']:.1f}%)",
        template="plotly_dark", height=340, yaxis_title="USD",
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    pos_df = pd.DataFrame(exp.get("positions") or [])
    from src.dash_app.components.ag_grid import create_ag_grid
    tbl = create_ag_grid(
        pos_df, id="portfolio-pnl-explain-ag", title="Position-Level 1D P&L Explain",
        auto_height=len(pos_df) <= 10, height=300, floating_filter=False,
        csv_filename="portfolio_factor_pnl_explain.csv",
    ) if not pos_df.empty else html.Div()
    return html.Div([html.Hr(), html.H5("1D Factor P&L Explain (Greeks + Residual)"), dcc.Graph(figure=wf), tbl], className="mt-3")


def _render_risk_ledger_section(portfolio_id):
    """Render persisted daily risk_metrics KPIs, trend chart, and Snapshot Risk Now control."""
    try:
        from src.data import dao as _r_dao
        from src.risk.portfolio_risk_ledger import compute_portfolio_risk_snapshot, load_risk_metrics_history
        hist = load_risk_metrics_history(_r_dao, int(portfolio_id), limit=90)
        latest = hist.iloc[-1].to_dict() if not hist.empty else compute_portfolio_risk_snapshot(engine, int(portfolio_id))
    except Exception:
        hist, latest = pd.DataFrame(), {}
    sh = latest.get("sharpe_ratio")
    so = latest.get("sortino_ratio")
    mdd = latest.get("max_drawdown")
    tr = latest.get("tail_ratio")
    kpi_row = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("Sharpe (Ann.)", className="text-muted"), html.H5(f"{float(sh):.2f}" if sh is not None and pd.notna(sh) else "N/A", className="mb-0 text-info")])), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("Sortino (Ann.)", className="text-muted"), html.H5(f"{float(so):.2f}" if so is not None and pd.notna(so) else "N/A", className="mb-0 text-primary")])), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("Max Drawdown", className="text-muted"), html.H5(f"{float(mdd)*100:.2f}%" if mdd is not None and pd.notna(mdd) else "N/A", className="mb-0 text-danger")])), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("Tail Ratio (P95/P5)", className="text-muted"), html.H5(f"{float(tr):.2f}" if tr is not None and pd.notna(tr) else "N/A", className="mb-0 text-warning")])), md=3, sm=6),
    ], className="g-2 mb-2")
    chart_node = html.Div()
    if not hist.empty:
        fig = go.Figure()
        x_dates = hist["metric_date"].astype(str).str.slice(0, 10)
        fig.add_trace(go.Scatter(x=x_dates, y=pd.to_numeric(hist["var_95"], errors="coerce"), mode="lines+markers", marker=dict(size=8), name="VaR 95%"))
        fig.add_trace(go.Scatter(x=x_dates, y=pd.to_numeric(hist["cvar_99"], errors="coerce"), mode="lines+markers", marker=dict(size=8), name="CVaR 99%"))
        fig.update_layout(
            title="Persisted Daily Risk Ledger (risk_metrics)", template="plotly_dark",
            height=260, autosize=True, yaxis_title="USD", xaxis=dict(type="category"),
            margin=dict(t=44, b=40, l=55, r=25),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
            plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        )
        chart_node = dcc.Graph(id="portfolio-risk-ledger-graph", figure=fig, style={"width": "100%"}, config={"responsive": True})
    return html.Div([
        dbc.Row([
            dbc.Col(html.H5("Daily Risk Ledger (risk_metrics)", className="mb-0"), md=8),
            dbc.Col(dbc.Button("📸 Snapshot Risk Now", id="portfolio-snapshot-risk-btn", color="info", size="sm", className="float-end"), md=4),
        ], className="align-items-center mb-2"),
        html.Div(id="portfolio-snapshot-risk-status", className="mb-2"),
        kpi_row,
        chart_node,
    ])


@app.callback(
    Output("portfolio-promote-idea-status", "children"),
    Input("portfolio-promote-idea-btn", "n_clicks", allow_optional=True),
    [
        State("portfolio-select", "value"),
        State("portfolio-idea-select", "value", allow_optional=True),
        State("portfolio-idea-qty", "value", allow_optional=True),
    ],
    prevent_initial_call=True,
)
def promote_idea_to_book_callback(n_clicks, portfolio_id, selected_idea, override_qty):
    if not n_clicks or not portfolio_id or not selected_idea or "|" not in str(selected_idea):
        return dash.no_update
    source_table, idea_id = str(selected_idea).split("|", 1)
    try:
        from src.data import dao as _p_dao
        from src.risk.portfolio_risk_ledger import promote_idea_to_portfolio
        res = promote_idea_to_portfolio(
            engine, _p_dao, int(portfolio_id), source_table, idea_id,
            override_quantity=float(override_qty) if override_qty else None,
        )
        color = "success" if res.get("status") == "SUCCESS" else "warning"
        return dbc.Alert(res.get("message", str(res)), color=color, dismissable=True, className="py-2 small mb-0")
    except Exception as exc:
        return dbc.Alert(f"Idea promotion failed: {exc}", color="danger", dismissable=True, className="py-2 small mb-0")


@app.callback(
    Output("portfolio-snapshot-risk-status", "children"),
    Input("portfolio-snapshot-risk-btn", "n_clicks", allow_optional=True),
    [State("portfolio-select", "value")],
    prevent_initial_call=True,
)
def snapshot_risk_metrics_callback(n_clicks, portfolio_id):
    if not n_clicks or not portfolio_id:
        return dash.no_update
    try:
        from src.data import dao as _r_dao
        from src.risk.portfolio_risk_ledger import compute_portfolio_risk_snapshot, persist_risk_metrics
        snap = compute_portfolio_risk_snapshot(engine, int(portfolio_id))
        res = persist_risk_metrics(_r_dao, snap)
        if res.get("status") == "SUCCESS":
            return dbc.Alert(
                f"✅ Saved risk_metrics snapshot ({snap['metric_date']}): VaR95={_fmt_money(snap['var_95'])}, "
                f"CVaR99={_fmt_money(snap['cvar_99'])}, Sharpe={snap['sharpe_ratio']:.2f}.",
                color="success", dismissable=True, className="py-2 small mb-0",
            )
        return dbc.Alert(f"Risk snapshot skipped: {res.get('reason', 'insufficient data')}", color="warning", dismissable=True, className="py-2 small mb-0")
    except Exception as exc:
        return dbc.Alert(f"Risk snapshot failed: {exc}", color="danger", dismissable=True, className="py-2 small mb-0")


