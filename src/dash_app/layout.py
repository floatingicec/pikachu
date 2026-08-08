from datetime import date, timedelta

from dash import html, dcc, Input, Output, callback
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.data import dao
from src.data.access import DataStatus
from src.dash_app.app import app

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
            ("Reference Library", "/ai-reference", "akar-icons:book"),
            ("Quantamental Engine", "/quantamental", "akar-icons:cpu"),
            ("LLM Macro Assistant", "/llm", "akar-icons:chat-dots"),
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
        "value": "system",
        "label": "SYSTEM (DASH-ONLY LINKS)",
        "links": [
            ("PDF Parser", "/pdf-parser", "akar-icons:file"),
            ("Portfolio Manager", "/portfolio", "akar-icons:briefcase"),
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
                ], align="center"),
                html.Div(id="header-datafeed-status", style={"display": "flex", "gap": "6px", "alignItems": "center"}),
            ], align="center", h="100%", justify="space-between"),
        ],
    )

    main = dmc.AppShellMain(
        children=[
            dcc.Loading(
                id="global-loading",
                type="dot",
                color="#00d4ff",
                overlay_style={"visibility": "visible", "filter": "blur(2px)", "backgroundColor": "rgba(0, 0, 0, 0.5)"},
                children=html.Div(id="page-content", style={"padding": "20px"}),
            ),
        ],
    )

    return dmc.MantineProvider(
        forceColorScheme="dark",
        theme={"primaryColor": "cyan"},
        children=[
            dcc.Location(id="url"),
            dcc.Store(id="global-state", storage_type="session"),
            html.Div(id="global-notifications"),
            dmc.AppShell(
                navbar={"width": 255, "breakpoint": "sm"},
                header={"height": 60},
                padding="md",
                children=[header, sidebar, main],
            ),
        ],
    )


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


def _datafeed_status(pathname: str) -> dict[str, object]:
    """Summarize current canonical availability for the global UI chrome.

    The issue registry is deliberately historical: it retains a warning from a
    broad, user-requested analysis until an operator resolves it.  It must not
    make the whole dashboard appear unavailable after a separate, current
    canonical health read has succeeded.  Page-level analyses still surface
    their own quality warnings directly.
    """
    label = _active_view_label(pathname)
    try:
        dao.admin.databases().require_usable()
        dao.admin.browse(
            database="pikachu_v2",
            table="daily_prices",
            limit=1,
        ).require_usable()
        # Heartbeat: check if recent FX data exists. A failure here means
        # data is stale (DEGRADED), not that the system is blocked.
        heartbeat_ok = True
        heartbeat = None
        bbg_ok = True
        wind_ok = True
        
        try:
            from pikachu_dash import get_feed_statuses
            feed_stats = get_feed_statuses()
            bbg_ok = feed_stats.get("Bloomberg", False)
            wind_ok = feed_stats.get("Wind", False)
        except Exception:
            bbg_ok = False
            wind_ok = False

        try:
            heartbeat = dao.market.history(
                symbols=("EUR Curncy",),
                start=date.today() - timedelta(days=7),
                end=date.today(),
                fields=("close_price",),
            )
            heartbeat.require_usable()
            if heartbeat.data is None or heartbeat.data.empty:
                heartbeat_ok = False
        except Exception:
            heartbeat_ok = False
            
        if not heartbeat_ok:
            return {
                "status": "DEGRADED",
                "label": label,
                "coverage": 0.0,
                "issue_count": 1,
                "missing_count": 0,
                "bbg_ok": bbg_ok,
                "wind_ok": wind_ok,
                "message": "Database is reachable but recent market-data heartbeat returned no observations. Data ingestion may be stale.",
            }
            
        return {
            "status": "READY",
            "label": label,
            "coverage": 1.0,
            "issue_count": 0,
            "missing_count": 0,
            "bbg_ok": bbg_ok,
            "wind_ok": wind_ok,
            "message": "Unified DAO is responding normally.",
        }
    except Exception as exc:
        return {
            "status": "BLOCKED",
            "label": label,
            "coverage": 0.0,
            "issue_count": 1,
            "missing_count": 0,
            "bbg_ok": False,
            "wind_ok": False,
            "message": f"Database or service unreachable: {exc}",
        }

    status = {
        DataStatus.VALID: "READY",
        DataStatus.DEGRADED: "DEGRADED",
        DataStatus.INVALID: "BLOCKED",
        DataStatus.UNAVAILABLE: "BLOCKED",
    }[heartbeat.status]
    return {
        "status": status,
        "label": label,
        "coverage": heartbeat.coverage,
        "issue_count": len(heartbeat.warnings),
        "missing_count": len(heartbeat.missing),
        "message": (
            "Canonical data passed active quality checks."
            if status == "READY"
            else "Review active Data Hub quality warnings before using affected analyses."
        ),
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
        style={"backgroundColor": "#1a1b1e", "borderColor": "#2C2E33"},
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
            html.Div(
                id="dash-loading-status-container",
                children=[
                    dcc.Loading(
                        id="global-loading",
                        type="dots",
                        color="#20c997",
                        children=[
                            html.Div(
                                id="loading-indicator-output",
                                children=dmc.Text("Idle", size="xs", c="green", fw=500),
                                style={"padding": "4px"}
                            )
                        ]
                    )
                ],
                style={"marginBottom": "8px", "backgroundColor": "rgba(32, 201, 151, 0.05)", "borderRadius": "4px"}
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
        ]
    )

    return header_children, sidebar_card


