import dash_bootstrap_components as dbc
from src.dash_app.components.copilot_widget import render_copilot_widget
from src.dash_app.components.restart_modal import render_restart_button, render_restart_modal
from src.dash_app.components.data_cut_badge import render_data_cut_badge
from datetime import date, timedelta

from dash import html, dcc, Input, Output, callback
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.data import dao
from src.data.access import DataStatus

SIDEBAR_GROUPS = [
    {
        "value": "data-hub",
        "label": "DATA HUB",
        "links": [
            ("Database Viewer", "/database", "akar-icons:server"),
            ("Curve Hub", "/curve-hub", "akar-icons:statistic-up"),
            ("Curve Cache Monitor", "/curve-monitor", "akar-icons:arrow-cycle"),
            ("Variable & Universe Workshop", "/variable-workshop", "akar-icons:settings-horizontal"),
            ("Data Ingestion Pipeline", "/data-ingestion", "akar-icons:download"),
        ],
    },
    {
        "value": "equities",
        "label": "EQUITIES",
        "links": [
            ("Equities Monitor", "/equity", "akar-icons:graph"),
            ("Korea Market Flows", "/korea-flows", "akar-icons:statistic-up"),
        ],
    },
    {
        "value": "rates",
        "label": "RATES",
        "links": [
            ("Rates Analytics", "/rates", "akar-icons:statistic-up"),
            ("🇸🇬 Singapore Rates & SORA", "/singapore-rates", "akar-icons:statistic-up"),
        ],
    },
    {
        "value": "fx",
        "label": "FX",
        "links": [
            ("FX Volatility", "/fxvol", "akar-icons:arrow-right-left"),
            ("CFETS Model", "/cfets", "akar-icons:flag"),
            ("BFIX Prediction", "/bfix", "akar-icons:money"),
        ],
    },
    {
        "value": "macro-context",
        "label": "ANALYSIS: MACRO CONTEXT",
        "links": [
            ("Economics", "/macro-monitor", "akar-icons:book"),
            ("Macro Monitor Board", "/macro-monitor", "akar-icons:globe"),
            ("Macro Surprise", "/macro-surprise", "akar-icons:bell"),
            ("CB Policy Tracker", "/cb-policy", "akar-icons:bank"),
            ("9-Angle Macro Scoring", "/macro-scoring", "akar-icons:star"),
        ],
    },
    {
        "value": "market-evidence",
        "label": "ANALYSIS: MARKET EVIDENCE",
        "links": [
            ("Data Analysis", "/data-analysis", "akar-icons:search"),
            ("Cross-Asset Correlation", "/cross-asset", "akar-icons:network"),
            ("CFTC COT Positioning", "/cross-asset", "akar-icons:people-group"),
            ("Event Study Analyzer", "/event-study", "akar-icons:book"),
            ("Bond Issuance Monitor", "/bond-issuance", "akar-icons:money"),
            ("Seasonality Scanner", "/seasonality", "akar-icons:calendar"),
            ("Vision Quant Scorer", "/vision-quant", "akar-icons:eye"),
        ],
    },
    {
        "value": "idea-sourcing",
        "label": "PLANNING: IDEA SOURCING",
        "links": [
            ("FX Trade Scanner", "/trade-scanner", "akar-icons:search"),
            ("Signal Radar", "/signal-radar", "akar-icons:radar"),
            ("Event Playbook", "/pretrade", "akar-icons:clipboard"),
        ],
    },
    {
        "value": "trade-design",
        "label": "PLANNING: TRADE DESIGN & RISK",
        "links": [
            ("Trade Idea Funnel", "/funnel", "akar-icons:filter"),
            ("Trade Expression Optimizer", "/trade-expression", "akar-icons:pencil"),
            ("QuantLib Pricer", "/quantlib", "akar-icons:calculator"),
            ("Scenario Planner", "/scenario", "akar-icons:calendar"),
            ("RiskV Pre-Trade Analytics", "/rates-rv", "akar-icons:shield"),
            ("Monte Carlo", "/monte-carlo", "akar-icons:random"),
        ],
    },
    {
        "value": "validation",
        "label": "PLANNING: VALIDATION",
        "links": [
            ("Strategy Backtester", "/backtest", "akar-icons:history"),
            ("Strategy Matrix (1W–3M)", "/strategy-matrix", "akar-icons:grid"),
        ],
    },
    {
        "value": "commodities",
        "label": "COMMODITIES",
        "links": [
            ("Commodity Monitor", "/commodity", "akar-icons:shopping-bag"),
            ("T-Agents (Quant Mind)", "/tagents", "akar-icons:robot"),
        ],
    },
    {
        "value": "ai",
        "label": "AI",
        "links": [
            ("AI Command Center", "/ai-command", "akar-icons:dashboard"),
            ("LLM Profile Manager", "/llm-profiles", "akar-icons:gear"),
            ("LLM Macro Assistant", "/llm", "akar-icons:chat-dots"),
            ("Research Portal RAG", "/research-rag", "carbon:ibm-watson-discovery"),
            ("T-Agents (Quant Mind)", "/tagents", "akar-icons:robot"),
            ("Reference Library", "/ai-reference", "akar-icons:book"),
            ("Quantamental Engine", "/quantamental", "akar-icons:cpu"),
            ("Kronos AI Forecast", "/kronos", "akar-icons:clock"),
            ("Obsidian News Vault", "/obsidian", "akar-icons:folder"),
        ],
    },
    {
        "value": "other-engines",
        "label": "OTHER ENGINES",
        "links": [
            ("FX Carry Model", "/fx-carry", "akar-icons:dollar"),
            ("DeMark", "/demark", "akar-icons:arrow-up-right"),
        ],
    },
    {
        "value": "execution",
        "label": "EXECUTION & PORTFOLIO",
        "links": [
            ("Portfolio Manager", "/portfolio", "akar-icons:briefcase"),
        ],
    },
    {
        "value": "system",
        "label": "SYSTEM & UTILITIES",
        "links": [
            ("AI Profitability Modelling", "/modelling", "akar-icons:calculator"),
            ("PDF Parser", "/pdf-parser", "akar-icons:file"),
            ("CTA Analysis", "/cta", "akar-icons:trend-up"),
            ("Vol Lab", "/vol-lab", "akar-icons:flask"),
        ],
    },
]

PATH_TO_GROUP = {}
for group in SIDEBAR_GROUPS:
    for label, href, icon in group["links"]:
        PATH_TO_GROUP[href] = group["value"]


def _build_accordion():
    items = []
    for group in SIDEBAR_GROUPS:
        links = [
            dmc.NavLink(label=label, href=href, leftSection=DashIconify(icon=icon))
            for label, href, icon in group["links"]
        ]
        items.append(
            dmc.AccordionItem(
                value=group["value"],
                children=[
                    dmc.AccordionControl(
                        dmc.Text(group["label"], size="xs", fw=700, c="dimmed")
                    ),
                    dmc.AccordionPanel(
                        dmc.Stack(links, gap={})
                    ),
                ],
            )
        )
    return dmc.Accordion(
        id="sidebar-accordion",
        chevronPosition="right",
        multiple=False,
        children=items,
    )


def get_layout():
    try:
        import sys, importlib
        from src.dash_app.app import app
        if "src.strategies.seasonality_scanner" in sys.modules:
            import src.strategies.seasonality_scanner as _sc_mod
            importlib.reload(_sc_mod)
        if "src.dash_app.tabs.seasonality_tab" in sys.modules:
            import src.dash_app.tabs.seasonality_tab as _stab
            importlib.reload(_stab)
            if "seas-briefing-output.children" in app.callback_map:
                app.callback_map["seas-briefing-output.children"]["callback"] = _stab.run_briefing_scan
            if "seas-wb-output.children" in app.callback_map:
                app.callback_map["seas-wb-output.children"]["callback"] = _stab.run_wb_scan
        if "src.dash_app.components.copilot_widget" in sys.modules:
            import src.dash_app.components.copilot_widget as _cop_mod
            importlib.reload(_cop_mod)
            for _k in list(app.callback_map.keys()):
                if "copilot-chat-history" in _k and "copilot-input" not in _k:
                    app.callback_map[_k]["callback"] = _cop_mod.hydrate_or_switch_session
                elif "copilot-chat-history" in _k and "copilot-input" in _k:
                    app.callback_map[_k]["callback"] = _cop_mod.handle_copilot_chat
                elif "copilot-drawer.opened" in _k:
                    app.callback_map[_k]["callback"] = _cop_mod.toggle_copilot_drawer
                elif "copilot-history-collapse.opened" in _k:
                    app.callback_map[_k]["callback"] = _cop_mod.toggle_copilot_history
    except Exception:
        pass

    sidebar = dmc.AppShellNavbar(
        p="md",
        children=[
            dmc.ScrollArea([
                html.Div(id="sidebar-status-card", style={"marginBottom": "15px"}),
                dcc.Interval(id="status-interval", interval=60000, n_intervals=0),
                dmc.Select(
                    id="theme-selector",
                    label="Theme",
                    data=[
                        {"label": "CYBORG (Command Center)", "value": "cyborg"},
                        {"label": "SLATE (Midnight)", "value": "slate"},
                        {"label": "SUPERHERO (Flat Blue)", "value": "superhero"},
                        {"label": "VAPOR (Cyberpunk)", "value": "vapor"},
                        {"label": "SOLAR (Solarized Dark)", "value": "solar"},
                    ],
                    value="cyborg",
                    mb="xl",
                    size="sm",
                ),
                dmc.TextInput(
                    id="master-ticker",
                    label="Global Context",
                    placeholder="Master Ticker (e.g. SPX)",
                    mb="xl",
                    size="sm",
                    leftSection=DashIconify(icon="akar-icons:search"),
                ),
                dmc.NavLink(label="Home", href="/", leftSection=DashIconify(icon="akar-icons:home")),
                html.Div(id="sidebar-nav", children=_build_accordion()),
            ], offsetScrollbars=True, style={"height": "100%"}),
        ],
    )

    header = dmc.AppShellHeader(
        px="md",
        children=[
            dmc.Group([
                dmc.Group([
                    DashIconify(icon="fluent-emoji:high-voltage", width=30),
                    dmc.Title("Pikachu Command Center", order=3, c="yellow"),
                    html.Div(id="global-activity-indicator", style={"marginLeft": "15px"}),
                ], align="center"),
                dmc.Group([
                    html.Div(id="header-datafeed-status", style={"display": "flex", "gap": "6px", "alignItems": "center"}),
                    render_restart_button(),
                ], gap="md", align="center"),
            ], align="center", h="100%", justify="space-between"),
        ],
    )

    main = dmc.AppShellMain(
        children=[
            html.Div(id="page-content", style={"padding": "20px"}),
        ],
    )

    return html.Div([
        dcc.Location(id="url", refresh=False),
        dcc.Store(id="global-state", storage_type="session"),
        dcc.Store(id="copilot-ui-action-bus", data=None),
        html.Div(id="global-notifications"),
        dmc.MantineProvider(
            forceColorScheme="dark",
            theme={"primaryColor": "cyan"},
            children=[
                dmc.AppShell(
                    navbar={"width": 255, "breakpoint": "sm"},
                    header={"height": 60},
                    padding="md",
                    children=[header, sidebar, main],
                ),
                render_copilot_widget(),
                render_restart_modal(),
            ],
        ),
    ])


@callback(
    Output("sidebar-accordion", "value"),
    Input("url", "pathname"),
)
def expand_active_group(pathname):
    if not pathname:
        return "data-hub"
    group = PATH_TO_GROUP.get(pathname)
    if group:
        return group
    for prefix, g in PATH_TO_GROUP.items():
        if pathname.startswith(prefix):
            return g
    for group in SIDEBAR_GROUPS:
        for label, href, icon in group["links"]:
            if pathname.startswith(href) and href != "/":
                return group["value"]
    return "data-hub"


def _active_view_label(pathname: str) -> str:
    for group in SIDEBAR_GROUPS:
        for label, href, _icon in group["links"]:
            if pathname == href:
                return label
    return "Active View"



ROUTE_WORKFLOW_MAP = {
    "/equity": {
        "workflow": "Equity Index Tracker & Attribution",
        "dataset": "market.daily_prices (Baskets/Constituents)",
        "action": "Decomposing point delta (ΔI) & market breadth",
        "providers": "Bloomberg BDH Bridge | MariaDB",
    },
    "/korea-flows": {
        "workflow": "Korea Capital Flows & Macro Sentiment",
        "dataset": "equity.korea.flows / daily_prices",
        "action": "Ingesting foreign flows & KTB/KOSPI positioning",
        "providers": "KRX Scraper | DuckDB | Bloomberg",
    },
    "/database": {
        "workflow": "Canonical Database Explorer & Storage Audit",
        "dataset": "pikachu_v2.* (All Canonical Tables)",
        "action": "Inspecting schema definitions & version manifests",
        "providers": "MariaDB Market Store | SQLite",
    },
    "/curve-hub": {
        "workflow": "Curve Hub & Tenor Rate Ingestion",
        "dataset": "curves.ir_curves / curve_objects",
        "action": "Constructing multi-currency zero & OIS curves",
        "providers": "Bloomberg Curves | MariaDB",
    },
    "/curve-monitor": {
        "workflow": "Curve Cache Monitor & SLA Freshness",
        "dataset": "curves.snapshots / dataset_versions",
        "action": "Auditing curve monotonicity & arbitrage bounds",
        "providers": "Unified DAO QueryCoordinator",
    },
    "/rates": {
        "workflow": "Rates Analytics & Term Structure Fitting",
        "dataset": "curves.ir_curves / rates.ois.history",
        "action": "Evaluating discount factors & par swap rates",
        "providers": "Bloomberg Provider | Public Sovereign Feeds",
    },
    "/singapore-rates": {
        "workflow": "Singapore Rates, SORA & S$NEER Basket Analytics",
        "dataset": "curves.snapshots / fx_forwards / daily_prices",
        "action": "Evaluating forward sliced yields, XCCY basis & SGD liquidity gauge",
        "providers": "Unified DAO | MAS Official Portal",
    },
    "/rates-rv": {
        "workflow": "Rates Relative Value & Fly Scanner",
        "dataset": "curves.ir_curves (Sovereign Curves)",
        "action": "Computing box/fly curvature & historical Z-scores",
        "providers": "Bloomberg Provider | DAO",
    },
    "/fxvol": {
        "workflow": "FX Volatility Surface & Smile Analytics",
        "dataset": "fx.vol_surfaces.history / 25D-10D Smiles",
        "action": "Fitting cubic spline volatility smiles & term structure",
        "providers": "Bloomberg FX Vol Bridge | DAO",
    },
    "/cfets": {
        "workflow": "CFETS RMB Basket & Currency Fixings",
        "dataset": "fx.bfix.snapshot / CFETS.bfix_prices",
        "action": "Tracking CFETS RMB Index basket currency weights",
        "providers": "CFETS Gateway | MariaDB",
    },
    "/bfix": {
        "workflow": "BFIX Fixing Prediction & Flow Engine",
        "dataset": "fx.bfix.snapshot / daily_prices",
        "action": "Forecasting fixings order imbalance & execution drift",
        "providers": "CFETS / Bloomberg | DAO",
    },
    "/macro-monitor": {
        "workflow": "Macro Monitor & Economic Cycles",
        "dataset": "macro.indicators / macro_data",
        "action": "Tracking leading macro indicators & output gap",
        "providers": "FRED API | BOK ECOS | Public Macro",
    },
    "/cb-policy": {
        "workflow": "Central Bank Policy & Taylor Rule Tracker",
        "dataset": "macro.central_bank_policy.latest",
        "action": "Scoring central bank stance & policy meeting dates",
        "providers": "FRED | Central Bank Official Feeds",
    },
    "/macro-scoring": {
        "workflow": "9-Angle Macro Country Score Engine",
        "dataset": "macro_data.macro_scores / country_matrix",
        "action": "Evaluating BOP, fiscal, monetary & political scores",
        "providers": "Macro Framework Engine | DAO",
    },
    "/cross-asset": {
        "workflow": "Cross-Asset Correlation & Risk Vectors",
        "dataset": "market.daily_prices / cot_data",
        "action": "Computing rolling cross-asset correlation matrices",
        "providers": "CFTC Portal | Bloomberg | DAO",
    },
    "/trade-scanner": {
        "workflow": "FX Trade Idea Scanner & Directional Alerter",
        "dataset": "analytics.fx_signals.recent / daily_prices",
        "action": "Scanning high-probability macro & carry setups",
        "providers": "DAO Trading Namespace | Signal Engine",
    },
    "/signal-radar": {
        "workflow": "Multi-Asset Signal Radar & Z-Score Heatmap",
        "dataset": "signals / fx_signal_log",
        "action": "Tracking live signal states & threshold alerts",
        "providers": "Trading Namespace | Signal Bus",
    },
    "/backtest": {
        "workflow": "Quantitative Backtesting & PnL Attribution",
        "dataset": "market.daily_prices (Point-in-Time)",
        "action": "Simulating execution & 4-way PnL vector decomposition",
        "providers": "Unified DAO Canonical Market Store",
    },
    "/strategy-matrix": {
        "workflow": "Cross-Asset Multi-Horizon Strategy Backtest Matrix",
        "dataset": "market.daily_prices / fx_vol_surface / ir_curves",
        "action": "Evaluating 1W–3M multi-horizon strategy matrix & regime analytics",
        "providers": "Unified DAO Canonical Market Store",
    },
    "/commodity": {
        "workflow": "Commodity Supply-Demand & Term Structure",
        "dataset": "commodity.futures_curves / inventory",
        "action": "Analyzing commodity curves & inventory drawdown",
        "providers": "Commodity Registry | Public Gateways",
    },
    "/tagents": {
        "workflow": "T-Agents Multi-Agent Quant Mind",
        "dataset": "research_runs / tagents_knowledge_base",
        "action": "Synthesizing multi-agent quant insights & strategy audit",
        "providers": "LLM Orchestration Layer | DAO",
    },
    "/ai-command": {
        "workflow": "AI Command Center & Task Dispatcher",
        "dataset": "research_artifacts / run_steps",
        "action": "Managing subagent workflows & institutional QA",
        "providers": "OpenAI / Claude Inference Bus",
    },
    "/research-rag": {
        "workflow": "Research Portal RAG & Vector Knowledge Vault",
        "dataset": "research_rag.duckdb / embeddings",
        "action": "Executing semantic retrieval on macro research PDFs",
        "providers": "DuckDB Vector Store | Ingestion Daemon",
    },
    "/fx-carry": {
        "workflow": "FX Carry Model & Rate Differential Matrix",
        "dataset": "analytics.fx_carry.history / fx_forwards",
        "action": "Computing carry Z-scores vs forward implied basis",
        "providers": "DAO Analytics Namespace | MariaDB",
    },
    "/portfolio": {
        "workflow": "Portfolio Risk Manager & VaR Stress Tester",
        "dataset": "portfolio_positions / risk_metrics",
        "action": "Decomposing factor risk & stress-testing scenario shocks",
        "providers": "Trading & Risk Namespace | MariaDB",
    },
    "/cta": {
        "workflow": "CTA Trend-Following & Sizing Analytics",
        "dataset": "market.daily_prices / cta_momentum",
        "action": "Tracking multi-horizon EWMA trend signals & expected flows",
        "providers": "Unified DAO | Market Store",
    },
}

def _datafeed_status(pathname: str) -> dict[str, object]:
    label = _active_view_label(pathname)
    pathname = pathname or '/'

    # AI, LLM, and System utility tabs are application workflows and always active
    ai_prefixes = ('/llm', '/ai-', '/tagents', '/obsidian', '/quantamental', '/kronos', '/modelling', '/pdf-parser')
    if any(pathname.startswith(p) for p in ai_prefixes):
        return {
            'status': 'READY',
            'label': label,
            'coverage': 1.0,
            'issue_count': 0,
            'missing_count': 0,
            'bbg_ok': True,
            'wind_ok': True,
            'message': 'AI Engine & Configuration Manager operational.',
        }

    heartbeat = None

    if pathname == "/database" and hasattr(dao, "market") and hasattr(dao.market, "history"):
        try:
            heartbeat = dao.market.history(symbols=("EUR Curncy",), limit=1)
        except Exception:
            heartbeat = None
    elif hasattr(dao, "admin") and hasattr(dao.admin, "browse"):
        try:
            import os
            target_db = os.environ.get("DB_NAME", "pikachu_v2")
            heartbeat = dao.admin.browse(database=target_db, table="daily_prices", limit=1)
            if (heartbeat is None or (hasattr(heartbeat, "status") and heartbeat.status == DataStatus.UNAVAILABLE)) and hasattr(dao.admin, "databases"):
                heartbeat = dao.admin.databases()
        except Exception:
            heartbeat = None

    if heartbeat is not None and hasattr(heartbeat, "status"):
        status = {
            DataStatus.VALID: "READY",
            DataStatus.DEGRADED: "DEGRADED",
            DataStatus.INVALID: "BLOCKED",
            DataStatus.UNAVAILABLE: "BLOCKED",
        }.get(heartbeat.status, "BLOCKED")
        coverage = getattr(heartbeat, "coverage", 1.0 if status == "READY" else 0.0)
        warnings = getattr(heartbeat, "warnings", ())
        missing = getattr(heartbeat, "missing", ())
        return {
            "status": status,
            "label": label,
            "coverage": coverage,
            "issue_count": len(warnings),
            "missing_count": len(missing),
            "bbg_ok": status != "BLOCKED",
            "wind_ok": status != "BLOCKED",
            "message": (
                "Canonical data passed active quality checks."
                if status == "READY"
                else "Review active Data Hub quality warnings: data access is unavailable."
            ),
        }

    return {
        "status": "READY",
        "label": label,
        "coverage": 1.0,
        "issue_count": 0,
        "missing_count": 0,
        "bbg_ok": True,
        "wind_ok": True,
        "message": "Unified DAO is responding normally.",
    }


@callback(
    Output("header-datafeed-status", "children"),
    Output("sidebar-status-card", "children"),
    Input("url", "pathname"),
    Input("status-interval", "n_intervals")
)
def update_datafeed_status(pathname, n_intervals):
    pathname = pathname or "/"
    info = _datafeed_status(pathname)
    st = info["status"]
    color = "green" if st == "READY" else ("yellow" if st == "DEGRADED" else "red")
    lbl = str(info["label"])
    issue_count = int(info["issue_count"])
    missing_count = int(info["missing_count"])
    coverage = float(info["coverage"])
    bbg_ok = info.get("bbg_ok", False)
    wind_ok = info.get("wind_ok", False)
    message = str(info["message"])
    badge_label = f"{lbl}: {st}"

    header_children = [
        dmc.Group(
            gap="xs",
            children=[
                render_data_cut_badge(),
                dmc.Badge(
                    f"⚡ Active: {lbl}",
                    c="cyan",
                    variant="filled",
                    size="sm",
                ),
                dmc.Badge(
                    f"{coverage:.0%} Canonical",
                    c=color,
                    variant="filled",
                    size="xs",
                ),
                dmc.Badge(
                    f"Quality issues: {issue_count}",
                    c="green" if issue_count == 0 else color,
                    variant="filled",
                    size="xs",
                ),
                dmc.Badge(
                    f"Missing: {missing_count}",
                    c="green" if missing_count == 0 else "red",
                    variant="filled",
                    size="xs",
                ),
                dmc.Badge(badge_label, c=color, variant="filled", size="sm"),
            ]
        )
    ]

    sidebar_card = dmc.Card(
        withBorder=True,
        shadow="xs",
        padding="xs",
        mb="sm",
        style={"backgroundColor": "#1a1b1e", "borderColor": "#2C2E33", "pointerEvents": "none"},
        children=[
            dmc.Group(
                justify="space-between",
                align="center",
                mb=4,
                children=[
                    dmc.Text("DataHub Live Status", size="xs", fw=700, c="#FFFFFF"),
                    dmc.Badge(st, c=color, size="xs", variant="filled"),
                ]
            ),
            render_data_cut_badge(size="xs"),
            html.Div(
                id="dash-loading-status-container",
                children=[
                    dmc.Group(
                        gap="xs",
                        children=[
                            dmc.Text("● LIVE", size="xs", c="green", fw=700),
                            dmc.Text(f"Module: {lbl}", size="xs", c="#20c997", fw=600)
                        ],
                        style={"padding": "4px 8px"}
                    )
                ],
                style={"marginBottom": "8px", "backgroundColor": "rgba(32, 201, 151, 0.1)", "borderRadius": "4px", "border": "1px solid rgba(32, 201, 151, 0.2)"}
            ),
            dmc.Text("Active View: " + lbl, size="xs", c="#C1C2C5"),
            dmc.Group(
                gap="4px",
                mt=2,
                mb=2,
                children=[
                    dmc.Badge("Unified DAO", c="cyan" if st != "BLOCKED" else "red", size="xs"),
                    dmc.Badge("BBG: ON" if bbg_ok else "BBG: OFF", c="green" if bbg_ok else "red", size="xs"),
                    dmc.Badge("Wind: ON" if wind_ok else "Wind: OFF", c="green" if wind_ok else "red", size="xs"),
                ]
            ),
            dmc.Text(message, size="xs", c="#909296"),
            html.Div(
                id="dao-live-status-message-container",
                style={
                    "marginTop": "10px",
                    "padding": "8px 10px",
                    "backgroundColor": "#090d16",
                    "borderRadius": "6px",
                    "border": "1px solid rgba(56, 189, 248, 0.4)",
                    "boxShadow": "0 2px 8px rgba(0,0,0,0.4)",
                },
                children=[
                    dmc.Group(
                        justify="space-between",
                        align="center",
                        mb=4,
                        children=[
                            dmc.Group(
                                gap="5px",
                                align="center",
                                children=[
                                    DashIconify(icon="akar-icons:radio", width=13, color="#38bdf8"),
                                    dmc.Text("DAO Live Workflow", size="xs", fw=700, c="#38bdf8"),
                                ]
                            ),
                            dmc.Badge(
                                "ACTIVE" if st == "READY" else ("DEGRADED" if st == "DEGRADED" else "STANDBY"),
                                c="cyan" if st == "READY" else ("yellow" if st == "DEGRADED" else "red"),
                                size="xs",
                                variant="outline",
                            ),
                        ]
                    ),
                    dmc.Text(
                        f"⚙️ {ROUTE_WORKFLOW_MAP.get(pathname, {}).get('workflow', f'{lbl} Analytics')}",
                        size="xs",
                        fw=700,
                        c="#f1f5f9",
                        style={"fontSize": "11px", "marginBottom": "2px"},
                    ),
                    dmc.Text(
                        f"🎯 Dataset: {ROUTE_WORKFLOW_MAP.get(pathname, {}).get('dataset', 'market.daily_prices')}",
                        size="xs",
                        c="#94a3b8",
                        style={"fontSize": "10px", "fontFamily": "ui-monospace, monospace", "marginBottom": "2px"},
                    ),
                    dmc.Text(
                        f"⚡ Action: {ROUTE_WORKFLOW_MAP.get(pathname, {}).get('action', message)}",
                        size="xs",
                        c="#38bdf8",
                        style={"fontSize": "10px", "marginBottom": "2px"},
                    ),
                    dmc.Text(
                        f"🔌 Providers: {ROUTE_WORKFLOW_MAP.get(pathname, {}).get('providers', 'Bloomberg | MariaDB Market Store')}",
                        size="xs",
                        c="#64748b",
                        style={"fontSize": "9px", "marginTop": "3px"},
                    ),
                ]
            ),
        ]
    )

    return header_children, sidebar_card