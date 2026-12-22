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

from src.dash_app.health import SERVER_BOOT_ID

logger = logging.getLogger(__name__)


def trigger_detached_restart(delay_seconds: float = 0.5) -> None:
    """Spawns a detached process to restart Dash after a brief delay."""
    def _run():
        time.sleep(delay_seconds)
        try:
            root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
            if os.path.exists(r"U:\PythonN\scripts\restart_runner.py") and (
                not os.path.exists(os.path.join(root_dir, "scripts", "restart_runner.py"))
                or str(root_dir).startswith("\\\\")
            ):
                root_dir = r"U:\PythonN"
            runner_py = os.path.join(root_dir, "scripts", "restart_runner.py")
            py_candidate = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
            py_exe = sys.executable if (sys.executable and os.path.exists(sys.executable)) else py_candidate

            cmd = [
                py_exe,
                runner_py,
                "--python",
                py_exe,
                "--root",
                root_dir,
                "--caller-pid",
                str(os.getpid()),
            ]
            # CREATE_NO_WINDOW (0x08000000) | CREATE_NEW_PROCESS_GROUP (0x00000200)
            spawn_flags = (0x08000000 | 0x00000200) if os.name == "nt" else 0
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
                                    dmc.Text("Restarting backend server...", id="restart-status-heading", fw=700, size="sm", c="red"),
                                ], gap="sm"),
                                dmc.Text(
                                    "The server process is restarting. The browser will wait for the new process boot ID before reloading.",
                                    id="restart-status-message",
                                    size="xs",
                                    c="dimmed",
                                ),
                                dmc.Progress(value=100, animated=True, color="red", size="sm", mt="sm"),
                            ], gap="xs", py="md"),
                        ],
                    ),
                ],
            ),
            dcc.Interval(id="restart-countdown-interval", interval=1000, disabled=True, n_intervals=0, max_intervals=-1),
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
        if (!n_clicks) {
            var nu = window.dash_clientside.no_update;
            return [nu, nu, nu, nu];
        }
        if (window.__pikaRestartTimer) {
            clearTimeout(window.__pikaRestartTimer);
            window.__pikaRestartTimer = null;
        }
        window.__pikaRestartRunId = null;
        var headingEl = document.getElementById('restart-status-heading');
        if (headingEl) headingEl.textContent = 'Restarting backend server...';
        var msgEl = document.getElementById('restart-status-message');
        if (msgEl) msgEl.textContent = 'The server process is restarting. The browser will wait for the new process boot ID before reloading.';
        return [{'display': 'block'}, {'display': 'none'}, true, {'status': 'idle'}];
    }
    """,
    [
        Output("restart-modal-body-confirm", "style", allow_duplicate=True),
        Output("restart-modal-body-loading", "style", allow_duplicate=True),
        Output("restart-countdown-interval", "disabled", allow_duplicate=True),
        Output("restart-state-store", "data", allow_duplicate=True),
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
        Output("restart-countdown-interval", "disabled", allow_duplicate=True),
        Output("restart-countdown-interval", "n_intervals"),
        Output("restart-state-store", "data", allow_duplicate=True),
    ],
    Input("btn-confirm-restart", "n_clicks"),
    prevent_initial_call=True,
)
def handle_confirm_restart(n_clicks):
    if not n_clicks:
        return no_update, no_update, no_update, no_update, no_update

    logger.info("Restart confirmed from UI by user. Scheduling detached restart (boot_id=%s)...", SERVER_BOOT_ID)
    trigger_detached_restart(delay_seconds=0.6)
    state_payload = {
        "status": "restarting",
        "old_boot_id": SERVER_BOOT_ID,
        "run_id": int(time.time() * 1000),
    }
    return {"display": "none"}, {"display": "block"}, False, 0, state_payload


# ---------------------------------------------------------------------------
# Client-Side Auto-Reconnect & Page Reload (Boot-ID Aware, No Overlapping Polls)
# ---------------------------------------------------------------------------

clientside_callback(
    """
    function(n_intervals, stateData) {
        if (!stateData || stateData.status !== 'restarting') {
            return window.dash_clientside.no_update;
        }
        if (!n_intervals || n_intervals < 1) {
            return window.dash_clientside.no_update;
        }

        var runId = stateData.run_id || 'active';
        if (window.__pikaRestartRunId === runId) {
            return window.dash_clientside.no_update;
        }
        window.__pikaRestartRunId = runId;

        if (window.__pikaRestartTimer) {
            clearTimeout(window.__pikaRestartTimer);
            window.__pikaRestartTimer = null;
        }

        var oldBootId = stateData.old_boot_id || '';
        var sawDown = false;
        var useFallbackEndpoint = false;
        var checkCount = 0;
        var maxChecks = 90;
        var startMs = Date.now();

        function setStatus(heading, msg) {
            var h = document.getElementById('restart-status-heading');
            if (h && heading) h.textContent = heading;
            var m = document.getElementById('restart-status-message');
            if (m && msg) m.textContent = msg;
        }

        function scheduleNext(delayMs) {
            if (window.__pikaRestartRunId !== runId) return;
            window.__pikaRestartTimer = setTimeout(pollOnce, delayMs);
        }

        function pollOnce() {
            if (window.__pikaRestartRunId !== runId) return;
            checkCount++;
            var elapsedSec = Math.round((Date.now() - startMs) / 1000);
            if (checkCount > maxChecks) {
                window.__pikaRestartTimer = null;
                setStatus(
                    'Restart timed out',
                    'Server did not respond after ' + elapsedSec + 's. Reload the page manually or check restart.log / dash_err.log.'
                );
                return;
            }

            var url = (useFallbackEndpoint ? '/_dash-layout?_=' : '/healthz?_=') + Date.now();
            var controller = (typeof AbortController !== 'undefined') ? new AbortController() : null;
            var abortTimer = controller ? setTimeout(function() { controller.abort(); }, 4000) : null;
            var opts = { method: 'GET', cache: 'no-store' };
            if (controller) opts.signal = controller.signal;

            fetch(url, opts)
                .then(function(response) {
                    if (abortTimer) clearTimeout(abortTimer);
                    if (!useFallbackEndpoint && response.status === 404) {
                        useFallbackEndpoint = true;
                        scheduleNext(500);
                        return;
                    }
                    if (!response.ok) {
                        sawDown = true;
                        setStatus(
                            'Restarting backend server...',
                            'Waiting for new Dash process to finish loading (' + elapsedSec + 's)...'
                        );
                        scheduleNext(1500);
                        return;
                    }
                    if (useFallbackEndpoint) {
                        if (sawDown) {
                            setStatus('Server online — reloading...', 'Reconnected after ' + elapsedSec + 's. Reloading page...');
                            sessionStorage.setItem('pika_just_reloaded', String(Date.now()));
                            window.location.reload();
                            return;
                        }
                        setStatus(
                            'Stopping previous server...',
                            'Waiting for old Dash process to shut down (' + elapsedSec + 's)...'
                        );
                        scheduleNext(1500);
                        return;
                    }
                    return response.json().then(function(data) {
                        var newBootId = (data && data.boot_id) ? String(data.boot_id) : '';
                        var bootChanged = Boolean(newBootId && oldBootId && newBootId !== oldBootId);
                        if (bootChanged || (sawDown && (!oldBootId || !newBootId || newBootId !== oldBootId))) {
                            setStatus('Server online — reloading...', 'New process detected after ' + elapsedSec + 's. Reloading page...');
                            sessionStorage.setItem('pika_just_reloaded', String(Date.now()));
                            window.location.reload();
                            return;
                        }
                        setStatus(
                            'Stopping previous server...',
                            'Waiting for previous process to exit before reconnecting (' + elapsedSec + 's)...'
                        );
                        scheduleNext(1500);
                    }).catch(function() {
                        if (sawDown) {
                            sessionStorage.setItem('pika_just_reloaded', String(Date.now()));
                            window.location.reload();
                            return;
                        }
                        scheduleNext(1500);
                    });
                })
                .catch(function() {
                    if (abortTimer) clearTimeout(abortTimer);
                    sawDown = true;
                    setStatus(
                        'Waiting for new server...',
                        'Previous server stopped. Waiting for Dash to finish cold start (' + elapsedSec + 's)...'
                    );
                    scheduleNext(1500);
                });
        }

        setStatus('Stopping previous server...', 'Detached restart launched. Waiting for shutdown...');
        scheduleNext(3000);
        return window.dash_clientside.no_update;
    }
    """,
    Output("restart-dummy-output", "children"),
    Input("restart-countdown-interval", "n_intervals"),
    State("restart-state-store", "data"),
    prevent_initial_call=True,
)
