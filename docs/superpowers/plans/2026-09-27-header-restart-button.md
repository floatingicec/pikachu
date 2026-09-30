# Header Restart Button & Auto-Reload Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a resilient "Restart Server" button with confirmation modal and auto-reloading countdown to the top-right header of the Dash application.

**Architecture:** Create an isolated component module `src/dash_app/components/restart_modal.py` providing the header button and confirmation modal. Dash callbacks manage the modal state, and confirmation triggers a 500ms-delayed detached background process calling `pika restart dash` so the WSGI response returns cleanly before the server restarts. A clientside callback counts down and auto-reloads the page.

**Tech Stack:** Dash, Dash Mantine Components (`dmc`), Dash Core Components (`dcc`), Dash Iconify, Python `subprocess` / `threading`.

## Global Constraints
- Do not block Flask/Dash main thread before the HTTP response is sent.
- Process restart must execute detached via `pika restart dash` (`pika.cmd` or `pika.ps1`).
- Dark Cyborg styling consistency (`dmc`, dark theme, zero visual distortion).
- Zero-mock policy: DAO contracts, existing routes, and 67/67 route test passes must be preserved.

---

### Task 1: Create Restart Modal Component & Callbacks

**Files:**
- Create: `src/dash_app/components/restart_modal.py`
- Test: `tests/dash_app/test_restart_modal.py`

**Interfaces:**
- Produces:
  - `render_restart_button() -> dmc.Button`: Header restart button
  - `render_restart_modal() -> html.Div`: Modal and state stores
  - `trigger_detached_restart(delay_seconds: float = 0.5) -> None`: Detached restart supervisor

- [ ] **Step 1: Write failing test for restart_modal components and helper**

```python
# tests/dash_app/test_restart_modal.py
import pytest
from dash.development.base_component import Component
from src.dash_app.components.restart_modal import (
    render_restart_button,
    render_restart_modal,
    trigger_detached_restart,
)

def test_render_restart_button():
    btn = render_restart_button()
    assert isinstance(btn, Component)
    assert getattr(btn, "id", None) == "btn-open-restart-modal"

def test_render_restart_modal():
    modal = render_restart_modal()
    assert isinstance(modal, Component)

def test_trigger_detached_restart_callable():
    assert callable(trigger_detached_restart)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/test_restart_modal.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.dash_app.components.restart_modal'`

- [ ] **Step 3: Implement `src/dash_app/components/restart_modal.py`**

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/test_restart_modal.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/components/restart_modal.py tests/dash_app/test_restart_modal.py
git commit -m "feat(dash): add restart modal component and detached restart supervisor"
```

---

### Task 2: Integrate Restart Button into Header Layout

**Files:**
- Modify: `src/dash_app/layout.py:218-231` (AppShellHeader) and line 250 (AppShell children)
- Test: `tests/dash_app/test_all_routes.py`

**Interfaces:**
- Consumes:
  - `render_restart_button` from `src.dash_app.components.restart_modal`
  - `render_restart_modal` from `src.dash_app.components.restart_modal`
- Produces:
  - Header with `render_restart_button()` positioned next to `header-datafeed-status`
  - App root with `render_restart_modal()`

- [ ] **Step 1: Write integration test verifying header button presence**

```python
# Add to tests/dash_app/test_restart_modal.py
from src.dash_app.layout import get_layout

def test_layout_contains_restart_components():
    root = get_layout()
    # Serialize to string or walk children to ensure btn-open-restart-modal exists
    found = "btn-open-restart-modal" in str(root)
    assert found, "Restart button ID not found in root layout"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/test_restart_modal.py -v`
Expected: FAIL (button ID not in layout yet)

- [ ] **Step 3: Update `src/dash_app/layout.py`**

Import components:
```python
from src.dash_app.components.restart_modal import render_restart_button, render_restart_modal
```

In `dmc.AppShellHeader`:
```python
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
```

In `dmc.AppShell` children:
```python
    return html.Div([
        dcc.Location(id="url", refresh=False),
        dcc.Store(id="global-state", storage_type="session"),
        dcc.Store(id="copilot-ui-action-bus"),
        html.Div(id="global-notifications"),
        render_restart_modal(),
        dmc.MantineProvider(...
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/dash_app/ -q`
Expected: 68 passed, 0 failed

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/layout.py tests/dash_app/test_restart_modal.py
git commit -m "feat(dash): integrate restart button into header and root layout"
```

---

### Task 3: Full End-to-End Server Restart & Verification

**Files:**
- None (operational verification)

- [ ] **Step 1: Restart server via `pika restart dash` to load new layout**

Run: `pika restart dash`
Expected: `[SUCCESS] Dash UI is live at: http://localhost:8050`

- [ ] **Step 2: Verify HTML head and header components via HTTP request**

Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -c "import urllib.request; html = urllib.request.urlopen('http://localhost:8050/').read().decode(); print('BTN IN HTML:', 'btn-open-restart-modal' in html or 'restart' in html.lower())"`
Expected: True

- [ ] **Step 3: Verify live endpoint status**

Run: `pika status`
Expected: `[ONLINE] Dash UI (HTTP: 200 OK)`
