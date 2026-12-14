# Platform Deployment, Runtime & Operations Guide
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.8.0  
**Scope:** Production WSGI Hosting (`pika.ps1` / `pika.cmd`), Daemon Management, Environment Variables, and Health Probes

---

## 1. Quick Process Management via `pika` (`C:\PythonN\pika.ps1`)

Pikachu uses a managed background daemon on Windows hosts running Waitress WSGI inside the local `antig` conda environment (`C:\Users\carso\anaconda3\envs\antig\python.exe`, `PYTHONPATH=C:\PythonN`). The global shim `C:\Users\carso\.local\bin\pika.cmd` delegates directly to `C:\PythonN\pika.ps1`.

```powershell
# Check platform status and port availability
pika status

# Start the platform in daemon mode
pika start

# Stop running background daemons
pika stop

# Gracefully restart the WSGI server (Waitress :8050)
pika restart

# Inspect recent stdout/stderr logs (dash_out.log / dash_err.log)
pika logs
```

---

## 2. Network Ports & Host Topology

| Service | Host | Port | Protocol | Purpose |
| :--- | :--- | :---: | :---: | :--- |
| **Pikachu Dash UI** | `localhost` / `0.0.0.0` | **`8050`** | HTTP | Primary interactive Dash platform (`101` routes / `60` tab modules / `218` callbacks) |
| **Bloomberg API** | `127.0.0.1` | **`8194`** | TCP | Bloomberg Desktop API (`//blp/refdata`, `//blp/bqlsvc`, `//blp/mktdata`) |
| **MariaDB (Canonical Store)** | `192.168.8.113` | **`3307`** | MySQL/MariaDB | Primary operational database (`pikachu_v2`) |
| **Read-Only REST/MCP Gateway** | `127.0.0.1` | **`8060`** | HTTP / stdio | Optional local OpenAPI 3.1 REST / MCP server (`python run_gateway.py`) |

---

## 3. Environment Variables & Credentials

Create or verify a `.env` file in the project root (`C:\PythonN\.env`):

```env
# Database Credentials
MARIADB_HOST=192.168.8.113
MARIADB_PORT=3307
MARIADB_USER=pikachu_user
MARIADB_PASSWORD=********
MARIADB_DATABASE=pikachu_v2

# Bloomberg Integration
BLOOMBERG_HOST=127.0.0.1
BLOOMBERG_PORT=8194

# AI Model Gateway & Optional RAG Embeddings
OPENAI_API_KEY=********
ANTHROPIC_API_KEY=********
GEMINI_API_KEY=********
LITELLM_LOG_LEVEL=INFO
RAG_ENABLE_EMBEDDINGS=0

# Application Logging (default INFO; noisy third-party loggers capped at WARNING)
PIKACHU_LOG_LEVEL=INFO
PIKACHU_STDERR_LOG_LEVEL=INFO
LOG_FILE_PATH=outputs/system_audit.log
```

---

## 4. Health Checks & Verification

### HTTP Health Probe
```powershell
curl.exe -I http://127.0.0.1:8050/
# Expected: HTTP/1.1 200 OK
```

### Pytest & Platform Verification Suite
```powershell
# Run full non-Playwright suite (1,006 passing in base + 8 passing in antig = 1,014/1,014)
pytest tests src/tests --ignore=src/tests/test_tab_latency.py -q --tb=short
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_ag_grid_component.py -q

# Run platform defect elimination gate (8/8 passing, 60/60 tabs imported)
python verify_issues_eliminated.py
```
