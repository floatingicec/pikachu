# -*- coding: utf-8 -*-
"""
copilot_widget.py — Omnipresent AI Copilot Floating Widget & Chat Interface

Renders a floating action button (FAB) in the bottom-right corner of the dashboard.
Clicking opens an interactive drawer powered by LangGraph ReAct agent, displaying active
LLM profile metadata, rich Markdown chat, executed tool badges, interactive Plotly charts,
and quick prompt suggestions. Connected directly to the Dash Action Bus (`dcc.Store`).
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple, Union

import dash
from dash import ALL, Input, Output, State, callback, callback_context, dcc, html
import dash_mantine_components as dmc
from dash_iconify import DashIconify

from src.core.copilot_graph import run_copilot
from src.core.copilot_ui_tools import UIAction
from src.core.llm_profiles import get_active_profile, get_backup_profile


SUGGESTION_CHIPS = [
    ("Navigate to Rates RV", "/rates-rv"),
    ("Take me to Backtesting", "/backtest"),
    ("Backtest USDKRW Carry", "Run backtest on USDKRW Carry with 4-hour hedge"),
    ("Attribution Waterfall", "Plot attribution waterfall for USDKRW Carry"),
    ("Show USD/JPY carry", "Show USD/JPY carry"),
    ("Plot SPX 90d", "Plot SPX 90d"),
    ("Open Portfolio", "/portfolio"),
    ("Check Curve Hub", "/curve-hub"),
]


def render_copilot_fab() -> html.Div:
    """Render the fixed-position Floating Action Button (FAB)."""
    return html.Div(
        id="copilot-fab-container",
        style={
            "position": "fixed",
            "bottom": "24px",
            "right": "24px",
            "zIndex": 99999,
        },
        children=[
            dmc.Tooltip(
                label="Open AI Copilot",
                position="left",
                withArrow=True,
                children=[
                    dmc.ActionIcon(
                        id="copilot-fab-btn",
                        size=56,
                        radius="xl",
                        variant="gradient",
                        gradient={"from": "cyan", "to": "yellow", "deg": 45},
                        style={
                            "boxShadow": "0 4px 20px rgba(0, 230, 255, 0.4)",
                            "border": "2px solid rgba(255, 255, 255, 0.2)",
                            "cursor": "pointer",
                        },
                        children=[
                            DashIconify(icon="fluent-emoji:robot", width=32),
                        ],
                    ),
                ],
            ),
        ],
    )


def _render_chat_message(item: Dict[str, Any], idx: int) -> html.Div:
    """Render a single user or assistant chat message bubble."""
    role = item.get("role", "user")
    content = item.get("content", "")
    tool_calls = item.get("tool_calls", [])
    chart_figure = item.get("chart_figure", None)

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
        if chart_figure:
            chart_div = html.Div(
                style={"marginTop": "8px", "borderRadius": "8px", "overflow": "hidden"},
                children=[
                    dcc.Graph(
                        figure=chart_figure,
                        config={"displayModeBar": False, "responsive": True},
                        style={"height": "280px"},
                    )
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


def render_copilot_drawer() -> dmc.Drawer:
    """Render the slide-out drawer containing the Copilot chat workspace."""
    active_profile = get_active_profile()
    backup_profile = get_backup_profile()

    provider = active_profile.get("provider", "custom").upper()
    model = active_profile.get("model", "Active Profile")

    backup_badges = []
    if backup_profile:
        b_model = backup_profile.get("model", "Backup")
        backup_badges.append(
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

    # Header with active profile metadata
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
                ] + backup_badges + [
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

    return dmc.Drawer(
        id="copilot-drawer",
        opened=False,
        position="right",
        size="520px",
        zIndex=100000,
        title=header_content,
        padding="md",
        styles={
            "content": {"backgroundColor": "#141517", "color": "#C1C2C5"},
            "header": {"backgroundColor": "#1a1b1e", "borderBottom": "1px solid #2C2E33", "padding": "12px 16px"},
            "body": {"height": "calc(100vh - 75px)", "display": "flex", "flexDirection": "column", "padding": "12px 16px"},
        },
        children=[
            # Suggestion Chips Area
            html.Div(
                id="copilot-chips-container",
                style={"display": "flex", "flexWrap": "wrap", "marginBottom": "10px"},
                children=chip_elements,
            ),
            # Scrollable chat history
            html.Div(
                id="copilot-chat-history",
                style={
                    "flex": "1",
                    "overflowY": "auto",
                    "paddingRight": "6px",
                    "marginBottom": "12px",
                    "display": "flex",
                    "flexDirection": "column",
                },
                children=_render_initial_welcome(),
            ),
            # Chat Input Area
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
    )


def render_copilot_widget() -> html.Div:
    """Render the full embedded Copilot widget bundle (FAB, Drawer, and Local Stores)."""
    return html.Div(
        id="copilot-widget-container",
        children=[
            dcc.Store(id="copilot-chat-store", data=[]),
            render_copilot_fab(),
            render_copilot_drawer(),
        ],
    )


# ---------------------------------------------------------------------------
# Dash Callbacks for Copilot Interaction & Global Action Bus
# ---------------------------------------------------------------------------

@callback(
    Output("copilot-drawer", "opened"),
    Input("copilot-fab-btn", "n_clicks"),
    State("copilot-drawer", "opened"),
    prevent_initial_call=True,
)
def toggle_copilot_drawer(n_clicks: Optional[int], is_opened: bool) -> bool:
    """Toggle the Copilot drawer visibility when the FAB is clicked."""
    if n_clicks:
        return not is_opened
    return is_opened


@callback(
    Output("copilot-chat-history", "children"),
    Output("copilot-chat-store", "data"),
    Output("copilot-input", "value"),
    Output("copilot-ui-action-bus", "data"),
    Input("copilot-send-btn", "n_clicks"),
    Input("copilot-input", "n_submit"),
    Input({"type": "copilot-quick-chip", "prompt": ALL}, "n_clicks"),
    Input("copilot-clear-btn", "n_clicks"),
    State("copilot-input", "value"),
    State("copilot-chat-store", "data"),
    prevent_initial_call=True,
)
def handle_copilot_chat(
    send_clicks: Optional[int],
    n_submit: Optional[int],
    chip_clicks: List[Optional[int]],
    clear_clicks: Optional[int],
    input_text: Optional[str],
    chat_history: Optional[List[Dict[str, Any]]],
):
    """Handle message submissions, prompt chips, clearing, agent invocation, and UI action emissions."""
    ctx = callback_context
    if not ctx.triggered:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update

    triggered_id = ctx.triggered[0]["prop_id"]

    # Handle Clear Conversation
    if "copilot-clear-btn" in triggered_id:
        return _render_initial_welcome(), [], "", None

    chat_history = list(chat_history or [])

    # Determine user prompt
    prompt = ""
    if "copilot-quick-chip" in triggered_id:
        # Extract prompt from pattern-matched ID
        try:
            prop_dict = json.loads(ctx.triggered[0]["prop_id"].split(".")[0])
            prompt = prop_dict.get("prompt", "")
        except Exception:
            prompt = ""
    else:
        prompt = (input_text or "").strip()

    if not prompt:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update

    # Append user turn
    user_item = {"role": "user", "content": prompt, "timestamp": time.time()}
    chat_history.append(user_item)

    # Format messages for agent run
    agent_input_messages = []
    for item in chat_history:
        agent_input_messages.append({
            "role": item.get("role", "user"),
            "content": item.get("content", ""),
        })

    # Execute Copilot agent
    try:
        agent_result = run_copilot(messages=agent_input_messages)
        final_text = agent_result.get("final_response", "Operation completed.")
        ui_actions = agent_result.get("ui_actions", [])
        tool_calls = agent_result.get("tool_calls", [])
    except Exception as exc:
        final_text = f"An error occurred while executing Copilot: {exc}"
        ui_actions = []
        tool_calls = []

    # Check for chart figures in UI actions
    chart_figure = None
    for act in ui_actions:
        if isinstance(act, dict) and act.get("action_type") == "chart":
            chart_figure = act.get("payload", {}).get("figure")
            break

    # Append assistant turn
    assistant_item = {
        "role": "assistant",
        "content": final_text,
        "tool_calls": tool_calls,
        "chart_figure": chart_figure,
        "timestamp": time.time(),
    }
    chat_history.append(assistant_item)

    # Render updated chat messages
    rendered_children = [
        _render_chat_message(msg, idx)
        for idx, msg in enumerate(chat_history)
    ]

    return rendered_children, chat_history, "", ui_actions


# ---------------------------------------------------------------------------
# Action Bus Dispatcher Callback
# ---------------------------------------------------------------------------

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


@callback(
    Output("url", "pathname", allow_duplicate=True),
    Output("global-notifications", "children"),
    Output("master-ticker", "value", allow_duplicate=True),
    Input("copilot-ui-action-bus", "data"),
    State("url", "pathname"),
    State("master-ticker", "value"),
    prevent_initial_call=True,
)
def dispatch_action_bus(
    action_bus_data: Optional[Union[Dict[str, Any], List[Dict[str, Any]]]],
    current_pathname: Optional[str],
    current_ticker: Optional[str],
):
    """Dash callback reacting to Action Bus changes to mutate frontend UI state."""
    return process_action_bus_payload(action_bus_data, current_pathname, current_ticker)
