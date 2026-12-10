# Specification: Header Restart Button & Auto-Reload Workflow

- **Date:** 2026-09-27
- **Status:** Approved
- **Target:** `src/dash_app/layout.py`, `src/dash_app/components/restart_modal.py`, `src/dash_app/app.py`

## 1. Overview
Provide a resilient, user-friendly "Restart Server" action in the top-right header of the Pikachu Command Center Dash application. Clicking the button opens a confirmation modal. Confirming triggers an asynchronous detached restart of the Dash server via `pika restart dash` while displaying a countdown in the browser and automatically reloading the page once the server is back online.

## 2. Requirements & Guarantees
1. **Zero-Breakage Guarantee:**
   - The restart trigger must never block the main WSGI thread before returning the HTTP response to the browser.
   - The restart command is executed as a detached Windows process (`DETACHED_PROCESS` or batch wrapper via `pika restart dash`) so killing the old process does not kill the restart supervisor.
   - The UI components must integrate smoothly with `dmc.AppShellHeader` without distorting the layout or displacing datafeed status badges.
2. **Safety Confirmation:**
   - Accidental clicks are prevented via a confirmation modal.
   - Modal has clear "Cancel" and "Confirm Restart" actions.
3. **Automated Client Reconnect:**
   - Once confirmed, the modal shows a loading spinner and countdown message.
   - A client-side reload handler waits for the server to finish restarting and pings `/_dash-layout` before calling `window.location.reload()`.

## 3. Architecture & Components

### 3.1 UI Component (`src/dash_app/components/restart_modal.py` or integrated in `layout.py`)
- **Header Button:**
  - Located in `dmc.AppShellHeader` on the right side next to `header-datafeed-status`.
  - `dmc.Button` or `dmc.ActionIcon`:
    - Label: `Restart`
    - Icon: `material-symbols:restart-alt` (size 18)
    - Variant: `subtle` / `light`, color `red`
    - ID: `btn-open-restart-modal`
- **Confirmation Modal:**
  - ID: `restart-modal`
  - Opened state: boolean controlled via Dash callback.
  - Initial Content:
    - Title: "🔄 Restart Dash Application"
    - Body: "Restart the Dash application to reload all code, tabs, and caches from latest files on disk."
    - Footer buttons: `[Cancel]` (`btn-cancel-restart`, color `gray`) and `[Restart Now]` (`btn-confirm-restart`, color `red`).
  - Active Restart Content:
    - Loader: `dmc.Loader(color="red", size="md")`
    - Title: "Restarting Server..."
    - Text: "Server process is restarting. Automatically reconnecting in a few moments..."
    - Progress / countdown display.

### 3.2 State Management & Stores
- `dcc.Store(id="restart-trigger-store", data={"status": "idle"})`
- `dcc.Interval(id="restart-poll-interval", interval=1500, disabled=True, n_intervals=0)`
- `html.Div(id="restart-client-reload-container")`

### 3.3 Backend Execution Flow
1. User clicks `btn-confirm-restart`.
2. Dash callback updates `restart-modal` to loading state and enables `restart-poll-interval`.
3. In a separate daemon thread with a 500ms delay:
   ```python
   def _spawn_restart():
       import time, subprocess, os
       time.sleep(0.5)
       # Execute pika restart dash in a completely detached process
       cmd = ["pika.cmd", "restart", "dash"] if os.path.exists("pika.cmd") else ["powershell", "-ExecutionPolicy", "Bypass", "-File", "pika.ps1", "restart", "dash"]
       subprocess.Popen(
           cmd,
           cwd=os.getcwd(),
           creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
           shell=True,
           close_fds=True,
       )
   ```
4. Flask finishes responding to the browser request with the updated loading modal.
5. 500ms later, the detached `pika restart dash` process terminates the old PID and starts the new daemon on port 8050.

### 3.4 Client-side Polling & Reconnect
- A clientside Dash callback receives ticks from `restart-poll-interval`.
- After 3 intervals (approx 4.5s), it performs `fetch('/_dash-layout')`.
- If the fetch returns HTTP 200, it triggers `window.location.reload()`.

## 4. Verification & Testing
1. Component unit test: verify `restart_modal` renders valid Dash/Mantine components.
2. Callback test: ensure no duplicate callback IDs and router tests pass 100%.
3. Server test: verify server restarts cleanly via `pika status` and HTTP 200 OK.
