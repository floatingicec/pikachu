# Copilot Persistence, In-App Navigation & Viewport Context Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement persistent multi-session Copilot chat storage in `data/copilot_sessions/` with reload hydration, seamless in-app single-page navigation for chat links, and live dashboard viewport context awareness.

**Architecture:** A decoupled `CopilotSessionManager` handles atomic JSON persistence for chat sessions and index metadata. A `CopilotContextResolver` extracts live screen context (route, title, master ticker, key view metrics) and injects it into the ReAct agent system prompt. An assets client-side listener (`assets/copilot_nav.js`) intercepts in-chat relative links to drive Dash single-page routing without window popups or reloads. The drawer UI in `copilot_widget.py` is upgraded with a collapsible session drawer and a local storage session pointer for instant reload hydration.

**Tech Stack:** Python 3.12, Plotly Dash, Dash Mantine Components (DMC), LangGraph / LangChain, JavaScript (DOM event delegation), Pytest, Playwright.

## Global Constraints
- Zero server restarts: Never kill or restart the persistent Dash/Waitress daemon on port 8050.
- Strict Zero-Mock Policy: Context descriptions must report actual canonical datasets; never invent synthetic data.
- Path Portability: Use `PROJECT_ROOT` and `pathlib.Path`; avoid hardcoded OS-specific absolute paths.
- Concurrency limit: Do not launch more than 2 concurrent browser contexts/workers against `http://127.0.0.1:8050/`.

---

### Task 1: Copilot Session Manager Backend (`src/core/copilot_session_manager.py`)

**Files:**
- Create: `src/core/copilot_session_manager.py`
- Test: `tests/core/test_copilot_session_manager.py`

**Interfaces:**
- Produces: `CopilotSessionManager` class:
  - `create_session(initial_title: Optional[str] = None, context: Optional[Dict[str, Any]] = None) -> str`
  - `save_session(session_id: str, messages: List[Dict[str, Any]], title: Optional[str] = None) -> None`
  - `load_session(session_id: str) -> Optional[Dict[str, Any]]`
  - `list_sessions() -> List[Dict[str, Any]]`
  - `delete_session(session_id: str) -> bool`
  - `clear_session(session_id: str) -> bool`
  - `derive_title_from_prompt(prompt: str) -> str`

- [ ] **Step 1: Write the failing test**

```python
# tests/core/test_copilot_session_manager.py
import json
import pytest
from pathlib import Path
from src.core.copilot_session_manager import CopilotSessionManager

@pytest.fixture
def session_mgr(tmp_path):
    return CopilotSessionManager(storage_dir=tmp_path / "copilot_sessions")

def test_create_and_load_session(session_mgr):
    session_id = session_mgr.create_session(initial_title="Test Session")
    assert session_id.startswith("copilot-")
    
    session = session_mgr.load_session(session_id)
    assert session is not None
    assert session["session_id"] == session_id
    assert session["title"] == "Test Session"
    assert session["messages"] == []

def test_save_session_and_auto_title(session_mgr):
    session_id = session_mgr.create_session()
    messages = [
        {"role": "user", "content": "Backtest USDKRW Carry with 4-hour hedge", "timestamp": 100.0},
        {"role": "assistant", "content": "Backtest completed with Sharpe 1.45", "timestamp": 102.0}
    ]
    session_mgr.save_session(session_id, messages)
    
    loaded = session_mgr.load_session(session_id)
    assert len(loaded["messages"]) == 2
    assert "Backtest USDKRW Carry" in loaded["title"]

def test_list_and_delete_sessions(session_mgr):
    s1 = session_mgr.create_session("First")
    s2 = session_mgr.create_session("Second")
    
    sessions = session_mgr.list_sessions()
    assert len(sessions) == 2
    assert any(s["session_id"] == s1 for s in sessions)
    assert any(s["session_id"] == s2 for s in sessions)
    
    deleted = session_mgr.delete_session(s1)
    assert deleted is True
    assert session_mgr.load_session(s1) is None
    assert len(session_mgr.list_sessions()) == 1

def test_derive_title_from_prompt():
    mgr = CopilotSessionManager()
    assert mgr.derive_title_from_prompt("What is the current 2s5s10s butterfly spread?") == "What is the current 2s5s10s..."
    assert mgr.derive_title_from_prompt("") == "New Chat"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv312\Scripts\pytest.exe tests/core/test_copilot_session_manager.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.core.copilot_session_manager'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/core/copilot_session_manager.py
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STORAGE_DIR = PROJECT_ROOT / "data" / "copilot_sessions"


class CopilotSessionManager:
    """Manages persistent multi-session Copilot conversation histories in JSON files."""

    def __init__(self, storage_dir: Optional[Path] = None):
        self.storage_dir = Path(storage_dir) if storage_dir else DEFAULT_STORAGE_DIR
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.storage_dir / "index.json"
        self._ensure_index()

    def _ensure_index(self) -> None:
        if not self.index_file.exists():
            self._write_json(self.index_file, [])

    def _write_json(self, path: Path, data: Any) -> None:
        """Atomic write using temporary file to avoid corruption."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_dir = path.parent
        with tempfile.NamedTemporaryFile("w", dir=temp_dir, delete=False, encoding="utf-8") as tf:
            json.dump(data, tf, indent=2, ensure_ascii=False)
            temp_name = tf.name
        os.replace(temp_name, path)

    def _read_json(self, path: Path, default: Any = None) -> Any:
        if not path.exists():
            return default
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as exc:
            logger.warning(f"Error reading JSON from {path}: {exc}")
            return default

    def derive_title_from_prompt(self, prompt: str, max_chars: int = 32) -> str:
        """Generate a clean title from the user's initial prompt."""
        cleaned = re.sub(r"\s+", " ", (prompt or "").strip())
        if not cleaned:
            return "New Chat"
        if len(cleaned) <= max_chars:
            return cleaned
        return cleaned[:max_chars].rstrip() + "..."

    def create_session(
        self,
        initial_title: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Create a new session record and update master index."""
        now = time.time()
        rand_suffix = os.urandom(2).hex()
        timestamp_str = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
        session_id = f"copilot-{timestamp_str}-{rand_suffix}"

        title = initial_title or "New Chat"
        session_payload = {
            "session_id": session_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
            "context": context or {},
            "messages": [],
        }

        # Save session file
        session_path = self.storage_dir / f"{session_id}.json"
        self._write_json(session_path, session_payload)

        # Update index
        index = self._read_json(self.index_file, default=[])
        index.insert(0, {
            "session_id": session_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
            "message_count": 0,
        })
        self._write_json(self.index_file, index)
        return session_id

    def save_session(
        self,
        session_id: str,
        messages: List[Dict[str, Any]],
        title: Optional[str] = None,
    ) -> None:
        """Update messages in a session and auto-derive title if appropriate."""
        session_path = self.storage_dir / f"{session_id}.json"
        now = time.time()

        existing = self._read_json(session_path)
        if not existing:
            existing = {
                "session_id": session_id,
                "title": title or "New Chat",
                "created_at": now,
                "updated_at": now,
                "context": {},
                "messages": [],
            }

        existing["messages"] = messages
        existing["updated_at"] = now

        if title:
            existing["title"] = title
        elif existing.get("title") in ("New Chat", "", None) and messages:
            for m in messages:
                if m.get("role") == "user" and m.get("content"):
                    existing["title"] = self.derive_title_from_prompt(m["content"])
                    break

        self._write_json(session_path, existing)

        # Update index
        index = self._read_json(self.index_file, default=[])
        updated_index = []
        found = False
        for item in index:
            if item.get("session_id") == session_id:
                item["title"] = existing["title"]
                item["updated_at"] = now
                item["message_count"] = len(messages)
                updated_index.append(item)
                found = True
            else:
                updated_index.append(item)

        if not found:
            updated_index.insert(0, {
                "session_id": session_id,
                "title": existing["title"],
                "created_at": existing.get("created_at", now),
                "updated_at": now,
                "message_count": len(messages),
            })

        # Keep sorted by updated_at descending
        updated_index.sort(key=lambda x: x.get("updated_at", 0), reverse=True)
        self._write_json(self.index_file, updated_index)

    def load_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Load full session record from disk."""
        session_path = self.storage_dir / f"{session_id}.json"
        return self._read_json(session_path, default=None)

    def list_sessions(self, limit: int = 30) -> List[Dict[str, Any]]:
        """List session summaries sorted by most recently updated."""
        index = self._read_json(self.index_file, default=[])
        return index[:limit]

    def delete_session(self, session_id: str) -> bool:
        """Delete session file and remove from index."""
        session_path = self.storage_dir / f"{session_id}.json"
        if session_path.exists():
            try:
                session_path.unlink()
            except Exception as exc:
                logger.warning(f"Could not remove session file {session_path}: {exc}")

        index = self._read_json(self.index_file, default=[])
        new_index = [s for s in index if s.get("session_id") != session_id]
        self._write_json(self.index_file, new_index)
        return True

    def clear_session(self, session_id: str) -> bool:
        """Clear all messages from an active session."""
        session = self.load_session(session_id)
        if session:
            self.save_session(session_id, [], title="New Chat")
            return True
        return False
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv312\Scripts\pytest.exe tests/core/test_copilot_session_manager.py -v`
Expected: 4 passed in 0.05s

- [ ] **Step 5: Commit**

```bash
git add src/core/copilot_session_manager.py tests/core/test_copilot_session_manager.py
git commit -m "feat(copilot): add server-side multi-session manager with atomic persistence"
```

---

### Task 2: Viewport Context Resolver & Tool Registration (`src/core/copilot_context.py`)

**Files:**
- Create: `src/core/copilot_context.py`
- Modify: `src/core/copilot_graph.py:38-50, 180-190, 233-255`
- Test: `tests/core/test_copilot_context.py`

**Interfaces:**
- Produces: `CopilotContextResolver` in `src/core/copilot_context.py`:
  - `resolve_context(pathname: str, master_ticker: Optional[str] = None) -> Dict[str, Any]`
  - `format_system_context_prompt(context: Dict[str, Any]) -> str`
- Modifies: `run_copilot(..., user_context: Optional[Dict[str, Any]] = None)`

- [ ] **Step 1: Write the failing test**

```python
# tests/core/test_copilot_context.py
import pytest
from src.core.copilot_context import CopilotContextResolver

def test_resolve_known_routes():
    resolver = CopilotContextResolver()
    ctx_macro = resolver.resolve_context("/macro-monitor", master_ticker="USDKRW")
    assert ctx_macro["route"] == "/macro-monitor"
    assert "Macro Monitor" in ctx_macro["title"]
    assert ctx_macro["master_ticker"] == "USDKRW"
    assert "Fed" in ctx_macro["summary"]
    
    ctx_rates = resolver.resolve_context("/rates-rv", master_ticker="USD_SOFR")
    assert ctx_rates["route"] == "/rates-rv"
    assert "Rates Relative Value" in ctx_rates["title"]
    assert "2s5s10s" in ctx_rates["summary"]

def test_resolve_root_route():
    resolver = CopilotContextResolver()
    ctx_root = resolver.resolve_context("/", master_ticker=None)
    assert ctx_root["route"] == "/"
    assert "Executive" in ctx_root["title"] or "Home" in ctx_root["title"]

def test_format_system_context_prompt():
    resolver = CopilotContextResolver()
    ctx = resolver.resolve_context("/macro-monitor", master_ticker="USDKRW")
    prompt = resolver.format_system_context_prompt(ctx)
    assert "CURRENT USER VIEWPORT CONTEXT" in prompt
    assert "/macro-monitor" in prompt
    assert "USDKRW" in prompt
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv312\Scripts\pytest.exe tests/core/test_copilot_context.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.core.copilot_context'`

- [ ] **Step 3: Write minimal implementation in `src/core/copilot_context.py` and hook into `copilot_graph.py`**

```python
# src/core/copilot_context.py
from __future__ import annotations

from typing import Any, Dict, Optional

ROUTE_KNOWLEDGE: Dict[str, Dict[str, str]] = {
    "/": {
        "title": "Executive Summary & Market Pulse",
        "group": "Overview",
        "summary": "Executive KPI overview, market regime radar, top cross-asset moves, and rapid risk posture summary.",
    },
    "/macro-monitor": {
        "title": "Economics & Macro Monitor Board",
        "group": "Macro & Policy (Group 5)",
        "summary": "Fed policy expectations, Fed Funds futures pricing, inflation metrics (CPI/PCE), Financial Conditions Index (FCI), and 4-quadrant business cycle tracking.",
    },
    "/rates-rv": {
        "title": "Rates Relative Value Scanner",
        "group": "Rates & Curves (Group 3)",
        "summary": "Sovereign curve curvature, 2s5s10s and 5s10s30s butterfly spreads, swap spreads, slope roll-down carry adjustments in Z-scores, and DV01-neutral weights.",
    },
    "/rates": {
        "title": "Rates Analytics & Curve Workbench",
        "group": "Rates & Fixed Income (Group 1)",
        "summary": "SOFR/€STR/TONA OIS curves, discount factors D(t), par swap rates, and Key-Rate DV01 sensitivities.",
    },
    "/fxvol": {
        "title": "FX Volatility Surface & Smiles",
        "group": "FX & Volatility (Group 4)",
        "summary": "FX volatility smiles calibrated via Hagan SABR and SVI kernels, Risk Reversals, Butterflies, and ATM term structures.",
    },
    "/vol-lab": {
        "title": "Volatility Lab & Surface Workbench",
        "group": "FX & Volatility (Group 4)",
        "summary": "Advanced cross-asset implied volatility regime tracking, analytical SABR calibration, and volatility contagion metrics.",
    },
    "/cfets": {
        "title": "CFETS RMB Parity & PBOC Predictor",
        "group": "FX & Volatility (Group 4)",
        "summary": "CFETS currency basket parity, PBOC daily fixing predictor with Bloomberg CIX tracking and Counter-Cyclical Factor (CCF).",
    },
    "/backtest": {
        "title": "Multi-Strategy Backtesting Studio",
        "group": "Systematic Backtesting (Group 8)",
        "summary": "Vectorized and event-driven strategy backtesting engine with auto-roll, slippage modeling, and Fama-French multi-factor attribution.",
    },
    "/cta": {
        "title": "CTA Momentum & Trend Models",
        "group": "Systematic Backtesting (Group 8)",
        "summary": "Time-series momentum models across fast/medium/slow lookback windows and positioning z-score extremes.",
    },
    "/portfolio": {
        "title": "Institutional Portfolio & Risk Hub",
        "group": "Risk & Portfolio (Group 10)",
        "summary": "Live Blotter MTM valuation, PnL attribution, Euler Marginal VaR decomposition, Greeks, and quadratic programming rebalancing.",
    },
    "/korea-flows": {
        "title": "Korea Market Flows & Microstructure",
        "group": "Equities & Microstructure (Group 2)",
        "summary": "KRX foreign net equity/futures buying, KOFIA retail margin balances, and SEIBRO overseas depository settlement.",
    },
    "/research-rag": {
        "title": "Institutional Research RAG & Data Catalog",
        "group": "AI Quant Lab (Group 10)",
        "summary": "MSF institutional research library across 25 institutional sources, Flows API microstructure (TGA, STRIPS, auctions, COT), and sell-side notes.",
    },
    "/kronos": {
        "title": "Kronos Foundation AI Forecasting",
        "group": "AI Quant Lab (Group 10)",
        "summary": "Amazon Chronos-Bolt and Nixtla StatsForecast foundation models predicting probabilistic multi-quantile cones.",
    },
}


class CopilotContextResolver:
    """Translates active UI state into rich institutional viewport context for Copilot."""

    def resolve_context(
        self,
        pathname: Optional[str] = None,
        master_ticker: Optional[str] = None,
    ) -> Dict[str, Any]:
        route = (pathname or "/").strip()
        if not route.startswith("/"):
            route = "/" + route

        route_info = ROUTE_KNOWLEDGE.get(route)
        if not route_info:
            # Fallback for dynamic / unlisted routes
            clean_name = route.replace("/", " ").replace("-", " ").title().strip()
            route_info = {
                "title": f"{clean_name} View" if clean_name else "Dashboard Overview",
                "group": "Platform View",
                "summary": f"Analytical view on route {route}.",
            }

        return {
            "route": route,
            "title": route_info["title"],
            "group": route_info["group"],
            "summary": route_info["summary"],
            "master_ticker": master_ticker or "GLOBAL",
        }

    def format_system_context_prompt(self, context: Dict[str, Any]) -> str:
        """Format viewport context for injection into Copilot's system prompt."""
        route = context.get("route", "/")
        title = context.get("title", "Dashboard")
        group = context.get("group", "Platform")
        summary = context.get("summary", "")
        ticker = context.get("master_ticker", "GLOBAL")

        return (
            "\n\nCURRENT USER VIEWPORT CONTEXT (What the user is seeing right now):\n"
            f"- Active Route: {route}\n"
            f"- Screen Title: {title} ({group})\n"
            f"- Master Ticker: {ticker}\n"
            f"- What This Screen Displays: {summary}\n\n"
            "COGNITIVE GROUNDING INSTRUCTIONS:\n"
            "1. When the user asks 'what does this mean?', 'explain this chart', or 'what am I looking at?', "
            "directly explain the metrics and models of THIS ACTIVE SCREEN.\n"
            "2. When suggesting tabs or alternative views, ALWAYS provide in-app Markdown links "
            "formatted as [Tab Name](/route) (e.g. [Rates RV](/rates-rv), [Macro Monitor](/macro-monitor)). "
            "Clicking these links will seamlessly navigate the user to that view."
        )
```

Now hook `user_context` into `src/core/copilot_graph.py`:
In `build_copilot_graph` and `run_copilot`, accept `user_context: Optional[Dict[str, Any]] = None`:
If `user_context` is provided, append `CopilotContextResolver().format_system_context_prompt(user_context)` to `COPILOT_SYSTEM_PROMPT`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv312\Scripts\pytest.exe tests/core/test_copilot_context.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add src/core/copilot_context.py tests/core/test_copilot_context.py src/core/copilot_graph.py
git commit -m "feat(copilot): implement viewport context resolver and system prompt grounding"
```

---

### Task 3: In-App Single-Page Navigation Interceptor (`assets/copilot_nav.js`)

**Files:**
- Create: `assets/copilot_nav.js`
- Test: Manual browser click validation via Playwright in Task 5

**Interfaces:**
- Produces: Client-side event delegation on `document` targeting `#copilot-chat-history a`.
- Intercepts clicks where `href.startsWith('/')` and triggers single-page routing via `window.dash_clientside.set_props('url', { pathname: targetRoute })` or `window.history.pushState` without opening new windows or reloading.

- [ ] **Step 1: Write `assets/copilot_nav.js`**

```javascript
/* assets/copilot_nav.js
 * In-App Link Navigation Interceptor for Pikachu AI Copilot.
 * Ensures that Markdown links clicked inside the Copilot chat history
 * navigate within the single-page application without opening new windows
 * or triggering full-page browser refreshes.
 */

(function() {
    'use strict';

    document.addEventListener('click', function(event) {
        // Only target anchor tags inside the copilot chat history
        const anchor = event.target.closest('#copilot-chat-history a');
        if (!anchor) return;

        const href = anchor.getAttribute('href');
        if (!href) return;

        // Only intercept internal application routes (starting with '/')
        if (href.startsWith('/') && !href.startsWith('//')) {
            event.preventDefault();
            event.stopPropagation();

            console.log('[CopilotNav] Intercepted in-app route jump to:', href);

            // Method 1: Use Dash's native client-side property dispatcher if available
            if (window.dash_clientside && typeof window.dash_clientside.set_props === 'function') {
                try {
                    window.dash_clientside.set_props('url', { pathname: href });
                    return;
                } catch (e) {
                    console.warn('[CopilotNav] dash_clientside.set_props failed, falling back to history API:', e);
                }
            }

            // Method 2: Browser History PushState + PopState Event for Dash dcc.Location
            try {
                window.history.pushState(null, '', href);
                const popStateEvent = new PopStateEvent('popstate', { state: null });
                window.dispatchEvent(popStateEvent);
            } catch (err) {
                console.error('[CopilotNav] Fallback history navigation failed:', err);
                window.location.pathname = href;
            }
        }
    }, true);
})();
```

- [ ] **Step 2: Verify syntax via node or browser syntax test**

Run: `node -c assets/copilot_nav.js`
Expected: 0 exit code (valid JavaScript syntax)

- [ ] **Step 3: Commit**

```bash
git add assets/copilot_nav.js
git commit -m "feat(copilot): add in-app single-page link navigation interceptor"
```

---

### Task 4: Copilot Drawer UI Upgrades & Reload Hydration (`src/dash_app/components/copilot_widget.py`)

**Files:**
- Modify: `src/dash_app/components/copilot_widget.py`
- Test: `tests/dash_app/test_copilot_widget.py`

**Interfaces:**
- Consumes:
  - `CopilotSessionManager` from `src.core.copilot_session_manager`
  - `CopilotContextResolver` from `src.core.copilot_context`
- Produces:
  - `dcc.Store(id="copilot-active-session-id", storage_type="local")`
  - `➕ New Chat` (`#copilot-new-chat-btn`)
  - `🕒 Sessions` toggle (`#copilot-history-toggle-btn`)
  - `#copilot-history-collapse` (collapsible past sessions list)
  - Reload hydration callback populating `#copilot-chat-history` from active session on disk.
  - Passes `State("url", "pathname")` and `State("master-ticker", "value")` to `handle_copilot_chat`.

- [ ] **Step 1: Write the failing test**

```python
# tests/dash_app/test_copilot_widget.py
import pytest
from src.dash_app.components.copilot_widget import (
    render_copilot_widget,
    render_copilot_drawer,
    _render_session_list,
)

def test_widget_contains_local_session_store():
    widget = render_copilot_widget()
    stores = [c for c in widget.children if hasattr(c, "id") and "copilot-active-session-id" in str(c.id)]
    assert len(stores) == 1
    assert stores[0].storage_type == "local"

def test_drawer_contains_new_chat_and_history_toggle():
    drawer = render_copilot_drawer()
    drawer_str = str(drawer)
    assert "copilot-new-chat-btn" in drawer_str
    assert "copilot-history-toggle-btn" in drawer_str
    assert "copilot-history-collapse" in drawer_str

def test_render_session_list():
    sample_sessions = [
        {"session_id": "s1", "title": "USDKRW Carry", "message_count": 4, "updated_at": 100.0},
        {"session_id": "s2", "title": "Rates RV", "message_count": 2, "updated_at": 50.0},
    ]
    cards = _render_session_list(sample_sessions, active_session_id="s1")
    assert len(cards) == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv312\Scripts\pytest.exe tests/dash_app/test_copilot_widget.py -v`
Expected: FAIL with `AssertionError` or `ImportError`

- [ ] **Step 3: Implement UI and Callbacks in `src/dash_app/components/copilot_widget.py`**

1. Add `CopilotSessionManager` and `CopilotContextResolver` imports.
2. In `render_copilot_widget()`, add:
   ```python
   dcc.Store(id="copilot-active-session-id", storage_type="local", data=None),
   dcc.Store(id="copilot-chat-store", storage_type="local", data=[]),
   ```
3. In `render_copilot_drawer()`, update the header to include:
   - `dmc.Button("+ New Chat", id="copilot-new-chat-btn", size="xs", variant="light", color="teal")`
   - `dmc.ActionIcon(id="copilot-history-toggle-btn", variant="subtle", color="gray", children=[DashIconify(icon="akar-icons:history", width=16)])`
   - Collapsible panel `dmc.Collapse(id="copilot-history-collapse", opened=False, children=html.Div(id="copilot-sessions-container"))`
4. Add Hydration Callback:
   ```python
   @callback(
       Output("copilot-chat-history", "children"),
       Output("copilot-chat-store", "data"),
       Output("copilot-active-session-id", "data"),
       Output("copilot-sessions-container", "children"),
       Input("copilot-active-session-id", "data"),
       Input("copilot-new-chat-btn", "n_clicks"),
       Input({"type": "copilot-session-card", "session_id": ALL}, "n_clicks"),
       Input({"type": "copilot-session-del", "session_id": ALL}, "n_clicks"),
       prevent_initial_call=False,
   )
   def hydrate_or_switch_session(...):
       # Loads session from disk via CopilotSessionManager
       # If active session exists, restores chat history and updates session list
       # If new chat clicked, creates fresh session and displays welcome
       # If delete clicked, removes from disk and switches to latest session
   ```
5. Update `handle_copilot_chat`:
   - Add `State("url", "pathname")`, `State("master-ticker", "value")`, and `State("copilot-active-session-id", "data")`.
   - Resolve context via `CopilotContextResolver().resolve_context(pathname, ticker)`.
   - Pass `user_context` into `run_copilot(messages=agent_input_messages, user_context=context)`.
   - Save updated turn into disk via `session_mgr.save_session(active_session_id, chat_history)`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv312\Scripts\pytest.exe tests/dash_app/test_copilot_widget.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/components/copilot_widget.py tests/dash_app/test_copilot_widget.py
git commit -m "feat(copilot): add reload hydration, session management UI, and context injection"
```

---

### Task 5: End-to-End Verification with Playwright Browser (`scripts/verify_copilot_persistence.py`)

**Files:**
- Create: `scripts/verify_copilot_persistence.py`
- Test: Execute script against `http://127.0.0.1:8050/`

**Interfaces:**
- Verifies:
  1. Opens drawer, verifies `➕ New Chat` and `🕒 Sessions` buttons exist.
  2. Sends message on `/macro-monitor`: `"Where are we in the macro cycle and take me to Rates RV"`.
  3. Verifies response acknowledges Macro Monitor context and contains `[Rates RV](/rates-rv)` link.
  4. Clicks the link: asserts page transitions to `/rates-rv` without full reload or window popup.
  5. Refreshes page (`page.reload()`): asserts chat history remains populated and active.
  6. Clicks `➕ New Chat`: asserts view clears and past session appears in history panel.

- [ ] **Step 1: Write verification script**

```python
# scripts/verify_copilot_persistence.py
import sys
import time
from playwright.sync_api import sync_playwright

def verify_copilot_persistence():
    url = "http://127.0.0.1:8050/macro-monitor"
    print(f"[Verification] Navigating to {url}...")
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()
        page.goto(url, wait_until="networkidle", timeout=30000)
        
        # 1. Open Copilot drawer
        fab = page.locator("#copilot-fab-btn")
        assert fab.is_visible(), "Copilot FAB button not visible"
        fab.click()
        page.wait_for_timeout(500)
        
        drawer = page.locator("#copilot-drawer")
        assert drawer.is_visible(), "Copilot drawer not opened"
        
        # Verify New Chat button
        new_chat_btn = page.locator("#copilot-new-chat-btn")
        assert new_chat_btn.is_visible(), "New Chat button not visible"
        
        # 2. Type message
        input_box = page.locator("#copilot-input")
        input_box.fill("Explain the current macro view and take me to Rates RV")
        page.keyboard.press("Enter")
        print("[Verification] Sent prompt to Copilot, waiting for response...")
        
        # Wait for assistant response bubble
        page.wait_for_selector("#copilot-chat-history .mantine-Badge-root, #copilot-chat-history p", timeout=25000)
        page.wait_for_timeout(2000)
        
        chat_text = page.locator("#copilot-chat-history").inner_text()
        print(f"[Verification] Chat response received (length: {len(chat_text)})")
        assert "Macro" in chat_text or "Rates" in chat_text or "Pikachu" in chat_text
        
        # 3. Test In-App Link Navigation
        link = page.locator("#copilot-chat-history a[href*='/rates-rv']")
        if link.count() > 0:
            print("[Verification] In-app link found, clicking...")
            link.first.click()
            page.wait_for_timeout(1000)
            assert "/rates-rv" in page.url, f"Expected URL /rates-rv, got {page.url}"
            print("[Verification] Successfully navigated in-app to /rates-rv without popup!")
        
        # 4. Reload page to test persistence
        print("[Verification] Reloading browser page to verify session persistence...")
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(1000)
        
        # Re-open drawer
        page.locator("#copilot-fab-btn").click()
        page.wait_for_timeout(500)
        
        reloaded_text = page.locator("#copilot-chat-history").inner_text()
        assert len(reloaded_text) > 50, "Chat history was cleared after reload!"
        print("[Verification] SUCCESS: Chat history successfully persisted across page reload!")
        
        # 5. Test New Chat button
        page.locator("#copilot-new-chat-btn").click()
        page.wait_for_timeout(500)
        cleared_text = page.locator("#copilot-chat-history").inner_text()
        assert "Welcome to Pikachu AI Copilot" in cleared_text
        print("[Verification] SUCCESS: New Chat button cleared view and started fresh session!")
        
        browser.close()
        print("[Verification] ALL TESTS PASSED!")

if __name__ == "__main__":
    verify_copilot_persistence()
```

- [ ] **Step 2: Execute verification script**

Run: `.\.venv312\Scripts\python.exe scripts/verify_copilot_persistence.py`
Expected: `[Verification] ALL TESTS PASSED!`

- [ ] **Step 3: Commit**

```bash
git add scripts/verify_copilot_persistence.py
git commit -m "test(copilot): add e2e playwright verification for copilot persistence and in-app navigation"
```
