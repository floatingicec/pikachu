# -*- coding: utf-8 -*-
"""
restart_modal.py — Header Restart Button, Confirmation Modal & Client-Side Auto-Reload
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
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
            runner_py = os.path.join(root_dir, "scripts", "restart_runner.py")
            if not os.path.exists(runner_py) and os.path.exists(r"U:\PythonN\scripts\restart_runner.py"):
                root_dir = r"U:\PythonN"
                runner_py = os.path.join(root_dir, "scripts", "restart_runner.py")
            py_candidate = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
            py_exe = py_candidate if os.path.exists(py_candidate) else sys.executable

            cmd = [py_exe, runner_py]
            # DETACHED_PROCESS (0x00000008) | CREATE_NEW_PROCESS_GROUP (0x00000200)
            spawn_flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0
            launch_cwd = tempfile.gettempdir() if str(root_dir).startswith("\\\\") else root_dir
            subprocess.Popen(
                cmd,
                cwd=launch_cwd,
                creationflags=spawn_flags,
                close_fds=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            logger.info("Detached restart runner launched successfully: %s", cmd)
        except Exception as e:
            logger.error("Failed to execute detached restart: %s", e)

    threading.Thread(target=_run, daemon=True).start()


def render_restart_button() -> dmc.Button:
    """Renders the compact header button in the top-right corner."""
    btn = dmc.Button(
        "Restart",
        id="btn-open-restart-modal",
        leftSection=DashIconify(icon="material-symbols:restart-alt", width=16),
        variant="light",
        color="red",
        size="xs",
        radius="sm",
        style={"paddingLeft": "8px", "paddingRight": "10px", "height": "28px", "cursor": "pointer"},
        **{"data-scope": "global-header-control", "data-action": "restart-server"}
    )
    btn.title = "Restart Dashboard Process"
    return btn


def render_restart_modal() -> html.Div:
    """Renders the confirmation modal, stores, and reload timer."""
    return html.Div(
        id="restart-modal-container",
        children=[
            dmc.Modal(
                id="restart-modal",
                title=dmc.Group([
                    DashIconify(icon="material-symbols:restart-alt", width=22, color="#fa5252"),
                    dmc.Text("Restart Dash Server", fw=700, size="md", c="red"),
                ], gap="xs"),
                opened=False,
                keepMounted=True,
                zIndex=99999,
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
                        id="restart-modal-body-confirm",
                        style={"display": "block"},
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
                                dmc.Button("Cancel", id="btn-cancel-restart", variant="default", size="sm", style={"cursor": "pointer"}),
                                dmc.Button("Restart Server", id="btn-confirm-restart", color="red", size="sm", style={"cursor": "pointer"}),
                            ], justify="flex-end", gap="sm"),
                        ],
                    ),
                    html.Div(
                        id="restart-modal-body-loading",
                        style={"display": "none"},
                        children=[
                            dmc.Stack([
                                dmc.Group([
                                    dmc.Loader(color="red", size="sm"),
                                    dmc.Text("Restarting backend server...", fw=700, size="sm", c="red"),
                                ], gap="sm"),
                                dmc.Text(
                                    "The server process is restarting. The browser will automatically reconnect and reload the page in a few seconds.",
                                    size="xs",
                                    c="dimmed",
                                ),
                                dmc.Progress(value=100, animated=True, color="red", size="sm", mt="sm"),
                            ], gap="xs", py="md"),
                        ],
                    ),
                ],
            ),
            dcc.Interval(id="restart-countdown-interval", interval=1000, disabled=True, n_intervals=0, max_intervals=1),
            dcc.Store(id="restart-state-store", data={"status": "idle"}, storage_type="memory"),
            html.Div(id="restart-dummy-output", style={"display": "none"}),
        ]
    )


# ---------------------------------------------------------------------------
# Instant Client-Side Interactions for Open / Close & View Reset
# ---------------------------------------------------------------------------

clientside_callback(
    """
    function(n_clicks) {
        if (!n_clicks) return window.dash_clientside.no_update;
        return true;
    }
    """,
    Output("restart-modal", "opened", allow_duplicate=True),
    Input("btn-open-restart-modal", "n_clicks"),
    prevent_initial_call=True,
)

clientside_callback(
    """
    function(n_clicks) {
        if (!n_clicks) return window.dash_clientside.no_update;
        return false;
    }
    """,
    Output("restart-modal", "opened", allow_duplicate=True),
    Input("btn-cancel-restart", "n_clicks"),
    prevent_initial_call=True,
)

clientside_callback(
    """
    function(n_clicks) {
        if (!n_clicks) return [window.dash_clientside.no_update, window.dash_clientside.no_update];
        return [{'display': 'block'}, {'display': 'none'}];
    }
    """,
    [
        Output("restart-modal-body-confirm", "style", allow_duplicate=True),
        Output("restart-modal-body-loading", "style", allow_duplicate=True),
    ],
    Input("btn-open-restart-modal", "n_clicks"),
    prevent_initial_call=True,
)


# ---------------------------------------------------------------------------
# Server-Side Trigger for Process Restart
# ---------------------------------------------------------------------------

@callback(
    [
        Output("restart-modal-body-confirm", "style", allow_duplicate=True),
        Output("restart-modal-body-loading", "style", allow_duplicate=True),
        Output("restart-countdown-interval", "disabled"),
        Output("restart-state-store", "data"),
    ],
    Input("btn-confirm-restart", "n_clicks"),
    prevent_initial_call=True,
)
def handle_confirm_restart(n_clicks):
    if not n_clicks:
        return no_update, no_update, no_update, no_update

    logger.info("Restart confirmed from UI by user. Scheduling detached restart...")
    trigger_detached_restart(delay_seconds=0.6)
    return {"display": "none"}, {"display": "block"}, False, {"status": "restarting"}


# ---------------------------------------------------------------------------
# Client-Side Auto-Reconnect & Page Reload
# ---------------------------------------------------------------------------

clientside_callback(
    """
    function(n_intervals, stateData) {
        if (!stateData || stateData.status !== 'restarting') {
            return window.dash_clientside.no_update;
        }

        // Poll after restart delay
        if (n_intervals >= 1) {
            var checkCount = 0;
            var pollTimer = setInterval(function() {
                checkCount++;
                fetch('/_dash-layout?_=' + Date.now(), { method: 'GET', cache: 'no-cache' })
                    .then(function(response) {
                        if (response.ok) {
                            clearInterval(pollTimer);
                            // Set a session flag to avoid repeat reload loops
                            sessionStorage.setItem('pika_just_reloaded', Date.now());
                            window.location.reload();
                        }
                    })
                    .catch(function(err) {
                        console.log('Waiting for Dash server restart...', err);
                    });
                if (checkCount > 60) {
                    clearInterval(pollTimer);
                }
            }, 2000);
        }
        return window.dash_clientside.no_update;
    }
    """,
    Output("restart-dummy-output", "children"),
    Input("restart-countdown-interval", "n_intervals"),
    State("restart-state-store", "data"),
    prevent_initial_call=True,
)
