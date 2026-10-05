# Bloomberg Restart Runbook

## 1. Detection — How You Know Bloomberg Is Down

**Symptoms:**
- `api_bloomberg.py` logs: `"Bloomberg port 8194 on localhost is closed."`
- `get_connection()` sets `_bloomberg_failed = True`
- All `bdp()` / `bdh()` calls return empty DataFrames
- Dashboard shows empty charts / "No data available" for Bloomberg-sourced tables
- `st_err.log` or `api_bloomberg.log` contains `ConnectionError` or timeout tracebacks

**Quick Check:**
```powershell
# Via MCP (if process-manager is running):
# Ask the agent: "check if bbcomm.exe is running via process-manager"

# Manually:
tasklist /FI "IMAGENAME eq bbcomm.exe"
```
If `bbcomm.exe` appears → process is alive. The issue may be a stale `blpapi` session.

## 2. Check Bloomberg Port 8194

```powershell
# Via MCP:
# Ask the agent: "check port 8194 via process-manager"

# Manually:
netstat -ano | findstr :8194
```
If nothing listens on 8194 → `bbcomm.exe` is not serving connections.

## 3. Restart Bloomberg

### Option A: MCP (easiest)
If the `process-manager` MCP server is running (enabled by default in `.opencode/opencode.json`):
```
ask the agent: "start bbcomm.exe via process-manager"
```

### Option B: Manual
```powershell
# 1. Kill any stale bbcomm
taskkill /F /IM bbcomm.exe

# 2. Restart it
& "C:\blp\API\bbcomm.exe"
```
Default path: `C:\blp\API\bbcomm.exe`  (adjust if Bloomberg is installed elsewhere)

### Option C: From Bloomberg Terminal
If you have Bloomberg Terminal access:
1. Type `DAPI` → `<GO>`
2. Click **"Start API"** or **"Restart API"**
3. Wait 10-15 seconds for `bbcomm.exe` to appear in Task Manager

## 4. Reset the Application Layer

After `bbcomm.exe` is running, the Python layer needs a reset:

### In a Python session:
```python
from src.core.api_bloomberg import reset_bloomberg
reset_bloomberg()
```

### What `reset_bloomberg()` does:
- Sets `_bloomberg_failed = False`
- Closes the stale `pdblp.BCon` session via `_shared_con.stop()`
- Next call to `get_connection()` will: check port 8194, create a fresh `BCon`, call `start()`

### For the dashboard:
After restarting Bloomberg, refresh the Streamlit dashboard. The `st.cache_data` will expire naturally or you can:
```python
# From any dashboard tab's global controls
st.cache_data.clear()
```
(Use the "Run On-Demand Scan" button in the FX Trade Scanner tab, which calls `st.cache_data.clear()` + `st.rerun()`)

## 5. Verification

```powershell
# 1. Process is running
tasklist /FI "IMAGENAME eq bbcomm.exe"
# Expected: bbcomm.exe visible

# 2. Port is listening
netstat -ano | findstr :8194
# Expected: LISTENING on 0.0.0.0:8194

# 3. Python can connect (from antig conda env)
conda activate antig
python -c "
from src.core.api_bloomberg import get_connection
con = get_connection(timeout=15000)
print('Bloomberg OK' if con else 'FAILED')
"
# Expected: "Bloomberg OK"
```

## 6. Auto-Healing

The codebase has built-in recovery:

| Layer | Mechanism | Trigger |
|-------|-----------|---------|
| `api_bloomberg.get_connection()` | Re-checks socket on each call, creates fresh session | `_bloomberg_failed=True` or socket closed |
| `reset_bloomberg()` | Closes stale connection, clears failed flag | Manual call |
| `process-manager` MCP | `check_process()` + `start_process()` tools | Agent-invoked |

## 7. Known Issues

- **GPU TDR on MCP startup**: If 6+ MCP servers launch simultaneously, the GPU driver may black-screen for ~3s. Mitigation: only 3 servers enabled at boot (playwright, process-manager, mysql). bloomberg_mcp.py is disabled by default.
- **SSL cert store corruption** in `antig` conda env: Use `launch_streamlit.py` workaround (patches `SSLContext._load_windows_store_certs`) if you see SSL errors.
- **bbcomm.exe doesn't auto-start**: It must be started manually or via MCP. It is not a Windows service.
