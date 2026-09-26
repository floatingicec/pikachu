# -*- coding: utf-8 -*-
"""
restart_modal.py — Header Restart Button, Confirmation Modal & Client-Side Auto-Reload
"""
from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from dash import Input, Output, State, callback, clientside_callback, dcc, html, no_update
import dash_mantine_components as dmc
from dash_iconify import DashIconify

logger = logging.getLogger(__name__)


def trigger_detached_restart(delay_seconds: float = 0.5) -> None:
    """Spawns a detached process to restart Dash after a brief delay."""
    def _run():
        time.sleep(delay_seconds)
        try:
            root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
            pika_cmd = os.path.join(root_dir, "pika.cmd")
            if os.path.exists(pika_cmd):
                cmd = [pika_cmd, "restart", "dash"]
            else:
                cmd = ["powershell", "-ExecutionPolicy", "Bypass", "-File", os.path.join(root_dir, "pika.ps1"), "restart", "dash"]

            DETACHED_FLAGS = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            subprocess.Popen(
                cmd,
                cwd=root_dir,
                creationflags=DETACHED_FLAGS if os.name == "nt" else 0,
                shell=True,
                close_fds=True,
            )
            logger.info("Detached restart command launched successfully: %s", cmd)
        except Exception as e:
            logger.error("Failed to execute detached restart: %s", e)

    threading.Thread(target=_run, daemon=True).start()


def render_restart_button() -> dmc.Button:
    """Renders the compact header button in the top-right corner."""
    return dmc.Button(
        "Restart",
        id="btn-open-restart-modal",
        leftSection=DashIconify(icon="material-symbols:restart-alt", width=16),
        variant="light",
        color="red",
        size="xs",
        radius="sm",
        styles={"root": {"paddingLeft": "8px", "paddingRight": "10px", "height": "28px"}},
    )


def render_restart_modal() -> html.Div:
    """Renders the confirmation modal, stores, and reload timer."""
    return html.Div([
        dmc.Modal(
            id="restart-modal",
            title=dmc.Group([
                DashIconify(icon="material-symbols:restart-alt", width=22, color="#fa5252"),
                dmc.Text("Restart Dash Server", fw=700, size="md", c="red"),
            ], gap="xs"),
            opened=False,
            closeOnClickOutside=True,
            closeOnEscape=True,
            withCloseButton=True,
            centered=True,
            styles={
                "content": {"backgroundColor": "#1a1b1e", "border": "1px solid #2C2E33"},
                "header": {"backgroundColor": "#1a1b1e", "borderBottom": "1px solid #2C2E33"},
            },
            children=[
                html.Div(
                    id="restart-modal-content",
                    children=[
                        dmc.Text(
                            "Are you sure you want to restart the Dash application? "
                            "This will restart the backend server process and reload all tabs, "
                            "styles, and code changes from disk.",
                            size="sm",
                            c="#c1c2c5",
                            mb="lg",
                        ),
                        dmc.Group([
                            dmc.Button("Cancel", id="btn-cancel-restart", variant="default", size="sm"),
                            dmc.Button("Restart Server", id="btn-confirm-restart", color="red", size="sm"),
                        ], justify="flex-end", gap="sm"),
                    ],
                ),
            ],
        ),
        dcc.Interval(id="restart-countdown-interval", interval=1000, disabled=True, n_intervals=0),
        dcc.Store(id="restart-state-store", data={"status": "idle"}),
        html.Div(id="restart-dummy-output", style={"display": "none"}),
    ])


@callback(
    [
        Output("restart-modal", "opened"),
        Output("restart-modal-content", "children"),
        Output("restart-countdown-interval", "disabled"),
        Output("restart-countdown-interval", "n_intervals"),
        Output("restart-state-store", "data"),
    ],
    [
        Input("btn-open-restart-modal", "n_clicks"),
        Input("btn-cancel-restart", "n_clicks"),
        Input("btn-confirm-restart", "n_clicks"),
    ],
    [State("restart-state-store", "data")],
    prevent_initial_call=True,
)
def manage_restart_modal(open_clicks, cancel_clicks, confirm_clicks, current_state):
    import dash
    ctx = dash.callback_context
    if not ctx.triggered:
        return no_update, no_update, no_update, no_update, no_update

    trigger_id = ctx.triggered[0]["prop_id"].split(".")[0]

    if trigger_id == "btn-open-restart-modal":
        # Reset to initial confirmation view
        initial_view = [
            dmc.Text(
                "Are you sure you want to restart the Dash application? "
                "This will restart the backend server process and reload all tabs, "
                "styles, and code changes from disk.",
                size="sm",
                c="#c1c2c5",
                mb="lg",
            ),
            dmc.Group([
                dmc.Button("Cancel", id="btn-cancel-restart", variant="default", size="sm"),
                dmc.Button("Restart Server", id="btn-confirm-restart", color="red", size="sm"),
            ], justify="flex-end", gap="sm"),
        ]
        return True, initial_view, True, 0, {"status": "idle"}

    elif trigger_id == "btn-cancel-restart":
        return False, no_update, True, 0, {"status": "idle"}

    elif trigger_id == "btn-confirm-restart":
        # Trigger the detached background restart
        trigger_detached_restart(delay_seconds=0.6)

        loading_view = dmc.Stack([
            dmc.Group([
                dmc.Loader(color="red", size="sm"),
                dmc.Text("Restarting backend server...", fw=700, size="sm", c="red"),
            ], gap="sm"),
            dmc.Text(
                "The server process is restarting. The browser will automatically reconnect and reload the page in a few seconds.",
                size="xs",
                c="dimmed",
            ),
            dmc.Progress(id="restart-progress-bar", value=20, animated=True, color="red", size="sm", mt="sm"),
        ], gap="xs", py="md")

        return True, loading_view, False, 0, {"status": "restarting"}

    return no_update, no_update, no_update, no_update, no_update


clientside_callback(
    """
    function(n_intervals, stateData) {
        if (!stateData || stateData.status !== 'restarting') {
            return window.dash_clientside.no_update;
        }

        // Wait at least 3 intervals (3s) before polling
        if (n_intervals >= 3) {
            fetch('/_dash-layout', { method: 'GET', cache: 'no-cache' })
                .then(function(response) {
                    if (response.ok) {
                        window.location.reload();
                    }
                })
                .catch(function(err) {
                    console.log('Waiting for Dash server restart...', err);
                });
        }
        return window.dash_clientside.no_update;
    }
    """,
    Output("restart-dummy-output", "children"),
    Input("restart-countdown-interval", "n_intervals"),
    State("restart-state-store", "data"),
    prevent_initial_call=True,
)
