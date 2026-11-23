# Platform Deployment, Runtime & Operations Guide
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.7.1  
**Scope:** Production WSGI Hosting, Daemon Management, Read-Only REST/MCP Gateway (22 Tools), OMS Execution Guardrails, Environment Variables, and Health Probes

---

## 1. Quick Process Management via `pika.cmd`

Pikachu uses a managed background daemon on Windows hosts running an institutional WSGI server (`Waitress`).

```bat
:: Check platform status and port availability
.\pika.cmd status

:: Start the platform in daemon mode
.\pika.cmd start

:: Stop running background daemons
.\pika.cmd stop

:: Gracefully restart the WSGI server
.\pika.cmd restart
```

---

## 2. Network Ports & Host Topology

| Service | Host | Port | Protocol | Purpose |
| :--- | :--- | :---: | :---: | :--- |
| **Pikachu Dash UI** | `localhost` / `0.0.0.0` | **`8050`** | HTTP | Primary interactive Dash platform (52 routes / 49 tabs) |
| **Pikachu Read-Only REST/MCP Gateway** | `127.0.0.1` | **`8060`** | HTTP / JSON-RPC | OpenBB-pattern REST API (`/api/v1/...`, `/openapi.json`, `/docs`, `/mcp`) |
| **Bloomberg API** | `127.0.0.1` | **`8194`** | TCP | Bloomberg Desktop API (B-PIPE / Terminal) |
| **MariaDB (Canonical Store)** | `192.168.8.113` | **`3307`** | MySQL/MariaDB | Primary operational database (`pikachu_v2`) |
| **Audit Log Viewer Server** | `localhost` | **`8055`** | HTTP | Real-time system log streaming |
| **IBKR TWS / Gateway (Optional OMS)** | `127.0.0.1` | **`7497`** *(Paper)* | TCP | Paper default (`7496`/`4001` live locked unless dual-authorized) |

---

## 2.1 Local Read-Only REST API & MCP Server (`run_gateway.py`)

```powershell
# Inspect active backend (FastAPI -> Starlette ASGI -> Flask WSGI), OpenAPI 3.1 routes, and MCP tool manifest
C:\Users\carso\anaconda3\envs\antig\python.exe run_gateway.py --check

# Launch local read-only REST + OpenAPI 3.1 Gateway on http://127.0.0.1:8060
C:\Users\carso\anaconda3\envs\antig\python.exe run_gateway.py --mode rest --host 127.0.0.1 --port 8060

# Run read-only JSON-RPC 2.0 MCP Server over stdio (for Claude Desktop / Cursor / DSH agents)
C:\Users\carso\anaconda3\envs\antig\python.exe run_gateway.py --mode mcp
```

> **Safety Invariant:** The gateway enforces `read_only=True`, `can_execute_trade=False`, Pydantic `extra="forbid"` validation, SQL DDL/DML rejection, and HTTP 405 on destructive verbs.

---

## 3. Environment Variables & Credentials

Create or verify a `.env` file in the project root:

```env
# Database Credentials
MARIADB_HOST=192.168.8.113
MARIADB_PORT=3306
MARIADB_USER=pikachu_user
MARIADB_PASSWORD=********
MARIADB_DATABASE=pikachu_v2

# Bloomberg Integration
BLOOMBERG_HOST=127.0.0.1
BLOOMBERG_PORT=8194

# AI Model Gateway
OPENAI_API_KEY=********
ANTHROPIC_API_KEY=********
GEMINI_API_KEY=********
LITELLM_LOG_LEVEL=INFO

# Application Logging
LOG_LEVEL=INFO
LOG_FILE_PATH=outputs/system_audit.log

# OMS Execution Safety Gate (MUST stay unset or 0 for Paper-only operation)
# Both allow_live=True in adapter constructor AND PIKACHU_OMS_LIVE_ENABLED=1 are required for live IBKR/FIX routing
PIKACHU_OMS_LIVE_ENABLED=0
```

---

## 4. Health Checks & Verification

### HTTP Health Probes
```bash
# Primary Dash UI
curl -I http://localhost:8050/
# Expected: HTTP/1.1 200 OK

# Read-Only REST/OpenAPI Gateway (when running on port 8060)
curl http://127.0.0.1:8060/health
curl http://127.0.0.1:8060/openapi.json
```

### Pytest Verification Suite
```powershell
# Run V2.7.1 Tier 0 Engine Remediation & 22-Tool Gateway Verification Suite
pytest src/tests/test_tier0_remediation.py tests/gateway/test_tier0_gateway_tools.py tests/gateway/test_gateway_api_and_mcp.py -v

# Run V2.7.0 Strategic Upgrade Verification Suite (both Python 3.13 and antig Python 3.10)
pytest tests/analytics/test_portfolio_optimizers.py tests/dashboard/test_skfolio_portfolio_tab.py `
       tests/core/test_trading_agents_graph.py tests/dashboard/test_tagents_tab.py `
       tests/backtest/test_institutional_validation.py tests/gateway/test_gateway_api_and_mcp.py `
       tests/core/test_oms_execution_bridge.py tests/core/test_oms_data_access.py -v

# Run FX Forward Pip-Scaling & Basket Forward Editor Suite
pytest tests/pricing/test_fx_forward_pricer.py tests/data/test_generic_basket_editor.py `
       tests/dashboard/test_database_tab_basket_editor.py tests/analytics/test_currency_basket_engine.py -v
```
