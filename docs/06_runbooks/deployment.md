# Platform Deployment, Runtime & Operations Guide
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.0.0  
**Scope:** Production WSGI Hosting, Daemon Management, Environment Variables, and Health Probes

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
| **Pikachu Dash UI** | `localhost` / `0.0.0.0` | **`8050`** | HTTP | Primary interactive Dash platform (48 tabs) |
| **Bloomberg API** | `127.0.0.1` | **`8194`** | TCP | Bloomberg Desktop API (B-PIPE / Terminal) |
| **MariaDB (Canonical Store)** | `192.168.8.113` | **`3306`** | MySQL/MariaDB | Primary operational database (`pikachu_v2`) |
| **Audit Log Viewer Server** | `localhost` | **`8055`** | HTTP | Real-time system log streaming |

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
```

---

## 4. Health Checks & Verification

### HTTP Health Probe
```bash
curl -I http://localhost:8050/
# Expected: HTTP/1.1 200 OK
```

### Pytest Verification Suite
```bash
# Run comprehensive platform unit & regression tests
pytest tests/ -q
```
