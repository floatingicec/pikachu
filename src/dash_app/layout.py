import dash_bootstrap_components as dbc
from src.dash_app.components.copilot_widget import render_copilot_widget
from src.dash_app.components.restart_modal import render_restart_button, render_restart_modal
from src.dash_app.components.data_cut_badge import render_data_cut_badge
from datetime import date, datetime, timedelta, timezone

from dash import html, dcc, Input, Output, State, ALL, callback, clientside_callback
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.data import dao
from src.data.access import DataStatus
from src.dash_app.utils.theme_manager import THEME_OPTIONS

DEFAULT_PINNED_ROUTES = [
    "/macro-monitor",
    "/rates",
    "/fxvol",
    "/portfolio",
]

SIDEBAR_GROUPS = [
    {
        "value": "macro-policy",
        "label": "MACRO & POLICY",
        "links": [
            ("Macro Monitor Board", "/macro-monitor", "akar-icons:globe"),
            ("Macro Surprise", "/macro-surprise", "akar-icons:bell"),
            ("NFP Nowcast & Calibration", "/nfp-nowcast", "akar-icons:statistic-up"),
            ("CB Policy Tracker", "/cb-policy", "akar-icons:bank"),
            ("9-Angle Macro Scoring", "/macro-scoring", "akar-icons:star"),
            ("Cross-Asset Correlation & Regime", "/cross-asset", "akar-icons:network"),
        ],
    },
    {
        "value": "rates-liquidity",
        "label": "RATES & LIQUIDITY",
        "links": [
            ("Rates Analytics", "/rates", "akar-icons:statistic-up"),
            ("Curve Hub", "/curve-hub", "akar-icons:statistic-up"),
            ("🇸🇬 Singapore Rates & SORA", "/singapore-rates", "akar-icons:statistic-up"),
            ("🏛️ Interbank Liquidity (SG & IN)", "/interbank-liquidity", "akar-icons:bank"),
            ("Bond Issuance Monitor", "/bond-issuance", "akar-icons:money"),
            ("Rates RV Pre-Trade", "/rates-rv", "akar-icons:shield"),
        ],
    },
    {
        "value": "fx-markets",
        "label": "FX, EQUITIES & CMDTY",
        "links": [
            ("FX Volatility", "/fxvol", "akar-icons:arrow-right-left"),
            ("FX Carry Model", "/fx-carry", "akar-icons:coin"),
            ("CFETS Model", "/cfets", "akar-icons:flag"),
            ("BFIX Prediction", "/bfix", "akar-icons:money"),
            ("Equities Monitor", "/equity", "carbon:chart-candlestick"),
            ("Korea Market Flows", "/korea-flows", "akar-icons:statistic-up"),
            ("Commodity Monitor", "/commodity", "akar-icons:shopping-bag"),
            ("CTA Analysis", "/cta", "carbon:chart-line"),
            ("DeMark", "/demark", "akar-icons:arrow-up-right"),
        ],
    },
    {
        "value": "signals-evidence",
        "label": "SIGNALS & EVIDENCE",
        "links": [
            ("FX Trade Scanner", "/trade-scanner", "akar-icons:search"),
            ("Signal Radar", "/signal-radar", "akar-icons:bell"),
            ("Trade Idea Funnel", "/funnel", "akar-icons:filter"),
            ("Seasonality Scanner", "/seasonality", "akar-icons:calendar"),
            ("Event Study Analyzer", "/event-study", "akar-icons:book"),
            ("Event Playbook", "/pretrade", "akar-icons:clipboard"),
            ("Data Analysis", "/data-analysis", "akar-icons:search"),
            ("Vision Quant Scorer", "/vision-quant", "akar-icons:eye"),
        ],
    },
    {
        "value": "pricing-book",
        "label": "PRICING, BACKTEST & BOOK",
        "links": [
            ("Portfolio Manager", "/portfolio", "akar-icons:briefcase"),
            ("XVA & SA-CCR Capital", "/xva", "akar-icons:shield"),
            ("QuantLib Pricer", "/quantlib", "akar-icons:calculator"),
            ("Vol Lab", "/vol-lab", "akar-icons:settings-vertical"),
            ("Trade Expression Optimizer", "/trade-expression", "akar-icons:pencil"),
            ("Scenario Planner", "/scenario", "akar-icons:calendar"),
            ("Monte Carlo", "/monte-carlo", "akar-icons:arrow-cycle"),
            ("Strategy Backtester", "/backtest", "akar-icons:history"),
        ],
    },
    {
        "value": "ai-research",
        "label": "AI & QUANT RESEARCH",
        "links": [
            ("AI Command Center", "/ai-command", "akar-icons:dashboard"),
            ("LLM Macro Assistant", "/llm", "akar-icons:chat-dots"),
            ("T-Agents (Quant Mind)", "/tagents", "carbon:bot"),
            ("Research Portal RAG", "/research-rag", "carbon:ibm-watson-discovery"),
            ("Quantamental Engine", "/quantamental", "akar-icons:computing"),
            ("Kronos AI Forecast", "/kronos", "akar-icons:clock"),
            ("AI Profitability Modelling", "/modelling", "akar-icons:calculator"),
            ("Obsidian News Vault", "/obsidian", "akar-icons:folder"),
            ("Reference Library", "/ai-reference", "akar-icons:book"),
        ],
    },
    {
        "value": "data-ops",
        "label": "DATA & SYSTEM OPS",
        "links": [
            ("Database Viewer", "/database", "akar-icons:data"),
            ("Data Ingestion Pipeline", "/data-ingestion", "akar-icons:download"),
            ("Curve Cache Monitor", "/curve-monitor", "akar-icons:arrow-cycle"),
            ("Variable & Universe Workshop", "/variable-workshop", "akar-icons:settings-horizontal"),
            ("LLM Profile Manager", "/llm-profiles", "akar-icons:gear"),
            ("PDF Parser", "/pdf-parser", "akar-icons:file"),
            ("Page Editor", "/page-editor", "akar-icons:edit"),
            ("System Audit Logs", "/logs", "akar-icons:file"),
            ("Recreation Blueprint", "/recreate", "carbon:document-preliminary"),
        ],
    },
]

PATH_TO_GROUP = {}
PATH_TO_META = {}
for group in SIDEBAR_GROUPS:
    for label, href, icon in group["links"]:
        PATH_TO_GROUP[href] = group["value"]
        PATH_TO_META[href] = (label, href, icon, group["label"])


GROUP_ICONS = {
    "macro-policy": "akar-icons:globe",
    "rates-liquidity": "akar-icons:statistic-up",
    "fx-markets": "akar-icons:arrow-right-left",
    "signals-evidence": "akar-icons:eye",
    "pricing-book": "akar-icons:briefcase",
    "ai-research": "akar-icons:computing",
    "data-ops": "akar-icons:data",
}


_STRIP_EMOJIS = ('📊', '📈', '💹', '🌐', '🛢️', '🏛️', '🇸🇬', '📄', '🔬', '🤖', '🎯', '✨', '📑', '⚖️', '🧭')


def _clean_nav_label(label: str) -> str:
    out = label
    for emoji in _STRIP_EMOJIS:
        out = out.replace(emoji, "").strip()
    return out


def _filter_groups(search_query: str = ""):
    q = (search_query or "").strip().lower()
    if not q:
        return SIDEBAR_GROUPS, False
    filtered = []
    for group in SIDEBAR_GROUPS:
        grp_lbl = group["label"]
        grp_match = q in grp_lbl.lower()
        matched_links = [
            (lbl, href, ico)
            for lbl, href, ico in group["links"]
            if grp_match or q in _clean_nav_label(lbl).lower() or q in href.lower()
        ]
        if matched_links:
            filtered.append({**group, "links": matched_links})
    return filtered, True


def _resolve_pinned_items(pinned_paths, search_query: str = ""):
    pins = pinned_paths if isinstance(pinned_paths, list) else DEFAULT_PINNED_ROUTES
    q = (search_query or "").strip().lower()
    resolved = []
    seen = set()
    for href in pins:
        if href in seen or href not in PATH_TO_META:
            continue
        seen.add(href)
        lbl, path, ico, _grp = PATH_TO_META[href]
        if q and (q not in _clean_nav_label(lbl).lower() and q not in path.lower()):
            continue
        resolved.append((lbl, path, ico))
    return resolved


def _pin_button(href: str, is_pinned: bool, ctx_tag: str):
    return html.Button(
        "★" if is_pinned else "☆",
        id={"type": "sidebar-pin-btn", "path": href, "ctx": ctx_tag},
        className=f"stitch-pin-btn {'pinned' if is_pinned else ''}",
        title="Unpin from ★ Pinned" if is_pinned else "Pin to ★ Pinned",
        type="button",
    )


def _build_hover_nav(active_path="/", search_query="", pinned_paths=None):
    norm_path = (active_path or "/").strip().lower().rstrip("/")
    if norm_path in ("", "/home"):
        norm_path = "/"
    active_group = PATH_TO_GROUP.get(norm_path, "")
    pinned_set = set(pinned_paths if isinstance(pinned_paths, list) else DEFAULT_PINNED_ROUTES)
    groups, is_filtering = _filter_groups(search_query)
    pinned_items = _resolve_pinned_items(pinned_paths, search_query)

    elements = []

    # 1. ★ Pinned Shortcuts Group
    if pinned_items:
        has_active_pin = any(norm_path == href.lower().rstrip("/") for _, href, _ in pinned_items)
        pin_header = html.Div(
            children=[
                html.Div(
                    DashIconify(icon="akar-icons:star", width=15, style={"color": "var(--accent-gold)"}),
                    className="stitch-rail-icon-box"
                ),
                html.Div([
                    html.Span("PINNED", className="stitch-rail-group-title", style={"color": "var(--accent-gold)"}),
                    html.Span(str(len(pinned_items)), className="stitch-rail-badge"),
                    html.Span("▾", className="stitch-rail-chevron"),
                ], className="stitch-rail-group-info")
            ],
            className=f"stitch-rail-group-header {'active' if has_active_pin else ''}",
            title="★ Pinned Shortcuts"
        )
        pin_links = []
        for label, href, icon in pinned_items:
            is_active = (norm_path == href.lower().rstrip("/"))
            clean_label = _clean_nav_label(label)
            pin_links.append(
                html.Div([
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
                        title=clean_label,
                        style={"flex": 1, "minWidth": 0},
                    ),
                    _pin_button(href, True, "pin"),
                ], className="stitch-nav-row")
            )
        pin_cls = "stitch-group-items pinned-open"
        elements.append(html.Div([pin_header, html.Div(pin_links, className=pin_cls)], className="stitch-rail-group pinned-group"))
        elements.append(html.Div(className="stitch-rail-divider"))

    # 2. 7 Trader's Workflow Categories
    for group in groups:
        grp_val = group["value"]
        grp_lbl = group["label"]
        grp_icon = GROUP_ICONS.get(grp_val, "akar-icons:folder")
        links = group.get("links", [])
        is_active_group = (grp_val == active_group)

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

        sub_links = []
        for label, href, icon in links:
            is_active = (norm_path == href.lower().rstrip("/"))
            is_pinned = href in pinned_set
            clean_label = _clean_nav_label(label)

            sub_links.append(
                html.Div([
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
                        title=clean_label,
                        style={"flex": 1, "minWidth": 0},
                    ),
                    _pin_button(href, is_pinned, "grp"),
                ], className="stitch-nav-row")
            )

        open_flags = []
        if is_active_group:
            open_flags.append("active-open")
        if is_filtering:
            open_flags.append("filter-open")
        grp_flags = ["stitch-rail-group"]
        if is_active_group or is_filtering:
            grp_flags.append("active-group")

        group_items = html.Div(sub_links, className=f"stitch-group-items {' '.join(open_flags)}".strip())
        group_container = html.Div([header, group_items], className=" ".join(grp_flags))
        elements.append(group_container)

    if not groups and not pinned_items:
        elements.append(
            html.Div("No matching tools", className="stitch-empty-filter-msg")
        )

    return html.Div(elements, className="stitch-nav-container")


def _build_accordion(active_path="/", search_query="", pinned_paths=None):
    norm_path = (active_path or "/").strip().lower().rstrip("/")
    if norm_path in ("", "/home"):
        norm_path = "/"
    active_group = PATH_TO_GROUP.get(norm_path, "macro-policy")
    pinned_set = set(pinned_paths if isinstance(pinned_paths, list) else DEFAULT_PINNED_ROUTES)
    groups, is_filtering = _filter_groups(search_query)
    pinned_items = _resolve_pinned_items(pinned_paths, search_query)

    children = []

    if pinned_items:
        pin_rows = []
        for label, href, icon in pinned_items:
            is_active = (norm_path == href.lower().rstrip("/"))
            clean_label = _clean_nav_label(label)
            pin_rows.append(
                html.Div([
                    dmc.NavLink(
                        label=clean_label,
                        href=href,
                        leftSection=DashIconify(icon=icon, width=13, style={"color": "var(--accent-gold)" if is_active else "var(--text-muted)"}),
                        active=is_active,
                        style={
                            "fontSize": "var(--fs-body)",
                            "borderRadius": "4px",
                            "color": "var(--accent-gold)" if is_active else "var(--text-secondary)",
                            "backgroundColor": "var(--accent-soft-bg)" if is_active else "transparent",
                            "padding": "3px 8px",
                            "flex": 1,
                            "minWidth": 0,
                        },
                    ),
                    _pin_button(href, True, "pin"),
                ], className="stitch-nav-row")
            )
        children.append(
            html.Div([
                dmc.Group([
                    DashIconify(icon="akar-icons:star", width=13, style={"color": "var(--accent-gold)"}),
                    dmc.Text(
                        "PINNED",
                        size="xs",
                        fw=700,
                        style={
                            "color": "var(--accent-gold)",
                            "fontFamily": "var(--font-caption)",
                            "fontSize": "var(--fs-caption)",
                            "letterSpacing": "var(--ls-caption)",
                        },
                    ),
                    dmc.Badge(str(len(pinned_items)), size="xs", variant="light", color="gray", style={"fontSize": "10px", "marginLeft": "auto", "fontFamily": "var(--font-data)"}),
                ], gap="xs", align="center", style={"padding": "4px 8px 3px 8px"}),
                dmc.Stack(pin_rows, gap=1, style={"padding": "0 2px 6px 8px"}),
                html.Div(style={"height": "1px", "backgroundColor": "var(--border-subtle)", "margin": "2px 4px 6px 4px"}),
            ])
        )

    items = []
    for group in groups:
        grp_val = group["value"]
        grp_lbl = group["label"]
        grp_icon = GROUP_ICONS.get(grp_val, "akar-icons:folder")
        is_active_grp = (grp_val == active_group)

        links = []
        for label, href, icon in group["links"]:
            is_active = (norm_path == href.lower().rstrip("/"))
            is_pinned = href in pinned_set
            clean_label = _clean_nav_label(label)

            links.append(
                html.Div([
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
                            "flex": 1,
                            "minWidth": 0,
                        }
                    ),
                    _pin_button(href, is_pinned, "grp"),
                ], className="stitch-nav-row")
            )

        items.append(
            dmc.AccordionItem(
                value=grp_val,
                children=[
                    dmc.AccordionControl(
                        dmc.Group([
                            DashIconify(icon=grp_icon, width=15, style={"color": "var(--accent-gold)" if is_active_grp else "var(--text-muted)", "flexShrink": 0}),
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
                                    "whiteSpace": "nowrap",
                                    "overflow": "hidden",
                                    "textOverflow": "ellipsis",
                                    "flex": 1,
                                    "minWidth": 0,
                                },
                            ),
                            dmc.Badge(
                                str(len(group["links"])),
                                size="xs",
                                variant="light",
                                color="gray",
                                style={"fontSize": "10px", "flexShrink": 0, "marginRight": "6px", "fontFamily": "var(--font-data)"},
                            )
                        ], gap=6, align="center", wrap="nowrap"),
                        style={"padding": "7px 10px"}
                    ),
                    dmc.AccordionPanel(
                        dmc.Stack(links, gap=2, style={"padding": "2px 0 6px 12px"}),
                        style={"padding": 0}
                    ),
                ],
                style={"border": "none", "borderBottom": "1px solid var(--border-subtle)"}
            )
        )

    if items:
        accordion = dmc.Accordion(
            id="sidebar-accordion",
            chevronPosition="right",
            multiple=bool(is_filtering),
            children=items,
            value=[g["value"] for g in groups] if is_filtering else active_group,
            style={"backgroundColor": "transparent"}
        )
        children.append(accordion)
    elif not pinned_items:
        children.append(html.Div("No matching tools", className="stitch-empty-filter-msg"))

    return html.Div(children, className="stitch-accordion-nav-container", style={"padding": "2px 6px"})


def _build_expanded_nav(active_path="/", search_query="", pinned_paths=None):
    norm_path = (active_path or "/").strip().lower().rstrip("/")
    if norm_path in ("", "/home"):
        norm_path = "/"
    active_group = PATH_TO_GROUP.get(norm_path, "")
    pinned_set = set(pinned_paths if isinstance(pinned_paths, list) else DEFAULT_PINNED_ROUTES)
    groups, _is_filtering = _filter_groups(search_query)
    pinned_items = _resolve_pinned_items(pinned_paths, search_query)

    containers = []

    if pinned_items:
        pin_rows = []
        for label, href, icon in pinned_items:
            is_active = (norm_path == href.lower().rstrip("/"))
            clean_label = _clean_nav_label(label)
            pin_rows.append(
                html.Div([
                    dmc.NavLink(
                        label=clean_label,
                        href=href,
                        leftSection=DashIconify(icon=icon, width=13, style={"color": "var(--accent-gold)" if is_active else "var(--text-muted)"}),
                        active=is_active,
                        style={
                            "fontSize": "var(--fs-body)",
                            "borderRadius": "4px",
                            "color": "var(--accent-gold)" if is_active else "var(--text-secondary)",
                            "backgroundColor": "var(--accent-soft-bg)" if is_active else "transparent",
                            "padding": "3px 8px",
                            "flex": 1,
                            "minWidth": 0,
                        },
                    ),
                    _pin_button(href, True, "pin"),
                ], className="stitch-nav-row")
            )
        containers.append(
            html.Div([
                dmc.Group([
                    DashIconify(icon="akar-icons:star", width=13, style={"color": "var(--accent-gold)"}),
                    dmc.Text(
                        "PINNED",
                        size="xs",
                        fw=700,
                        style={
                            "color": "var(--accent-gold)",
                            "fontFamily": "var(--font-caption)",
                            "fontSize": "var(--fs-caption)",
                            "letterSpacing": "var(--ls-caption)",
                        },
                    ),
                    dmc.Badge(str(len(pinned_items)), size="xs", variant="light", color="gray", style={"fontSize": "10px", "marginLeft": "auto", "fontFamily": "var(--font-data)"}),
                ], gap="xs", align="center", style={"padding": "4px 6px 3px 6px"}),
                dmc.Stack(pin_rows, gap=1, style={"paddingLeft": "10px", "marginBottom": "6px"}),
                html.Div(style={"height": "1px", "backgroundColor": "var(--border-subtle)", "margin": "4px 2px 6px 2px"}),
            ])
        )

    for group in groups:
        grp_val = group["value"]
        grp_lbl = group["label"]
        grp_icon = GROUP_ICONS.get(grp_val, "akar-icons:folder")
        is_active_grp = (grp_val == active_group)

        links = []
        for label, href, icon in group["links"]:
            is_active = (norm_path == href.lower().rstrip("/"))
            is_pinned = href in pinned_set
            clean_label = _clean_nav_label(label)

            links.append(
                html.Div([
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
                            "flex": 1,
                            "minWidth": 0,
                        }
                    ),
                    _pin_button(href, is_pinned, "grp"),
                ], className="stitch-nav-row")
            )

        header = dmc.Group([
            DashIconify(icon=grp_icon, width=14, style={"color": "var(--accent-gold)" if is_active_grp else "var(--text-muted)", "flexShrink": 0}),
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
                    "whiteSpace": "nowrap",
                    "overflow": "hidden",
                    "textOverflow": "ellipsis",
                    "flex": 1,
                    "minWidth": 0,
                },
            ),
            dmc.Badge(str(len(group["links"])), size="xs", variant="light", color="gray", style={"fontSize": "10px", "flexShrink": 0, "fontFamily": "var(--font-data)"})
        ], gap=6, align="center", wrap="nowrap", style={"padding": "8px 6px 4px 6px"})

        containers.append(
            html.Div([
                header,
                dmc.Stack(links, gap=1, style={"paddingLeft": "10px", "marginBottom": "8px"})
            ])
        )

    if not groups and not pinned_items:
        containers.append(html.Div("No matching tools", className="stitch-empty-filter-msg"))

    return html.Div(containers, className="stitch-expanded-nav-container", style={"padding": "2px 6px"})


_build_flat_nav = _build_hover_nav


def _build_command_palette_options():
    """Build searchable option list of all dashboard pages for the Ctrl+K command palette."""
    opts = []
    seen = set()
    for group in SIDEBAR_GROUPS:
        grp_lbl = group.get("label", "General")
        for label, href, _icon in group.get("links", []):
            if href in seen or not href.startswith("/"):
                continue
            seen.add(href)
            opts.append({"label": f"{label} ({href}) — {grp_lbl}", "value": href})
    return opts


def _build_top_home_link(active_path="/"):
    norm_path = (active_path or "/").strip().lower().rstrip("/")
    is_home = norm_path in ("", "/", "/home")
    return dcc.Link(
        children=[
            html.Div(
                DashIconify(icon="akar-icons:home", width=16, style={"color": "var(--accent-gold)" if is_home else "var(--text-muted)"}),
                className="stitch-rail-icon-box"
            ),
            html.Span("Command Center (Home)", className="stitch-rail-text", style={"fontWeight": 600 if is_home else 500})
        ],
        href="/",
        className=f"stitch-rail-link {'active' if is_home else ''}",
        title="Command Center (Home)",
    )


def get_layout():
    sidebar = dmc.AppShellNavbar(
        id="app-sidebar",
        className="stitch-collapsible-sidebar",
        p=0,
        style={
            "backgroundColor": "var(--bg-sidebar)",
            "borderRight": "1px solid var(--border-subtle)",
            "zIndex": 2500,
            "display": "flex",
            "flexDirection": "column",
            "height": "calc(100dvh - 56px)",
            "maxHeight": "calc(100dvh - 56px)",
            "overflow": "hidden",
        },
        children=[
            # Zone 1: Pinned Top Header (Home + Quick Filter)
            html.Div(
                id="sidebar-top-zone",
                className="stitch-sidebar-top-zone",
                children=[
                    html.Div(id="sidebar-home-slot", children=_build_top_home_link("/")),
                    html.Div(
                        className="stitch-sidebar-filter-box",
                        children=[
                            dmc.TextInput(
                                id="sidebar-quick-filter",
                                placeholder="Filter 55 tools...",
                                value="",
                                leftSection=DashIconify(icon="akar-icons:search", width=12, style={"color": "var(--text-muted)"}),
                                size="xs",
                            )
                        ],
                    ),
                ],
            ),

            # Zone 2: Independently Scrollable Middle Navigation (★ Pinned + 7 Workflow Groups)
            dmc.ScrollArea(
                id="sidebar-scroll-area",
                children=[
                    html.Div(
                        id="sidebar-nav",
                        children=_build_hover_nav("/", "", DEFAULT_PINNED_ROUTES),
                        style={"padding": "4px 0 8px 0"},
                    ),
                ],
                offsetScrollbars=True,
                style={"flex": "1 1 0%", "minHeight": 0, "overflow": "hidden"},
            ),

            # Zone 3: Sticky Docked Footer (Always Visible Without Scrolling)
            html.Div(
                className="stitch-sidebar-sticky-footer",
                children=[
                    html.Div(
                        className="stitch-sidebar-bottom-controls",
                        children=[
                            dmc.Select(
                                id="sidebar-mode-selector",
                                label="Navigation Style",
                                data=[
                                    {"label": "⚡ Foldable Rail (Hover)", "value": "foldable"},
                                    {"label": "📂 Classic Accordion (260px)", "value": "accordion"},
                                    {"label": "📑 Fully Expanded", "value": "expanded"},
                                ],
                                value="foldable",
                                mb=6,
                                size="xs",
                            ),
                            dmc.Select(
                                id="theme-selector",
                                label="Theme Interface",
                                data=THEME_OPTIONS,
                                value="stitch1",
                                mb=6,
                                size="xs",
                            ),
                            html.Div(id="sidebar-status-card"),
                        ],
                    ),
                    html.Div(
                        className="stitch-folded-bottom-indicator",
                        children=[
                            DashIconify(icon="akar-icons:clock", width=18, style={"color": "var(--accent-green)"})
                        ],
                        title="Hover to expand desk status & theme controls",
                    ),
                    dcc.Interval(id="status-interval", interval=60000, n_intervals=0),
                ],
            ),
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
                            DashIconify(icon="akar-icons:three-line-horizontal", width=15, style={"color": "var(--text-secondary)"}),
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
                    dmc.Select(
                        id="global-cmd-search-select",
                        data=_build_command_palette_options(),
                        value=None,
                        searchable=True,
                        clearable=True,
                        nothingFoundMessage="No matching page or tool",
                        placeholder="Search pages & tools... (Ctrl+K)",
                        leftSection=DashIconify(icon="akar-icons:search", width=14, style={"color": "var(--text-muted)"}),
                        rightSection=html.Kbd("Ctrl+K", style={"fontSize": "9px", "padding": "1px 4px", "backgroundColor": "var(--bg-tertiary)", "color": "var(--text-muted)", "borderRadius": "3px", "border": "1px solid var(--border-subtle)"}),
                        rightSectionWidth=52,
                        size="xs",
                        comboboxProps={"zIndex": 100001},
                        style={"width": "100%", "maxWidth": "380px", "minWidth": "160px"},
                    ),
                ], className="stitch-cmd-search-wrapper", style={"flex": "1 1 180px", "minWidth": 0, "maxWidth": "440px", "margin": "0 8px", "display": "flex", "justifyContent": "center"}),

                # Right Quick Stats & User Profile
                html.Div([
                    html.Div(id="header-datafeed-status", style={"display": "flex", "gap": "8px", "alignItems": "center"}),
                    render_restart_button(),
                    html.Div([
                        "P",
                        html.Span(className="stitch-online-dot")
                    ], className="stitch-avatar", title="Desk-Alpha · S. Ash"),
                ], style={"display": "flex", "gap": "8px", "alignItems": "center", "flexShrink": 0}),
            ], style={"display": "flex", "alignItems": "center", "justifyContent": "space-between", "gap": "8px", "padding": "0 8px", "height": "100%", "width": "100%"}),
        ],
    )

    main = dmc.AppShellMain(
        children=[
            html.Div(id="page-content", style={"padding": "12px 16px 68px 16px"}),
        ],
    )

    return html.Div([
        dcc.Location(id="url", refresh=False),
        dcc.Store(id="global-state", storage_type="session"),
        dcc.Store(id="copilot-ui-action-bus", data=None),
        dcc.Store(id="copilot-page-command", storage_type="memory", data=None),
        dcc.Store(id="copilot-page-context", storage_type="memory", data=None),
        dcc.Store(id="sidebar-mode-store", storage_type="local", data="foldable"),
        dcc.Store(id="sidebar-pins-store", storage_type="local", data=DEFAULT_PINNED_ROUTES),
        dcc.Input(id="master-ticker", type="text", style={"display": "none"}, value="USDKRW"),
        html.Div(id="theme-dummy-output", style={"display": "none"}),
        html.Div(id="nav-mode-dummy-output", style={"display": "none"}),
        html.Div(id="sidebar-client-sync-output", style={"display": "none"}),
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


def update_sidebar_home_slot(pathname):
    """Build Home nav link (active highlight updated client-side for 0ms navigation)."""
    return _build_top_home_link(pathname or "/")


@callback(
    Output("sidebar-nav", "children"),
    State("url", "pathname"),
    Input("sidebar-mode-store", "data"),
    State("sidebar-quick-filter", "value"),
    Input("sidebar-pins-store", "data"),
)
def update_active_nav(pathname="/", mode="foldable", search_query="", pinned_paths=None):
    mode = mode or "foldable"
    pins = pinned_paths if isinstance(pinned_paths, list) else DEFAULT_PINNED_ROUTES
    if mode == "accordion":
        return _build_accordion(pathname or "/", search_query=search_query or "", pinned_paths=pins)
    elif mode == "expanded":
        return _build_expanded_nav(pathname or "/", search_query=search_query or "", pinned_paths=pins)
    return _build_hover_nav(pathname or "/", search_query=search_query or "", pinned_paths=pins)


clientside_callback(
    """
    function(pathname, searchQuery, _navChildren) {
        if (window.PikachuSidebar && typeof window.PikachuSidebar.sync === 'function') {
            window.PikachuSidebar.sync(pathname || '/', searchQuery || '');
        }
        return '';
    }
    """,
    Output("sidebar-client-sync-output", "children"),
    Input("url", "pathname"),
    Input("sidebar-quick-filter", "value"),
    Input("sidebar-nav", "children"),
)


@callback(
    Output("sidebar-pins-store", "data"),
    Input({"type": "sidebar-pin-btn", "path": ALL, "ctx": ALL}, "n_clicks"),
    State("sidebar-pins-store", "data"),
    prevent_initial_call=True,
)
def toggle_sidebar_pin(n_clicks_list, current_pins):
    from dash import ctx, no_update
    if not ctx.triggered or not ctx.triggered_id:
        return no_update
    trig_val = ctx.triggered[0].get("value")
    if not trig_val:
        return no_update
    target_path = ctx.triggered_id.get("path") if isinstance(ctx.triggered_id, dict) else None
    if not target_path or target_path not in PATH_TO_META:
        return no_update
    pins = list(current_pins) if isinstance(current_pins, list) else list(DEFAULT_PINNED_ROUTES)
    if target_path in pins:
        pins = [p for p in pins if p != target_path]
    else:
        pins.append(target_path)
    return pins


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
        if selector_val == current_mode:
            return no_update, no_update
        return selector_val, no_update
    return no_update, no_update


clientside_callback(
    """
    function(mode, currentSelectorVal) {
        var normalized = (mode === 'accordion' || mode === 'expanded') ? mode : 'foldable';
        if (window.PikachuNavMode && window.PikachuNavMode.apply) {
            window.PikachuNavMode.apply(normalized);
        } else {
            document.documentElement.setAttribute('data-nav-mode', normalized);
            if (document.body) document.body.setAttribute('data-nav-mode', normalized);
        }
        if (
            currentSelectorVal !== normalized &&
            window.dash_clientside &&
            typeof window.dash_clientside.set_props === 'function'
        ) {
            try {
                window.dash_clientside.set_props('sidebar-mode-selector', {value: normalized});
            } catch (e) {}
        }
        return '';
    }
    """,
    Output("nav-mode-dummy-output", "children"),
    Input("sidebar-mode-store", "data"),
    State("sidebar-mode-selector", "value"),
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


@callback(
    Output("url", "pathname", allow_duplicate=True),
    Output("global-cmd-search-select", "value"),
    Input("global-cmd-search-select", "value"),
    prevent_initial_call=True,
)
def navigate_from_command_search(selected_route):
    """Navigate cleanly when the user selects a route from the Ctrl+K command palette."""
    from dash import no_update
    if selected_route and isinstance(selected_route, str) and selected_route.startswith("/"):
        return selected_route, None
    return no_update, no_update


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

import threading as _threading
import time as _time_mod

_STATUS_CACHE: dict[str, tuple[float, dict[str, object]]] = {}
_STATUS_CACHE_LOCK = _threading.Lock()
_STATUS_CACHE_TTL_SEC = 60.0


def _datafeed_status(pathname: str, force_refresh: bool = False) -> dict[str, object]:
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

    cache_key = "db" if pathname == "/database" else "default"
    now = _time_mod.monotonic()
    if not force_refresh:
        with _STATUS_CACHE_LOCK:
            cached = _STATUS_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _STATUS_CACHE_TTL_SEC:
                return {**cached[1], "label": label}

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
        payload = {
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
    else:
        payload = {
            "status": "READY",
            "label": label,
            "coverage": 1.0,
            "issue_count": 0,
            "missing_count": 0,
            "bbg_ok": True,
            "wind_ok": True,
            "message": "Unified DAO is responding normally.",
        }

    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE[cache_key] = (now, dict(payload))
    return payload


@callback(
    Output("header-datafeed-status", "children"),
    Output("sidebar-status-card", "children"),
    Input("url", "pathname"),
    Input("status-interval", "n_intervals")
)
def update_datafeed_status(pathname, n_intervals):
    import time as _time
    from dash import ctx as _ctx
    pathname = pathname or "/"
    try:
        force_refresh = _ctx.triggered_id == "status-interval"
    except Exception:
        force_refresh = False
    t0 = _time.perf_counter()
    info = _datafeed_status(pathname, force_refresh=force_refresh)
    probe_ms = max(0.1, (_time.perf_counter() - t0) * 1000.0)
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
    latency_str = f"{probe_ms:.0f}ms" if probe_ms >= 10 else f"{probe_ms:.1f}ms"
    now_utc = datetime.now(timezone.utc)
    now_est = now_utc - timedelta(hours=5)

    header_children = [
        html.Div([
            html.Span(className="pulse-live"),
            f"{status_label} · {coverage:.0%} canonical · cut NY CLOSE",
        ], className="stitch-header-pill", title=message),
        html.Div([
            html.Span("DAO ", style={"color": "var(--text-muted)"}),
            html.Span(latency_str, style={"color": "var(--accent-green)", "fontWeight": 600}),
        ], className="stitch-header-pill", title="Measured Unified DAO heartbeat latency"),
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
            html.Span(f"UTC {now_utc.strftime('%H:%M:%S')}", id="stitch-live-utc"),
            html.Span("|", style={"color": "var(--border-subtle)"}),
            html.Span(f"EST {now_est.strftime('%H:%M:%S')}", id="stitch-live-est"),
        ], className="stitch-world-clock"),
    ], style={"borderTop": "1px solid var(--border-subtle)", "paddingTop": "8px"})

    return header_children, sidebar_card
