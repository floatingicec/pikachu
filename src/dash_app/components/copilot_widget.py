# -*- coding: utf-8 -*-
"""
copilot_widget.py — Omnipresent AI Copilot Floating Widget & Chat Interface

Renders a floating action button (FAB) in the bottom-right corner of the dashboard.
Clicking opens an interactive drawer powered by LangGraph ReAct agent, displaying active
LLM profile metadata, rich Markdown chat, executed tool badges, interactive Plotly charts,
and quick prompt suggestions. Connected directly to the Dash Action Bus (`dcc.Store`).
Provides persistent multi-session conversation histories, reload hydration, and route context awareness.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple, Union

import dash
from dash import ALL, Input, Output, State, callback, callback_context, dcc, html
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.core.copilot_commands import DESK_COMMAND_SPECS, extract_page_command
from src.core.copilot_context import CopilotContextResolver
from src.core.copilot_graph import run_copilot
from src.core.copilot_session_manager import CopilotSessionManager
from src.core.copilot_ui_tools import UIAction
from src.core.llm_executor import run_bounded_llm
from src.core.llm_profiles import get_active_profile, get_backup_profile


SUGGESTION_CHIPS = [
    ("Navigate to Rates RV", "/rates-rv"),
    ("Take me to Backtesting", "/backtest"),
    ("Backtest USDJPY 3M Carry", "Open the backtester and run a USDJPY 3M carry trade from 2022-01-01 with 2 bps TC"),
    ("Attribution Waterfall", "Plot attribution waterfall for USDJPY 3M carry"),
    ("Show USD/JPY carry", "Show USD/JPY carry"),
    ("Plot SPX 90d", "Plot SPX 90d"),
    ("Open Portfolio", "/portfolio"),
    ("Check Curve Hub", "/curve-hub"),
]


def render_copilot_fab() -> html.Div:
    """Render the fixed-position Floating Action Button (FAB) matching Stitch institutional style."""
    return html.Div(
        id="copilot-fab-container",
        style={
            "position": "fixed",
            "bottom": "18px",
            "right": "18px",
            "zIndex": 99999,
        },
        children=[
            html.Button(
                id="copilot-fab-btn",
                className="stitch-copilot-pill",
                children=[
                    html.Div([
                        DashIconify(icon="akar-icons:thunder", width=15, style={"color": "var(--accent-gold)"}),
                        html.Span(className="pulse-live", style={"position": "absolute", "top": "-2px", "right": "-2px"}),
                    ], style={"position": "relative", "display": "inline-flex", "alignItems": "center"}),
                    html.Span("Copilot", style={"fontFamily": "var(--font-button)", "fontWeight": "var(--fw-button)", "fontSize": "var(--fs-button)", "color": "var(--text-primary)", "letterSpacing": "var(--ls-button)"}),
                    html.Kbd("Ctrl+J", style={"fontFamily": "var(--font-data)", "fontSize": "10px", "padding": "2px 5px", "borderRadius": "3px", "backgroundColor": "var(--bg-tertiary)", "color": "var(--text-muted)", "border": "1px solid var(--border-subtle)"}),
                ],
            ),
        ],
    )


def _render_chat_message(item: Dict[str, Any], idx: int) -> html.Div:
    """Render a single user or assistant chat message bubble."""
    role = item.get("role", "user")
    content = item.get("content", "")
    tool_calls = item.get("tool_calls", [])
    chart_figures = list(item.get("chart_figures") or [])
    if not chart_figures and item.get("chart_figure"):
        chart_figures = [item["chart_figure"]]

    if role == "user":
        return html.Div(
            key=f"msg-{idx}",
            style={
                "display": "flex",
                "justifyContent": "flex-end",
                "marginBottom": "12px",
            },
            children=[
                html.Div(
                    style={
                        "maxWidth": "85%",
                        "backgroundColor": "#1971c2",
                        "color": "#ffffff",
                        "padding": "10px 14px",
                        "borderRadius": "14px 14px 2px 14px",
                        "fontSize": "13px",
                        "lineHeight": "1.4",
                        "wordBreak": "break-word",
                        "boxShadow": "0 2px 8px rgba(0,0,0,0.2)",
                    },
                    children=[
                        html.Div(
                            style={"display": "flex", "alignItems": "center", "gap": "6px", "marginBottom": "4px"},
                            children=[
                                DashIconify(icon="akar-icons:person", width=14),
                                dmc.Text("You", size="xs", fw=700, c="#e7f5ff"),
                            ]
                        ),
                        html.Div(content),
                    ],
                )
            ],
        )
    else:
        # Assistant message
        tool_badges = []
        if tool_calls:
            for tc in tool_calls:
                t_name = tc.get("name", "tool")
                t_args = tc.get("args", {})
                args_str = json.dumps(t_args, ensure_ascii=False) if t_args else ""
                if len(args_str) > 40:
                    args_str = args_str[:37] + "..."
                tool_badges.append(
                    dmc.Badge(
                        f"🛠️ {t_name}({args_str})",
                        size="xs",
                        variant="light",
                        color="cyan",
                        style={"marginRight": "4px", "marginBottom": "4px"},
                    )
                )

        chart_div = None
        if chart_figures:
            chart_div = html.Div(
                style={"marginTop": "8px", "display": "flex", "flexDirection": "column", "gap": "8px"},
                children=[
                    html.Div(
                        key=f"msg-{idx}-chart-{c_idx}",
                        style={"borderRadius": "8px", "overflow": "hidden"},
                        children=[
                            dcc.Graph(
                                figure=fig_obj,
                                config={"displayModeBar": False, "responsive": True},
                                style={"height": "280px"},
                            )
                        ],
                    )
                    for c_idx, fig_obj in enumerate(chart_figures)
                ],
            )

        return html.Div(
            key=f"msg-{idx}",
            style={
                "display": "flex",
                "justifyContent": "flex-start",
                "marginBottom": "14px",
            },
            children=[
                html.Div(
                    style={
                        "maxWidth": "90%",
                        "backgroundColor": "#1a1b1e",
                        "border": "1px solid #2C2E33",
                        "color": "#C1C2C5",
                        "padding": "12px 14px",
                        "borderRadius": "14px 14px 14px 2px",
                        "fontSize": "13px",
                        "lineHeight": "1.4",
                        "wordBreak": "break-word",
                        "boxShadow": "0 2px 8px rgba(0,0,0,0.3)",
                    },
                    children=[
                        html.Div(
                            style={"display": "flex", "alignItems": "center", "gap": "6px", "marginBottom": "6px"},
                            children=[
                                DashIconify(icon="fluent-emoji:robot", width=16),
                                dmc.Text("Pikachu Copilot", size="xs", fw=700, c="#20c997"),
                            ]
                        ),
                        html.Div(tool_badges, style={"display": "flex", "flexWrap": "wrap", "marginBottom": "4px"}) if tool_badges else None,
                        dcc.Markdown(
                            content,
                            dangerously_allow_html=True,
                            style={"fontSize": "13px", "lineHeight": "1.5"},
                        ),
                        chart_div,
                    ],
                )
            ],
        )


def _render_initial_welcome() -> List[html.Div]:
    """Render placeholder state when chat history is empty."""
    return [
        html.Div(
            style={
                "textAlign": "center",
                "padding": "24px 12px",
                "color": "#909296",
            },
            children=[
                DashIconify(icon="fluent-emoji:robot", width=48),
                dmc.Text("Welcome to Pikachu AI Copilot", fw=600, size="sm", mt="xs", c="#FFFFFF"),
                dmc.Text(
                    "Ask quantitative questions, request charts, navigate dashboard views, or run macro analysis.",
                    size="xs",
                    c="#909296",
                    mt=4,
                ),
            ],
        )
    ]


def _render_session_list(
    sessions: List[Dict[str, Any]],
    active_session_id: Optional[str] = None,
) -> List[html.Div]:
    """Render the list of past session cards inside the collapsible sessions panel."""
    if not sessions:
        return [
            html.Div(
                dmc.Text("No past sessions found.", size="xs", c="#909296", ta="center", py="xs"),
                key="empty-sessions",
            )
        ]

    cards: List[html.Div] = []
    for s in sessions:
        sid = s.get("session_id", "")
        title = s.get("title") or "New Chat"
        msg_count = s.get("message_count", 0)
        is_active = (sid == active_session_id)

        card_style = {
            "display": "flex",
            "alignItems": "center",
            "justifyContent": "space-between",
            "padding": "8px 10px",
            "marginBottom": "6px",
            "borderRadius": "6px",
            "cursor": "pointer",
            "backgroundColor": "#25262b" if is_active else "#141517",
            "border": "1px solid #20c997" if is_active else "1px solid #2C2E33",
            "transition": "all 0.15s ease",
        }

        cards.append(
            html.Div(
                id={"type": "copilot-session-card", "session_id": sid},
                key=f"sess-card-{sid}",
                style=card_style,
                children=[
                    html.Div(
                        style={"flex": "1", "minWidth": "0", "marginRight": "8px"},
                        children=[
                            dmc.Text(
                                title,
                                size="xs",
                                fw=600 if is_active else 400,
                                c="#20c997" if is_active else "#C1C2C5",
                                truncate=True,
                            ),
                            dmc.Text(
                                f"{msg_count} message{'s' if msg_count != 1 else ''}",
                                size="10px",
                                c="#909296",
                            ),
                        ],
                    ),
                    dmc.ActionIcon(
                        id={"type": "copilot-session-del", "session_id": sid},
                        variant="subtle",
                        color="red",
                        size="xs",
                        children=[
                            DashIconify(icon="akar-icons:trash-can", width=14),
                        ],
                    ),
                ],
            )
        )
    return cards


def _render_copilot_profile_badges() -> List[Any]:
    """Render live active (and optional backup) LLM profile badges for the Copilot drawer header."""
    active_profile = get_active_profile()
    backup_profile = get_backup_profile()

    provider = str(active_profile.get("provider", "custom")).upper()
    model = active_profile.get("model", "Active Profile")

    badges: List[Any] = [
        dmc.Tooltip(
            label="Active LLM Profile. Click to manage profiles.",
            withArrow=True,
            children=[
                dmc.Anchor(
                    href="/llm-profiles",
                    style={"textDecoration": "none"},
                    children=[
                        dmc.Badge(
                            f"⭐ {provider} / {model}",
                            variant="gradient",
                            gradient={"from": "teal", "to": "lime", "deg": 105},
                            size="sm",
                            style={"cursor": "pointer"},
                        ),
                    ],
                ),
            ],
        ),
    ]
    if backup_profile and backup_profile.get("name") != active_profile.get("name"):
        b_model = backup_profile.get("model", "Backup")
        badges.append(
            dmc.Tooltip(
                label=f"Backup Failover Engine: {backup_profile.get('name')}",
                withArrow=True,
                children=[
                    dmc.Badge(
                        f"🛡️ {b_model}",
                        variant="light",
                        color="blue",
                        size="sm",
                    ),
                ],
            )
        )
    return badges


def render_copilot_drawer(
    initial_sessions: Optional[List[Dict[str, Any]]] = None,
    active_session_id: Optional[str] = None,
    initial_messages: Optional[List[Dict[str, Any]]] = None,
) -> dmc.Drawer:
    """Render the slide-out drawer containing the Copilot chat workspace and session management UI."""
    # Header with active profile metadata and session controls
    header_content = dmc.Group(
        justify="space-between",
        align="center",
        w="100%",
        children=[
            dmc.Group(
                gap="xs",
                align="center",
                children=[
                    DashIconify(icon="fluent-emoji:high-voltage", width=22),
                    dmc.Text("Pikachu AI Copilot", fw=700, size="md", c="#FFFFFF"),
                ],
            ),
            dmc.Group(
                gap="xs",
                children=[
                    dmc.Group(
                        id="copilot-profile-badges",
                        gap="xs",
                        children=_render_copilot_profile_badges(),
                    ),
                    dmc.Button(
                        "+ New Chat",
                        id="copilot-new-chat-btn",
                        size="xs",
                        variant="light",
                        color="teal",
                    ),
                    dmc.Tooltip(
                        label="Toggle Past Sessions",
                        withArrow=True,
                        children=[
                            dmc.ActionIcon(
                                id="copilot-history-toggle-btn",
                                variant="subtle",
                                color="cyan",
                                size="sm",
                                children=[
                                    DashIconify(icon="akar-icons:history", width=16),
                                ],
                            ),
                        ],
                    ),
                    dmc.Tooltip(
                        label="Clear conversation",
                        withArrow=True,
                        children=[
                            dmc.ActionIcon(
                                id="copilot-clear-btn",
                                variant="subtle",
                                color="gray",
                                size="sm",
                                children=[
                                    DashIconify(icon="akar-icons:trash-can", width=16),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        ],
    )

    # Suggestion Chips
    chip_elements = []
    for label, prompt_text in SUGGESTION_CHIPS:
        chip_elements.append(
            dmc.Button(
                label,
                id={"type": "copilot-quick-chip", "prompt": prompt_text},
                size="xs",
                variant="light",
                color="blue",
                radius="xl",
                style={"marginRight": "6px", "marginBottom": "6px", "fontSize": "11px"},
            )
        )

    if initial_sessions is None:
        session_mgr = CopilotSessionManager()
        initial_sessions = session_mgr.list_sessions()
        if initial_sessions and not active_session_id:
            active_session_id = initial_sessions[0]["session_id"]
            first_sess = session_mgr.load_session(active_session_id)
            if first_sess:
                initial_messages = first_sess.get("messages", [])

    if initial_messages:
        initial_chat_children = [_render_chat_message(m, idx) for idx, m in enumerate(initial_messages)]
    else:
        initial_chat_children = _render_initial_welcome()

    return dmc.Drawer(
        id="copilot-drawer",
        opened=False,
        position="right",
        size="520px",
        zIndex=100000,
        title=header_content,
        padding="md",
        styles={
            "content": {
                "backgroundColor": "#141517",
                "color": "#C1C2C5",
                "display": "flex",
                "flexDirection": "column",
                "height": "100vh",
                "maxHeight": "100vh",
                "overflow": "hidden",
            },
            "header": {
                "backgroundColor": "#1a1b1e",
                "borderBottom": "1px solid #2C2E33",
                "padding": "12px 16px",
                "flexShrink": 0,
            },
            "body": {
                "flex": "1 1 0%",
                "minHeight": "0",
                "overflow": "hidden",
                "display": "flex",
                "flexDirection": "column",
                "padding": "12px 16px",
            },
        },
        children=[
            # Collapsible Past Sessions Panel
            dmc.Collapse(
                id="copilot-history-collapse",
                opened=False,
                children=html.Div(
                    id="copilot-sessions-container",
                    style={
                        "maxHeight": "220px",
                        "overflowY": "auto",
                        "padding": "8px",
                        "backgroundColor": "#1a1b1e",
                        "borderRadius": "8px",
                        "border": "1px solid #2C2E33",
                        "marginBottom": "10px",
                    },
                    children=_render_session_list(initial_sessions, active_session_id=active_session_id),
                ),
            ),
            # Suggestion Chips Area
            html.Div(
                id="copilot-chips-container",
                style={"display": "flex", "flexWrap": "wrap", "flexShrink": 0, "marginBottom": "10px"},
                children=chip_elements,
            ),
            # Scrollable chat history
            html.Div(
                id="copilot-chat-history",
                style={
                    "flex": "1 1 0%",
                    "minHeight": "0",
                    "overflowY": "auto",
                    "paddingRight": "6px",
                    "marginBottom": "12px",
                    "display": "flex",
                    "flexDirection": "column",
                },
                children=initial_chat_children,
            ),
            # Chat Input Area
            html.Div(
                style={"flexShrink": 0},
                children=[
                    dcc.Loading(
                        id="copilot-loading",
                        type="dot",
                        color="#20c997",
                        children=[
                            html.Div(
                                style={"display": "flex", "gap": "8px", "alignItems": "center"},
                                children=[
                                    dmc.TextInput(
                                        id="copilot-input",
                                        placeholder="Type a message or instruction (e.g. 'Navigate to Rates RV')...",
                                        style={"flex": "1"},
                                        size="sm",
                                        leftSection=DashIconify(icon="akar-icons:chat-bubble"),
                                    ),
                                    dmc.ActionIcon(
                                        id="copilot-send-btn",
                                        size=36,
                                        radius="md",
                                        variant="filled",
                                        color="cyan",
                                        style={"cursor": "pointer"},
                                        children=[
                                            DashIconify(icon="akar-icons:send", width=18),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        ],
    )


def render_copilot_widget() -> html.Div:
    """Render the full embedded Copilot widget bundle (FAB, Drawer, and Local Stores)."""
    session_mgr = CopilotSessionManager()
    all_sessions = session_mgr.list_sessions()
    first_sid = all_sessions[0]["session_id"] if all_sessions else None
    first_msgs: List[Dict[str, Any]] = []
    if first_sid:
        sess = session_mgr.load_session(first_sid)
        if sess:
            first_msgs = sess.get("messages", [])

    return html.Div(
        id="copilot-widget-container",
        children=[
            dcc.Store(id="copilot-active-session-id", storage_type="local", data=first_sid),
            dcc.Store(id="copilot-chat-store", storage_type="local", data=first_msgs),
            render_copilot_fab(),
            render_copilot_drawer(
                initial_sessions=all_sessions,
                active_session_id=first_sid,
                initial_messages=first_msgs,
            ),
        ],
    )


# ---------------------------------------------------------------------------
# Dash Callbacks for Copilot Interaction, Sessions & Global Action Bus
# ---------------------------------------------------------------------------

@callback(
    Output("copilot-profile-badges", "children"),
    Input("copilot-drawer", "opened"),
    Input("url", "pathname"),
    prevent_initial_call=True,
)
def refresh_copilot_profile_badges(drawer_opened: Optional[bool], pathname: Optional[str], **_kwargs: Any):
    """Refresh active/backup LLM profile badges whenever the drawer opens or route changes."""
    return _render_copilot_profile_badges()


@callback(
    Output("copilot-drawer", "opened"),
    Input("copilot-fab-btn", "n_clicks"),
    State("copilot-drawer", "opened"),
    prevent_initial_call=True,
)
def toggle_copilot_drawer(n_clicks: Optional[int], is_opened: bool, **_kwargs: Any) -> bool:
    """Toggle the Copilot drawer visibility when the FAB is clicked."""
    if n_clicks:
        return not is_opened
    return is_opened


@callback(
    Output("copilot-history-collapse", "opened"),
    Input("copilot-history-toggle-btn", "n_clicks"),
    State("copilot-history-collapse", "opened"),
    prevent_initial_call=True,
)
def toggle_copilot_history(n_clicks: Optional[int], is_opened: bool, **_kwargs: Any) -> bool:
    """Toggle the past sessions collapse panel."""
    if n_clicks:
        return not is_opened
    return is_opened


@callback(
    Output("copilot-chat-history", "children", allow_duplicate=True),
    Output("copilot-chat-store", "data", allow_duplicate=True),
    Output("copilot-active-session-id", "data", allow_duplicate=True),
    Output("copilot-sessions-container", "children", allow_duplicate=True),
    Input("copilot-active-session-id", "data"),
    Input("copilot-drawer", "opened"),
    Input("copilot-new-chat-btn", "n_clicks"),
    Input({"type": "copilot-session-card", "session_id": ALL}, "n_clicks"),
    Input({"type": "copilot-session-del", "session_id": ALL}, "n_clicks"),
    State("copilot-chat-store", "data"),
    prevent_initial_call="initial_duplicate",
)
def hydrate_or_switch_session(
    active_session_id: Optional[str],
    drawer_opened: Optional[bool],
    new_chat_clicks: Optional[int],
    card_clicks: List[Optional[int]],
    del_clicks: List[Optional[int]],
    current_chat_store: Optional[List[Dict[str, Any]]],
    **kwargs
):
    """
    Hydrate active session from disk on initial reload, switch between sessions,
    create new sessions, and delete existing sessions.
    """
    triggered = []
    triggered_id = None
    try:
        from dash import ctx as _dash_ctx
        triggered = _dash_ctx.triggered or []
        triggered_id = _dash_ctx.triggered_id
    except Exception:
        try:
            triggered = dash.callback_context.triggered or []
            triggered_id = getattr(dash.callback_context, "triggered_id", None)
        except Exception:
            pass

    session_mgr = CopilotSessionManager()

    # Case 0: Drawer opened -> ensure active session is hydrated
    if triggered_id == "copilot-drawer":
        if not drawer_opened:
            return dash.no_update, dash.no_update, dash.no_update, dash.no_update
        target_sid = active_session_id
        if not target_sid:
            all_sessions = session_mgr.list_sessions()
            if all_sessions:
                target_sid = all_sessions[0]["session_id"]
        if target_sid:
            session = session_mgr.load_session(target_sid)
            if session:
                msgs = session.get("messages", [])
                rendered = (
                    [_render_chat_message(m, idx) for idx, m in enumerate(msgs)]
                    if msgs
                    else _render_initial_welcome()
                )
                sessions_ui = _render_session_list(
                    session_mgr.list_sessions(), active_session_id=target_sid
                )
                return rendered, msgs, target_sid, sessions_ui
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update

    # Case 1: Initial page load / reload (or store data update)
    if not triggered or (triggered and triggered[0]["prop_id"] == "copilot-active-session-id.data"):
        if active_session_id:
            session = session_mgr.load_session(active_session_id)
            if session:
                msgs = session.get("messages", [])
                rendered = (
                    [_render_chat_message(m, idx) for idx, m in enumerate(msgs)]
                    if msgs
                    else _render_initial_welcome()
                )
                sessions_ui = _render_session_list(
                    session_mgr.list_sessions(), active_session_id=active_session_id
                )
                return rendered, msgs, active_session_id, sessions_ui

        # If no active_session_id or not found on disk, default to latest existing session
        all_sessions = session_mgr.list_sessions()
        if all_sessions:
            first_sid = all_sessions[0]["session_id"]
            first_sess = session_mgr.load_session(first_sid)
            msgs = first_sess.get("messages", []) if first_sess else []
            rendered = (
                [_render_chat_message(m, idx) for idx, m in enumerate(msgs)]
                if msgs
                else _render_initial_welcome()
            )
            sessions_ui = _render_session_list(all_sessions, active_session_id=first_sid)
            return rendered, msgs, first_sid, sessions_ui
        else:
            new_id = session_mgr.create_session()
            sessions_ui = _render_session_list(session_mgr.list_sessions(), active_session_id=new_id)
            return _render_initial_welcome(), [], new_id, sessions_ui

    if triggered_id is None:
        try:
            from dash import ctx as _dash_ctx
            triggered_id = _dash_ctx.triggered_id
        except Exception:
            try:
                triggered_id = getattr(dash.callback_context, "triggered_id", None)
            except Exception:
                pass

    # Case 2: New Chat button clicked
    if triggered_id == "copilot-new-chat-btn":
        new_id = session_mgr.create_session()
        sessions_ui = _render_session_list(session_mgr.list_sessions(), active_session_id=new_id)
        return _render_initial_welcome(), [], new_id, sessions_ui

    # Case 3: Delete session card clicked
    if isinstance(triggered_id, dict) and triggered_id.get("type") == "copilot-session-del":
        del_sid = triggered_id.get("session_id")
        if del_sid:
            session_mgr.delete_session(del_sid)

        # If active session was deleted, switch to latest available session
        remaining = session_mgr.list_sessions()
        if del_sid == active_session_id:
            if remaining:
                next_sid = remaining[0]["session_id"]
                next_sess = session_mgr.load_session(next_sid)
                msgs = next_sess.get("messages", []) if next_sess else []
                rendered = (
                    [_render_chat_message(m, idx) for idx, m in enumerate(msgs)]
                    if msgs
                    else _render_initial_welcome()
                )
                return rendered, msgs, next_sid, _render_session_list(remaining, active_session_id=next_sid)
            else:
                new_id = session_mgr.create_session()
                return _render_initial_welcome(), [], new_id, _render_session_list(
                    session_mgr.list_sessions(), active_session_id=new_id
                )
        else:
            return dash.no_update, dash.no_update, dash.no_update, _render_session_list(
                remaining, active_session_id=active_session_id
            )

    # Case 4: Switch session card clicked
    if isinstance(triggered_id, dict) and triggered_id.get("type") == "copilot-session-card":
        target_sid = triggered_id.get("session_id")
        if target_sid:
            target_sess = session_mgr.load_session(target_sid)
            if not target_sess:
                return dash.no_update, dash.no_update, dash.no_update, dash.no_update
            msgs = target_sess.get("messages", [])
            rendered = (
                [_render_chat_message(m, idx) for idx, m in enumerate(msgs)]
                if msgs
                else _render_initial_welcome()
            )
            sessions_ui = _render_session_list(
                session_mgr.list_sessions(), active_session_id=target_sid
            )
            return rendered, msgs, target_sid, sessions_ui

    return dash.no_update, dash.no_update, dash.no_update, dash.no_update


@callback(
    Output("copilot-chat-history", "children", allow_duplicate=True),
    Output("copilot-chat-store", "data", allow_duplicate=True),
    Output("copilot-input", "value"),
    Output("copilot-ui-action-bus", "data"),
    Output("copilot-active-session-id", "data", allow_duplicate=True),
    Output("copilot-sessions-container", "children", allow_duplicate=True),
    Input("copilot-send-btn", "n_clicks"),
    Input("copilot-input", "n_submit"),
    Input({"type": "copilot-quick-chip", "prompt": ALL}, "n_clicks"),
    Input("copilot-clear-btn", "n_clicks"),
    State("copilot-input", "value"),
    State("copilot-chat-store", "data"),
    State("copilot-active-session-id", "data"),
    State("url", "pathname"),
    State("master-ticker", "value"),
    State("copilot-page-context", "data"),
    prevent_initial_call=True,
)
def handle_copilot_chat(
    send_clicks: Optional[int],
    n_submit: Optional[int],
    chip_clicks: List[Optional[int]],
    clear_clicks: Optional[int],
    input_text: Optional[str],
    chat_history: Optional[List[Dict[str, Any]]],
    active_session_id: Optional[str],
    current_pathname: Optional[str],
    current_ticker: Optional[str],
    page_context: Optional[Dict[str, Any]] = None,
    **_kwargs: Any,
):
    """Handle message submissions, prompt chips, clearing, agent invocation, context resolution, and persistence."""
    triggered = []
    triggered_id_obj = None
    try:
        from dash import ctx as _dash_ctx
        triggered = _dash_ctx.triggered or []
        triggered_id_obj = _dash_ctx.triggered_id
    except Exception:
        try:
            triggered = callback_context.triggered or []
            triggered_id_obj = getattr(callback_context, "triggered_id", None)
        except Exception:
            pass

    if not triggered:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update

    triggered_id = triggered[0]["prop_id"]
    session_mgr = CopilotSessionManager()

    # Ensure valid active session exists
    if not active_session_id or not session_mgr.load_session(active_session_id):
        active_session_id = session_mgr.create_session(
            context={"route": current_pathname, "ticker": current_ticker}
        )

    # Handle Clear Conversation
    if "copilot-clear-btn" in triggered_id:
        session_mgr.clear_session(active_session_id)
        sessions_ui = _render_session_list(session_mgr.list_sessions(), active_session_id=active_session_id)
        return _render_initial_welcome(), [], "", None, active_session_id, sessions_ui

    chat_history = list(chat_history or [])

    # Determine user prompt
    prompt = ""
    if isinstance(triggered_id_obj, dict) and triggered_id_obj.get("type") == "copilot-quick-chip":
        prompt = triggered_id_obj.get("prompt", "")
    elif "copilot-quick-chip" in triggered_id:
        try:
            prop_dict = json.loads(triggered_id.split(".")[0])
            prompt = prop_dict.get("prompt", "")
        except Exception:
            prompt = ""
    else:
        prompt = (input_text or "").strip()

    if not prompt:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update

    # Append user turn
    user_item = {"role": "user", "content": prompt, "timestamp": time.time()}
    chat_history.append(user_item)

    # Format messages for agent run (filter out previous failure messages)
    agent_input_messages = []
    for item in chat_history:
        c = item.get("content", "")
        if c and not c.startswith("An error occurred while executing Copilot:"):
            agent_input_messages.append({
                "role": item.get("role", "user"),
                "content": c,
            })

    # Resolve viewport + active page context for cognitive grounding
    user_context = CopilotContextResolver.resolve_context(
        pathname=current_pathname,
        master_ticker=current_ticker,
        page_state=page_context,
    )

    # Execute Copilot agent inside bounded thread pool with timeout (protects 8-thread Waitress pool)
    try:
        agent_result = run_bounded_llm(
            run_copilot,
            messages=agent_input_messages,
            user_context=user_context,
            timeout_seconds=90.0,
            label="Copilot ReAct agent",
        )
        final_text = agent_result.get("final_response", "Operation completed.")
        ui_actions = agent_result.get("ui_actions", [])
        tool_calls = agent_result.get("tool_calls", [])
    except Exception as exc:
        final_text = f"An error occurred while executing Copilot: {exc}"
        ui_actions = []
        tool_calls = []

    # Collect all emitted chart figures in order
    chart_figures = [
        act.get("payload", {}).get("figure")
        for act in ui_actions
        if isinstance(act, dict) and act.get("action_type") == "chart" and act.get("payload", {}).get("figure")
    ]
    chart_figure = chart_figures[0] if chart_figures else None

    # Append assistant turn
    assistant_item = {
        "role": "assistant",
        "content": final_text,
        "tool_calls": tool_calls,
        "chart_figure": chart_figure,
        "chart_figures": chart_figures,
        "timestamp": time.time(),
    }
    chat_history.append(assistant_item)

    # Persist turns to disk via session_mgr.save_session
    session_mgr.save_session(session_id=active_session_id, messages=chat_history)

    # Render updated chat messages
    rendered_children = [
        _render_chat_message(msg, idx)
        for idx, msg in enumerate(chat_history)
    ]
    sessions_ui = _render_session_list(session_mgr.list_sessions(), active_session_id=active_session_id)

    return rendered_children, chat_history, "", ui_actions, active_session_id, sessions_ui


# ---------------------------------------------------------------------------
# Action Bus Dispatcher Callback
# ---------------------------------------------------------------------------

def _render_page_command_badge(cmd: Dict[str, Any]) -> Any:
    """Render a compact status badge notification showing target desk label and applied params."""
    route = str(cmd.get("target_route") or "").strip().lower()
    spec = DESK_COMMAND_SPECS.get(route)
    label = spec["label"] if spec else route
    params = cmd.get("params") if isinstance(cmd.get("params"), dict) else {}
    param_text = ", ".join(f"{k}={v}" for k, v in params.items()) or "defaults"
    subtab = cmd.get("subtab")
    detail = f"{subtab} · {param_text}" if subtab else param_text
    return dmc.Alert(
        dmc.Group(
            gap="xs",
            children=[
                dmc.Badge(label, color="teal", variant="filled", size="sm"),
                dmc.Text(detail, size="xs"),
            ],
        ),
        title="Copilot Desk Relay",
        color="teal",
        withCloseButton=True,
        mb="sm",
    )


def process_action_bus_payload(
    action_bus_data: Optional[Union[Dict[str, Any], List[Dict[str, Any]]]],
    current_pathname: Optional[str] = None,
    current_master_ticker: Optional[str] = None,
) -> Tuple[Any, Any, Any]:
    """
    Pure logic helper for dispatching actions from the Dash Action Bus.
    Returns (new_pathname, new_notification_children, new_master_ticker).
    """
    if not action_bus_data:
        return dash.no_update, dash.no_update, dash.no_update

    actions: List[Dict[str, Any]] = []
    if isinstance(action_bus_data, list):
        actions = [a for a in action_bus_data if isinstance(a, dict)]
    elif isinstance(action_bus_data, dict):
        actions = [action_bus_data]

    new_pathname = dash.no_update
    new_notification = dash.no_update
    new_master_ticker = dash.no_update

    for act in actions:
        atype = act.get("action_type")
        payload = act.get("payload", {})

        if atype == "navigate":
            target_route = payload.get("route")
            if target_route and target_route != current_pathname:
                new_pathname = target_route

        elif atype == "page_command":
            target_route = str(payload.get("target_route") or "").strip().lower()
            if target_route in DESK_COMMAND_SPECS:
                if target_route != current_pathname and new_pathname is dash.no_update:
                    new_pathname = target_route
                if new_notification is dash.no_update:
                    new_notification = _render_page_command_badge(payload)

        elif atype == "filter":
            target_id = payload.get("component_id")
            val = payload.get("value")
            if target_id == "master-ticker" and val is not None:
                new_master_ticker = str(val)

        elif atype == "alert":
            title = payload.get("title", "Copilot Notification")
            message = payload.get("message", "")
            level = payload.get("level", "info").lower()

            color_map = {
                "info": "blue",
                "success": "teal",
                "warning": "yellow",
                "danger": "red",
                "error": "red",
            }
            alert_color = color_map.get(level, "blue")
            new_notification = dmc.Alert(
                message,
                title=title,
                color=alert_color,
                withCloseButton=True,
                mb="sm",
            )

    return new_pathname, new_notification, new_master_ticker


def extract_page_command_from_action_bus(
    action_bus_data: Optional[Union[Dict[str, Any], List[Dict[str, Any]]]],
) -> Any:
    """Return latest typed page_command payload for a registered desk route, or dash.no_update."""
    cmd = extract_page_command(action_bus_data)
    if cmd is not None:
        route = str(cmd.get("target_route") or "").strip().lower()
        if route in DESK_COMMAND_SPECS:
            return cmd
    return dash.no_update


@callback(
    Output("url", "pathname", allow_duplicate=True),
    Output("global-notifications", "children"),
    Output("master-ticker", "value", allow_duplicate=True),
    Output("copilot-page-command", "data"),
    Input("copilot-ui-action-bus", "data"),
    State("url", "pathname"),
    State("master-ticker", "value"),
    prevent_initial_call=True,
)
def dispatch_action_bus(
    action_bus_data: Optional[Union[Dict[str, Any], List[Dict[str, Any]]]],
    current_pathname: Optional[str],
    current_ticker: Optional[str],
    **_kwargs: Any,
):
    """Dash callback reacting to Action Bus changes to mutate global UI state and dispatch page commands."""
    new_path, new_notif, new_ticker = process_action_bus_payload(
        action_bus_data, current_pathname, current_ticker
    )
    page_cmd = extract_page_command_from_action_bus(action_bus_data)
    return new_path, new_notif, new_ticker, page_cmd
