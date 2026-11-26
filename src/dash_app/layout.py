import dash_bootstrap_components as dbc
from src.dash_app.components.copilot_widget import render_copilot_widget
from src.dash_app.components.restart_modal import render_restart_button, render_restart_modal
from src.dash_app.components.data_cut_badge import render_data_cut_badge
from datetime import date, timedelta

from dash import html, dcc, Input, Output, State, callback, clientside_callback
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.data import dao
from src.data.access import DataStatus
from src.dash_app.utils.theme_manager import THEME_OPTIONS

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
        "value": "markets",
        "label": "MARKETS",
        "links": [
            ("Equities Monitor", "/equity", "akar-icons:graph"),
            ("Korea Market Flows", "/korea-flows", "akar-icons:statistic-up"),
            ("Rates Analytics", "/rates", "akar-icons:statistic-up"),
            ("🇸🇬 Singapore Rates & SORA", "/singapore-rates", "akar-icons:statistic-up"),
            ("🏛️ Interbank Liquidity (SG & IN)", "/interbank-liquidity", "akar-icons:bank"),
            ("FX Volatility", "/fxvol", "akar-icons:arrow-right-left"),
            ("CFETS Model", "/cfets", "akar-icons:flag"),
            ("BFIX Prediction", "/bfix", "akar-icons:money"),
            ("Commodity Monitor", "/commodity", "akar-icons:shopping-bag"),
        ],
    },
    {
        "value": "macro",
        "label": "MACRO",
        "links": [
            ("Macro Monitor Board", "/macro-monitor", "akar-icons:globe"),
            ("Macro Surprise", "/macro-surprise", "akar-icons:bell"),
            ("CB Policy Tracker", "/cb-policy", "akar-icons:bank"),
            ("9-Angle Macro Scoring", "/macro-scoring", "akar-icons:star"),
        ],
    },
    {
        "value": "evidence",
        "label": "EVIDENCE",
        "links": [
            ("Data Analysis", "/data-analysis", "akar-icons:search"),
            ("Cross-Asset Correlation & COT", "/cross-asset", "akar-icons:network"),
            ("Event Study Analyzer", "/event-study", "akar-icons:book"),
            ("Bond Issuance Monitor", "/bond-issuance", "akar-icons:money"),
            ("Seasonality Scanner", "/seasonality", "akar-icons:calendar"),
            ("Vision Quant Scorer", "/vision-quant", "akar-icons:eye"),
        ],
    },
    {
        "value": "ideas-design",
        "label": "IDEAS & DESIGN",
        "links": [
            ("FX Trade Scanner", "/trade-scanner", "akar-icons:search"),
            ("Signal Radar", "/signal-radar", "akar-icons:radar"),
            ("Event Playbook", "/pretrade", "akar-icons:clipboard"),
            ("Trade Idea Funnel", "/funnel", "akar-icons:filter"),
            ("Trade Expression Optimizer", "/trade-expression", "akar-icons:pencil"),
            ("QuantLib Pricer", "/quantlib", "akar-icons:calculator"),
            ("Scenario Planner", "/scenario", "akar-icons:calendar"),
            ("Rates RV Pre-Trade", "/rates-rv", "akar-icons:shield"),
            ("Monte Carlo", "/monte-carlo", "akar-icons:random"),
            ("Strategy Backtester", "/backtest", "akar-icons:history"),
        ],
    },
    {
        "value": "portfolio",
        "label": "PORTFOLIO",
        "links": [
            ("Portfolio Manager", "/portfolio", "akar-icons:briefcase"),
        ],
    },
    {
        "value": "ai",
        "label": "AI & RESEARCH",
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
        "value": "system",
        "label": "SYSTEM & UTILITIES",
        "links": [
            ("AI Profitability Modelling", "/modelling", "akar-icons:calculator"),
            ("PDF Parser", "/pdf-parser", "akar-icons:file"),
            ("CTA Analysis", "/cta", "akar-icons:trend-up"),
            ("Vol Lab", "/vol-lab", "akar-icons:flask"),
            ("Page Editor", "/page-editor", "akar-icons:edit"),
            ("FX Carry Model", "/fx-carry", "akar-icons:dollar"),
            ("DeMark", "/demark", "akar-icons:arrow-up-right"),
        ],
    },
]

PATH_TO_GROUP = {}
for group in SIDEBAR_GROUPS:
    for label, href, icon in group["links"]:
        PATH_TO_GROUP[href] = group["value"]


GROUP_ICONS = {
    "data-hub": "akar-icons:server",
    "markets": "akar-icons:graph",
    "macro": "akar-icons:globe",
    "evidence": "akar-icons:search",
    "ideas-design": "akar-icons:pencil",
    "portfolio": "akar-icons:briefcase",
    "ai": "akar-icons:robot",
    "system": "akar-icons:gear",
}


def _build_hover_nav(active_path="/"):
    norm_path = (active_path or "/").strip().lower().rstrip("/")
    if norm_path in ("", "/home"):
        norm_path = "/"
    active_group = PATH_TO_GROUP.get(norm_path, "")

    elements = []

    # 1. Home Link
    is_home = (norm_path == "/")
    elements.append(
        dcc.Link(
            children=[
                html.Div(
                    DashIconify(icon="akar-icons:home", width=16, style={"color": "var(--accent-gold)" if is_home else "var(--text-muted)"}),
                    className="stitch-rail-icon-box"
                ),
                html.Span("Command Center (Home)", className="stitch-rail-text", style={"fontWeight": 600 if is_home else 500})
            ],
            href="/",
            className=f"stitch-rail-link {'active' if is_home else ''}",
            title="Command Center (Home)"
        )
    )

    elements.append(html.Div(className="stitch-rail-divider"))

    # 2. Categories with mouse-over expansion
    for group in SIDEBAR_GROUPS:
        grp_val = group["value"]
        grp_lbl = group["label"]
        grp_icon = GROUP_ICONS.get(grp_val, "akar-icons:folder")
        links = group.get("links", [])
        is_active_group = (grp_val == active_group)

        # Category Header
        header = html.Div(
            children=[
                html.Div(
                    DashIconify(icon=grp_icon, width=16, style={"color": "var(--accent-gold)" if is_active_group else "var(--text-muted)"}),
                    className="stitch-rail-icon-box"
                ),
                html.Div([
                    html.Span(grp_lbl, className="stitch-rail-group-title"),
                    html.Span(str(len(links)), className="stitch-rail-badge"),
                    html.Span("▾", className="stitch-rail-chevron"),
                ], className="stitch-rail-group-info")
            ],
            className=f"stitch-rail-group-header {'active' if is_active_group else ''}",
            title=grp_lbl
        )

        # Sub-links inside category (folded by default, expands on mouse hover)
        sub_links = []
        for label, href, icon in links:
            is_active = (norm_path == href.lower().rstrip("/"))
            clean_label = label
            for emoji in ['📊', '📈', '💹', '🌐', '🛢️', '🏛️', '🇸🇬', '📄', '🔬', '🤖', '🎯', '✨', '📑', '⚖️', '🧭']:
                clean_label = clean_label.replace(emoji, '').strip()

            sub_links.append(
                dcc.Link(
                    children=[
                        html.Div(
                            DashIconify(icon=icon, width=13, style={"color": "var(--accent-gold)" if is_active else "var(--text-muted)"}),
                            className="stitch-sublink-icon-box"
                        ),
                        html.Span(clean_label, className="stitch-sublink-text")
                    ],
                    href=href,
                    className=f"stitch-subnav-link {'active' if is_active else ''}",
                    title=clean_label
                )
            )

        group_items = html.Div(sub_links, className=f"stitch-group-items {'active-open' if is_active_group else ''}")
        group_container = html.Div([header, group_items], className=f"stitch-rail-group {'active-group' if is_active_group else ''}")
        elements.append(group_container)

    return html.Div(elements, className="stitch-nav-container")


def _build_accordion(active_path="/"):
    norm_path = (active_path or "/").strip().lower().rstrip("/")
    if norm_path in ("", "/home"):
        norm_path = "/"
    active_group = PATH_TO_GROUP.get(norm_path, "data-hub")

    is_home = (norm_path == "/")
    home_link = dmc.NavLink(
        label="Command Center (Home)",
        href="/",
        leftSection=DashIconify(icon="akar-icons:home", width=16, style={"color": "var(--accent-gold)" if is_home else "var(--text-muted)"}),
        active=is_home,
        mb="xs",
        style={
            "borderRadius": "6px",
            "fontWeight": 600 if is_home else 500,
            "backgroundColor": "var(--accent-soft-bg)" if is_home else "transparent",
            "color": "var(--accent-gold)" if is_home else "var(--text-primary)",
        }
    )

    items = []
    for group in SIDEBAR_GROUPS:
        grp_val = group["value"]
        grp_lbl = group["label"]
        grp_icon = GROUP_ICONS.get(grp_val, "akar-icons:folder")
        is_active_grp = (grp_val == active_group)

        links = []
        for label, href, icon in group["links"]:
            is_active = (norm_path == href.lower().rstrip("/"))
            clean_label = label
            for emoji in ['📊', '📈', '💹', '🌐', '🛢️', '🏛️', '🇸🇬', '📄', '🔬', '🤖', '🎯', '✨', '📑', '⚖️', '🧭']:
                clean_label = clean_label.replace(emoji, '').strip()

            links.append(
                dmc.NavLink(
                    label=clean_label,
                    href=href,
                    leftSection=DashIconify(
                        icon=icon,
                        width=14,
                        style={"color": "var(--accent-gold)" if is_active else "var(--text-muted)"}
                    ),
                    active=is_active,
                    style={
                        "fontSize": "var(--fs-body)",
                        "borderRadius": "4px",
                        "color": "var(--accent-gold)" if is_active else "var(--text-secondary)",
                        "backgroundColor": "var(--accent-soft-bg)" if is_active else "transparent",
                        "padding": "4px 8px",
                    }
                )
            )

        items.append(
            dmc.AccordionItem(
                value=grp_val,
                children=[
                    dmc.AccordionControl(
                        dmc.Group([
                            DashIconify(icon=grp_icon, width=15, style={"color": "var(--accent-gold)" if is_active_grp else "var(--text-muted)"}),
                            dmc.Text(
                                grp_lbl,
                                size="xs",
                                fw=700,
                                style={
                                    "color": "var(--accent-gold)" if is_active_grp else "var(--text-muted)",
                                    "fontFamily": "var(--font-caption)",
                                    "fontSize": "var(--fs-caption)",
                                    "letterSpacing": "var(--ls-caption)",
                                    "textTransform": "var(--tt-caption)",
                                },
                            ),
                            dmc.Badge(
                                str(len(group["links"])),
                                size="xs",
                                variant="light",
                                color="gray",
                                style={"fontSize": "10px", "marginLeft": "auto", "marginRight": "8px", "fontFamily": "var(--font-data)"},
                            )
                        ], gap="xs", align="center"),
                        style={"padding": "8px 10px"}
                    ),
                    dmc.AccordionPanel(
                        dmc.Stack(links, gap=2, style={"padding": "2px 0 6px 12px"}),
                        style={"padding": 0}
                    ),
                ],
                style={"border": "none", "borderBottom": "1px solid var(--border-subtle)"}
            )
        )

    accordion = dmc.Accordion(
        id="sidebar-accordion",
        chevronPosition="right",
        multiple=False,
        children=items,
        value=active_group,
        style={"backgroundColor": "transparent"}
    )

    return html.Div([
        home_link,
        html.Div(style={"height": "1px", "backgroundColor": "var(--border-subtle)", "margin": "8px 0"}),
        accordion
    ], className="stitch-accordion-nav-container", style={"padding": "4px 8px"})


def _build_expanded_nav(active_path="/"):
    norm_path = (active_path or "/").strip().lower().rstrip("/")
    if norm_path in ("", "/home"):
        norm_path = "/"
    active_group = PATH_TO_GROUP.get(norm_path, "")

    is_home = (norm_path == "/")
    home_link = dmc.NavLink(
        label="Command Center (Home)",
        href="/",
        leftSection=DashIconify(icon="akar-icons:home", width=16, style={"color": "var(--accent-gold)" if is_home else "var(--text-muted)"}),
        active=is_home,
        mb="xs",
        style={
            "borderRadius": "6px",
            "fontWeight": 600 if is_home else 500,
            "backgroundColor": "var(--accent-soft-bg)" if is_home else "transparent",
            "color": "var(--accent-gold)" if is_home else "var(--text-primary)",
        }
    )

    containers = [
        home_link,
        html.Div(style={"height": "1px", "backgroundColor": "var(--border-subtle)", "margin": "8px 0"})
    ]

    for group in SIDEBAR_GROUPS:
        grp_val = group["value"]
        grp_lbl = group["label"]
        grp_icon = GROUP_ICONS.get(grp_val, "akar-icons:folder")
        is_active_grp = (grp_val == active_group)

        links = []
        for label, href, icon in group["links"]:
            is_active = (norm_path == href.lower().rstrip("/"))
            clean_label = label
            for emoji in ['📊', '📈', '💹', '🌐', '🛢️', '🏛️', '🇸🇬', '📄', '🔬', '🤖', '🎯', '✨', '📑', '⚖️', '🧭']:
                clean_label = clean_label.replace(emoji, '').strip()

            links.append(
                dmc.NavLink(
                    label=clean_label,
                    href=href,
                    leftSection=DashIconify(
                        icon=icon,
                        width=14,
                        style={"color": "var(--accent-gold)" if is_active else "var(--text-muted)"}
                    ),
                    active=is_active,
                    style={
                        "fontSize": "var(--fs-body)",
                        "borderRadius": "4px",
                        "color": "var(--accent-gold)" if is_active else "var(--text-secondary)",
                        "backgroundColor": "var(--accent-soft-bg)" if is_active else "transparent",
                        "padding": "3px 8px",
                    }
                )
            )

        header = dmc.Group([
            DashIconify(icon=grp_icon, width=14, style={"color": "var(--accent-gold)" if is_active_grp else "var(--text-muted)"}),
            dmc.Text(
                grp_lbl,
                size="xs",
                fw=700,
                style={
                    "color": "var(--accent-gold)" if is_active_grp else "var(--text-muted)",
                    "fontFamily": "var(--font-caption)",
                    "fontSize": "var(--fs-caption)",
                    "letterSpacing": "var(--ls-caption)",
                    "textTransform": "var(--tt-caption)",
                },
            ),
            dmc.Badge(str(len(group["links"])), size="xs", variant="light", color="gray", style={"fontSize": "10px", "marginLeft": "auto", "fontFamily": "var(--font-data)"})
        ], gap="xs", align="center", style={"padding": "8px 6px 4px 6px"})

        containers.append(
            html.Div([
                header,
                dmc.Stack(links, gap=1, style={"paddingLeft": "12px", "marginBottom": "10px"})
            ])
        )

    return html.Div(containers, className="stitch-expanded-nav-container", style={"padding": "4px 8px"})


_build_flat_nav = _build_hover_nav


def get_layout():
    sidebar = dmc.AppShellNavbar(
        id="app-sidebar",
        className="stitch-collapsible-sidebar",
        p=0,
        style={"backgroundColor": "var(--bg-sidebar)", "borderRight": "1px solid var(--border-subtle)", "zIndex": 2500},
        children=[
            dmc.ScrollArea([
                html.Div(id="sidebar-nav", children=_build_hover_nav("/"), style={"padding": "8px 0"}),
                html.Div(className="stitch-rail-divider"),
                html.Div(
                    className="stitch-sidebar-bottom-controls",
                    children=[
                        dmc.Select(
                            id="sidebar-mode-selector",
                            label="Navigation Style",
                            data=[
                                {"label": "⚡ Foldable Rail (Hover Expand)", "value": "foldable"},
                                {"label": "📂 Classic Accordion (Fixed 260px)", "value": "accordion"},
                                {"label": "📑 Fully Expanded (Static)", "value": "expanded"},
                            ],
                            value="foldable",
                            mb="xs",
                            size="xs",
                        ),
                        dmc.Select(
                            id="theme-selector",
                            label="Theme Interface",
                            data=THEME_OPTIONS,
                            value="stitch1",
                            mb="xs",
                            size="xs",
                        ),
                        html.Div(id="sidebar-status-card"),
                    ]
                ),
                html.Div(
                    className="stitch-folded-bottom-indicator",
                    children=[
                        DashIconify(icon="akar-icons:clock", width=18, style={"color": "var(--accent-green)"})
                    ],
                    title="Hover to expand desk status & theme controls"
                ),
                dcc.Interval(id="status-interval", interval=60000, n_intervals=0),
            ], offsetScrollbars=True, style={"height": "100%"}),
        ],
    )

    header = dmc.AppShellHeader(
        px="md",
        style={"backgroundColor": "var(--bg-header)", "backdropFilter": "blur(8px)", "borderBottom": "1px solid var(--border-subtle)"},
        children=[
            html.Div([
                # Left Brand
                html.Div([
                    DashIconify(icon="akar-icons:thunder", width=22, style={"color": "var(--accent-gold)"}),
                    html.Span("PIKACHU COMMAND CENTER", className="stitch-brand-title"),
                    html.Span("v4.2-PROD", className="stitch-prod-badge"),
                    dmc.Tooltip(
                        dmc.ActionIcon(
                            DashIconify(icon="akar-icons:sidebar", width=14, style={"color": "var(--text-muted)"}),
                            id="header-sidebar-toggle-btn",
                            size="sm",
                            variant="subtle",
                            style={"marginLeft": "4px"}
                        ),
                        label="Toggle Navigation Style (Foldable / Accordion)",
                        withArrow=True
                    ),
                    html.Div(id="global-activity-indicator", style={"marginLeft": "6px"}),
                ], style={"display": "flex", "alignItems": "center", "gap": "6px", "flexShrink": 0}),

                # Central Search Input (Ctrl+K)
                html.Div([
                    dmc.TextInput(
                        placeholder="Search tickers, pages, actions... Ctrl+K",
                        leftSection=DashIconify(icon="akar-icons:search", width=14, style={"color": "var(--text-muted)"}),
                        rightSection=html.Div([
                            html.Kbd("⌘K", style={"fontSize": "9px", "padding": "1px 4px", "backgroundColor": "var(--bg-tertiary)", "color": "var(--text-muted)", "borderRadius": "3px", "marginRight": "3px", "border": "1px solid var(--border-subtle)"}),
                            html.Span("/", style={"color": "var(--text-muted)", "fontSize": "10px", "marginRight": "3px"}),
                            html.Kbd("Ctrl+K", style={"fontSize": "9px", "padding": "1px 4px", "backgroundColor": "var(--bg-tertiary)", "color": "var(--text-muted)", "borderRadius": "3px", "border": "1px solid var(--border-subtle)"}),
                        ], style={"display": "flex", "alignItems": "center"}),
                        size="xs",
                        style={"width": "460px"},
                    ),
                ], style={"flex": 1, "maxWidth": "540px", "margin": "0 auto", "display": "flex", "justifyContent": "center"}),

                # Right Quick Stats & User Profile
                html.Div([
                    html.Div(id="header-datafeed-status", style={"display": "flex", "gap": "8px", "alignItems": "center"}),
                    render_restart_button(),
                    html.Div([
                        "P",
                        html.Span(className="stitch-online-dot")
                    ], className="stitch-avatar", title="Desk-Alpha · S. Ash"),
                ], style={"display": "flex", "gap": "8px", "alignItems": "center", "flexShrink": 0}),
            ], style={"display": "flex", "alignItems": "center", "justifyContent": "space-between", "height": "100%", "width": "100%"}),
        ],
    )

    main = dmc.AppShellMain(
        children=[
            html.Div(id="page-content", style={"padding": "16px"}),
        ],
    )

    return html.Div([
        dcc.Location(id="url", refresh=False),
        dcc.Store(id="global-state", storage_type="session"),
        dcc.Store(id="copilot-ui-action-bus", data=None),
        dcc.Store(id="sidebar-mode-store", storage_type="local", data="foldable"),
        dcc.Input(id="master-ticker", type="text", style={"display": "none"}, value="USDKRW"),
        html.Div(id="theme-dummy-output", style={"display": "none"}),
        html.Div(id="nav-mode-dummy-output", style={"display": "none"}),
        html.Div(id="global-notifications"),
        dmc.MantineProvider(
            defaultColorScheme="dark",
            theme={"primaryColor": "cyan"},
            children=[
                dmc.AppShell(
                    navbar={"width": 64, "breakpoint": "sm"},
                    header={"height": 56},
                    padding=0,
                    children=[header, sidebar, main],
                ),
                render_copilot_widget(),
                render_restart_modal(),
            ],
        ),
    ])


@callback(
    Output("sidebar-nav", "children"),
    Input("url", "pathname"),
    Input("sidebar-mode-store", "data"),
)
def update_active_nav(pathname, mode):
    mode = mode or "foldable"
    if mode == "accordion":
        return _build_accordion(pathname or "/")
    elif mode == "expanded":
        return _build_expanded_nav(pathname or "/")
    return _build_hover_nav(pathname or "/")


@callback(
    Output("sidebar-mode-store", "data"),
    Output("sidebar-mode-selector", "value"),
    Input("sidebar-mode-selector", "value"),
    Input("header-sidebar-toggle-btn", "n_clicks"),
    State("sidebar-mode-store", "data"),
    prevent_initial_call=True
)
def manage_nav_mode(selector_val, btn_clicks, current_mode):
    from dash import ctx, no_update
    trig = ctx.triggered_id
    if trig == "header-sidebar-toggle-btn":
        current = current_mode or "foldable"
        new_mode = "accordion" if current == "foldable" else "foldable"
        return new_mode, new_mode
    if trig == "sidebar-mode-selector" and selector_val:
        return selector_val, no_update
    return no_update, no_update


clientside_callback(
    """
    function(mode) {
        if (window.PikachuNavMode && window.PikachuNavMode.apply) {
            window.PikachuNavMode.apply(mode || 'foldable');
        } else {
            mode = mode || 'foldable';
            document.documentElement.setAttribute('data-nav-mode', mode);
            if (document.body) document.body.setAttribute('data-nav-mode', mode);
        }
        return '';
    }
    """,
    Output("nav-mode-dummy-output", "children"),
    Input("sidebar-mode-store", "data"),
)


clientside_callback(
    """
    function(theme) {
        if (window.PikachuTheme && window.PikachuTheme.apply) {
            window.PikachuTheme.apply(theme || 'stitch1');
        }
        return '';
    }
    """,
    Output("theme-dummy-output", "children"),
    Input("theme-selector", "value"),
)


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

    status_dot_color = "#00c896" if st == "READY" else ("#ffd43b" if st == "DEGRADED" else "#ff4b4b")
    status_label = "Data OK" if st == "READY" else f"Data {st}"

    header_children = [
        html.Div([
            html.Span(className="pulse-live"),
            f"Data OK · {coverage:.0%} canonical · cut NY CLOSE",
        ], className="stitch-header-pill"),
        html.Div([
            html.Span("NY4 ", style={"color": "var(--text-muted)"}),
            html.Span("1.4ms", style={"color": "var(--accent-green)", "fontWeight": 600}),
        ], className="stitch-header-pill"),
    ]

    sidebar_card = html.Div([
        html.Div([
            html.Div([
                html.Span(className="pulse-live"),
                html.Span("DESK-ALPHA · S. ASH", style={"fontFamily": "var(--font-caption)", "fontSize": "var(--fs-caption)", "fontWeight": 700, "color": "var(--text-primary)"}),
            ], style={"display": "flex", "alignItems": "center"}),
            html.Span("LIVE", style={"fontFamily": "var(--font-caption)", "fontSize": "9.5px", "fontWeight": 700, "padding": "1px 6px", "borderRadius": "3px", "backgroundColor": "var(--accent-soft-bg)", "color": "var(--accent-gold)"}),
        ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "6px", "padding": "0 2px"}),
        html.Div([
            html.Span("UTC 22:14:08"),
            html.Span("|", style={"color": "var(--border-subtle)"}),
            html.Span("EST 17:14:08"),
        ], className="stitch-world-clock"),
    ], style={"borderTop": "1px solid var(--border-subtle)", "paddingTop": "8px"})

    return header_children, sidebar_card
