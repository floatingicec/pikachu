# Design Specification: Dashboard Architecture Consolidation (Plotly Dash Standard)

**Date:** 2026-10-01  
**Status:** Approved  
**Author:** Antigravity Team  

---

## 1. Executive Summary & Objective

Pikachu previously maintained two dashboard platforms concurrently:
- A legacy **Streamlit** dashboard (`src/dashboard/`, port 8503, `launch_dashboard.py`).
- A production **Plotly Dash** dashboard (`src/dash_app/`, port 8050, `run_dash.py`).

This dual-framework structure created confusion around the canonical UI, duplicated tab files, broke single-source-of-truth principles, and led to an architectural anti-pattern where non-UI domain engines and quantitative models were nested inside `src/dashboard/engines/`.

This specification formalizes the **complete retirement of Streamlit** and standardizes on **Plotly Dash** as the sole dashboard platform, while decoupling all backend computational engines and presentation utilities into clean, distinct domain namespaces.

---

## 2. Architecture & Domain Tiering

The platform is restructured into three clean tiers:

```mermaid
flowchart TD
    subgraph UI_Layer["Presentation Layer: src/dash_app/"]
        Router["router.py & layout.py"]
        Tabs["tabs/* (56 Active Tabs)"]
        Components["components/* (Modals, Badges, Renderers)"]
        DashUtils["utils/* (Theme, sanitize_display_df, formatters)"]
        Router --> Tabs
        Tabs --> Components
        Tabs --> DashUtils
    end

    subgraph Analytics_Layer["Domain Analytics Layer: src/analytics/"]
        Engines["engines/* (26 Pricing & RV Engines)"]
        Curves["curves/* (curve_cache_manager, adapters, tenor_utils)"]
        DaoViews["dao_views.py & fxvol_correlation.py"]
        MacroCfg["macro_configs.py"]
    end

    subgraph Platform_Consumers["Quantitative Strategy & Risk Consumers"]
        Strategies["src/strategies/*"]
        Risk["src/risk/*"]
        Backtest["src/backtest/*"]
        DataAccess["src/data/*"]
    end

    Tabs --> Engines
    Tabs --> Curves
    Tabs --> DaoViews
    Platform_Consumers --> Engines
    Platform_Consumers --> Curves
    Platform_Consumers --> DaoViews
```

### 2.1 Domain Responsibilities
1. **`src/analytics/`**:
   - Pure quantitative calculation engines (rates, FX, options, cross-asset, macro, machine learning forecasting).
   - Curve caching, bootstrapping adapters, and mathematical tenor conversions.
   - Independent of any web UI framework (zero imports of `dash`, `dash_table`, or `streamlit`).
2. **`src/dash_app/`**:
   - Web application structure, Waitress WSGI hosting, multi-page routing (56 tabs).
   - Reusable visual components and Bootstrap layout.
   - UI formatting, Plotly theme styling (`apply_plotly_theme`), and display sanitization (`sanitize_display_df`).
3. **Decommissioned (`src/dashboard/`)**:
   - Completely deleted from the repository.

---

## 3. Relocation Matrix

| Original Path (`src/dashboard/`) | New Target Path | Description |
| :--- | :--- | :--- |
| `engines/*.py` (26 engine files) | `src/analytics/engines/*.py` | Pricing, relative value, trade funnel, Chronos/Kronos engines. |
| `curve_cache_manager.py` | `src/analytics/curves/curve_cache_manager.py` | Curve caching and persistent registry manager. |
| `curve_hub_*_adapter.py`, `curve_hub_models.py` | `src/analytics/curves/` | Multi-asset curve adapters and data contracts. |
| `curve_browser_tab.py` (`_tenor_sort_key`, `_tenor_to_years`) | `src/analytics/curves/tenor_utils.py` | Extracted numerical tenor utility functions. |
| `dao_views.py` | `src/analytics/dao_views.py` | Analytical cross-sectional close history helpers. |
| `fxvol_correlation.py`, `fxvol_helpers.py` | `src/analytics/fxvol_correlation.py`, `fxvol_helpers.py` | FX implied vs realized correlation calculation. |
| `macro_configs.py` | `src/analytics/macro_configs.py` | Macro indicator configs and thresholds. |
| `ai_command_center_tab.py` (catalog & presets) | `src/core/agentic_workflow.py` | Tool catalog & AI committee definitions. |
| `trade_scanner_tab.py` (`load_latest_carry`) | `src/analytics/engines/trade_idea_funnel_engine.py` | Directly queries DAO dataset rather than relying on tab helper. |
| `utils/` (`__init__.py`, formatting) | `src/dash_app/utils/` | Plotly themes, display sanitization, UI table helpers. |
| `widgets/regime_badge.py` | `src/dash_app/components/regime_badge.py` | Visual macro regime badge. |
| `curve_hub_renderers.py` | `src/dash_app/components/curve_hub_renderers.py` | Dash visual cards and table renderers. |
| **All `src/dashboard/*_tab.py` (38 files)** | **REMOVED** | Obsolete Streamlit UI views. |
| **`launch_dashboard.py`, `run_streamlit.py`, `src/dashboard/pikachu.py`** | **REMOVED** | Legacy Streamlit entry points. |
| **`src/dashboard/`** | **REMOVED** | Fully eliminated. |

---

## 4. Import Rewriting Rules

All occurrences across `src/` and `tests/` are updated as follows:

1. `from src.dashboard.engines.<module> import ...`  
   $$\rightarrow$$ `from src.analytics.engines.<module> import ...`
2. `from src.dashboard.curve_cache_manager import ...`  
   $$\rightarrow$$ `from src.analytics.curves.curve_cache_manager import ...`
3. `from src.dashboard.dao_views import ...`  
   $$\rightarrow$$ `from src.analytics.dao_views import ...`
4. `from src.dashboard.fxvol_correlation import ...`  
   $$\rightarrow$$ `from src.analytics.fxvol_correlation import ...`
5. `from src.dashboard.utils import ...`  
   $$\rightarrow$$ `from src.dash_app.utils import ...`
6. `from src.dashboard.widgets.regime_badge import ...`  
   $$\rightarrow$$ `from src.dash_app.components.regime_badge import ...`
7. `from src.dashboard.curve_browser_tab import _tenor_sort_key, _tenor_to_years`  
   $$\rightarrow$$ `from src.analytics.curves.tenor_utils import _tenor_sort_key, _tenor_to_years`
8. `from src.dashboard.ai_command_center_tab import ...`  
   $$\rightarrow$$ `from src.core.agentic_workflow import ...`

---

## 5. CLI Simplification (`pika.ps1`)

`pika.ps1` is converted into a dedicated management script for Plotly Dash:
- **Default Action:** `pika` launches Plotly Dash (port 8050) via Waitress WSGI.
- **Commands:**
  - `pika` or `pika start` or `pika dash`: Launches the Dash server daemon.
  - `pika stop`: Terminates the Dash server daemon.
  - `pika restart`: Gracefully stops and restarts the Dash server daemon.
  - `pika status`: Checks HTTP health and process status of Dash.
  - `pika logs`: Tails the Dash stdout/stderr logs.
- **Legacy Streamlit Flags:**
  - If `pika streamlit` or `pika both` is invoked, a clear message is output:
    `[RETIRED] Streamlit has been decommissioned in favor of Plotly Dash. The active analytics terminal is available at http://localhost:8050.`
  - Port 8503 is removed from all process health probes.

---

## 6. Verification & Quality Gates

1. **Clean Codebase Verification:**
   - Command: `Select-String -Path "src\*.py","tests\*.py" -Pattern "src\.dashboard"`
   - Requirement: **Zero matches.**
2. **Tab Rendering Verification:**
   - Command: `pytest tests/dash_app/test_all_routes.py -q`
   - Requirement: **All 56 Dash routes pass 100%.**
3. **Core Platform Test Suites:**
   - Command: `pytest tests/data/dao/test_admin.py tests/data/dao/test_contracts.py`
   - Requirement: **All DAO and administrative tests pass.**
4. **Live Server Verification:**
   - Command: `powershell -File .\pika.ps1 restart dash`
   - Requirement: Dash server initializes cleanly and responds HTTP 200 on `http://localhost:8050/` and `http://localhost:8050/database`.
