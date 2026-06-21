# Multi-Theme Support Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add 4 user-selectable themes to Pikachu dashboard and run comprehensive Playwright UI testing.

**Architecture:** CSS custom properties already define all colors in `assets/styles.css`. Create `theme_manager.py` holding 4 `:root` variable blocks. Add a theme selector dropdown in the sidebar. On selection change, inject the selected theme's `:root` overrides.

**Tech Stack:** Streamlit (sidebar widget + session state), CSS custom properties, Playwright for UI testing

---

### Task 1: Create `src/dashboard/theme_manager.py`

**Files:**
- Create: `src/dashboard/theme_manager.py`
- No test file needed (pure CSS data + string formatting)

- [ ] **Step 1: Write the theme manager module**

```python
# -*- coding: utf-8 -*-
"""Theme definitions for Pikachu Dashboard.

Each theme is a dict of CSS custom property overrides.
ThemeManager.inject_theme_css() returns a <style> block for st.markdown().
"""

from __future__ import annotations

import streamlit as st
from typing import Dict, List, Tuple

# ── Theme Definitions ──────────────────────────────────────────────────────
# Each entry: (label, { css_var: value })
# Order: display name in dropdown, then var dict

THEMES: Dict[str, Dict[str, str]] = {
    "Pikachu Dark": {
        "--bg-primary":    "#0a0a0c",
        "--bg-secondary":  "#141419",
        "--bg-tertiary":   "#1b1c23",
        "--bg-card":       "rgba(25, 27, 36, 0.95)",
        "--bg-card-hover": "rgba(35, 38, 50, 0.95)",
        "--border-subtle": "rgba(255, 255, 255, 0.20)",
        "--border-accent": "rgba(67, 97, 238, 0.5)",
        "--text-primary":  "#ffffff",
        "--text-secondary":"#d8dee6",
        "--text-muted":    "#a3afbf",
        "--accent-blue":   "#5b7aff",
        "--accent-cyan":   "#00e5ff",
        "--accent-green":  "#00f5d4",
        "--accent-red":    "#ff4b4b",
        "--accent-amber":  "#ffbe0b",
        "--glow-blue":     "0 0 20px rgba(91, 122, 255, 0.2)",
        "--glow-cyan":     "0 0 15px rgba(0, 229, 255, 0.15)",
    },
    "Bloomberg": {
        "--bg-primary":    "#000000",
        "--bg-secondary":  "#0d0d0d",
        "--bg-tertiary":   "#1a1a1a",
        "--bg-card":       "rgba(20, 20, 20, 0.95)",
        "--bg-card-hover": "rgba(30, 30, 30, 0.95)",
        "--border-subtle": "rgba(255, 255, 255, 0.15)",
        "--border-accent": "rgba(255, 215, 0, 0.5)",
        "--text-primary":  "#ffffff",
        "--text-secondary":"#c0c0c0",
        "--text-muted":    "#808080",
        "--accent-blue":   "#ffd700",
        "--accent-cyan":   "#ffd700",
        "--accent-green":  "#00ff7f",
        "--accent-red":    "#ff4444",
        "--accent-amber":  "#ffd700",
        "--glow-blue":     "0 0 20px rgba(255, 215, 0, 0.2)",
        "--glow-cyan":     "0 0 15px rgba(255, 215, 0, 0.15)",
    },
    "Onyx": {
        "--bg-primary":    "#1a1a1a",
        "--bg-secondary":  "#222222",
        "--bg-tertiary":   "#2a2a2a",
        "--bg-card":       "rgba(40, 40, 40, 0.95)",
        "--bg-card-hover": "rgba(50, 50, 50, 0.95)",
        "--border-subtle": "rgba(255, 255, 255, 0.10)",
        "--border-accent": "rgba(107, 163, 214, 0.5)",
        "--text-primary":  "#e0e0e0",
        "--text-secondary":"#b0b0b0",
        "--text-muted":    "#808080",
        "--accent-blue":   "#6ba3d6",
        "--accent-cyan":   "#888888",
        "--accent-green":  "#6b8e6b",
        "--accent-red":    "#cc6666",
        "--accent-amber":  "#999966",
        "--glow-blue":     "0 0 20px rgba(107, 163, 214, 0.2)",
        "--glow-cyan":     "0 0 15px rgba(100, 100, 100, 0.15)",
    },
    "Dawn": {
        "--bg-primary":    "#f5f0eb",
        "--bg-secondary":  "#ffffff",
        "--bg-tertiary":   "#e8e3dc",
        "--bg-card":       "rgba(255, 255, 255, 0.95)",
        "--bg-card-hover": "rgba(240, 235, 225, 0.95)",
        "--border-subtle": "rgba(0, 0, 0, 0.15)",
        "--border-accent": "rgba(67, 97, 238, 0.5)",
        "--text-primary":  "#1a1a2e",
        "--text-secondary":"#4a4a6a",
        "--text-muted":    "#888899",
        "--accent-blue":   "#4361ee",
        "--accent-cyan":   "#00b4d8",
        "--accent-green":  "#2ec4b6",
        "--accent-red":    "#e63946",
        "--accent-amber":  "#f4a261",
        "--glow-blue":     "0 0 20px rgba(67, 97, 238, 0.15)",
        "--glow-cyan":     "0 0 15px rgba(0, 180, 216, 0.12)",
    },
}


def get_theme_names() -> List[str]:
    """Return sorted list of theme display names."""
    return list(THEMES.keys())


def build_theme_css(theme_name: str) -> str:
    """Build a <style> block with :root variable overrides for the given theme.

    Args:
        theme_name: Key in THEMES dict (e.g. "Pikachu Dark")

    Returns:
        Complete <style>...</style> block as a string.

    Raises:
        ValueError: if theme_name is not in THEMES.
    """
    if theme_name not in THEMES:
        valid = ", ".join(THEMES.keys())
        raise ValueError(f"Unknown theme '{theme_name}'. Valid: {valid}")

    vars_block = "\n".join(
        f"    {var}: {val};" for var, val in THEMES[theme_name].items()
    )
    return f"<style>:root {{\n{vars_block}\n}}</style>"


DEFAULT_THEME = "Pikachu Dark"
```

- [ ] **Step 2: Verify module imports cleanly**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -c "import sys; sys.path.insert(0, 'U:/PythonN'); from src.dashboard.theme_manager import get_theme_names, build_theme_css, DEFAULT_THEME; print(get_theme_names()); print('OK')"`
Expected: `['Bloomberg', 'Dawn', 'Onyx', 'Pikachu Dark']` then `OK`

---

### Task 2: Wire Theme Selector into pikachu.py Sidebar

**Files:**
- Modify: `src/dashboard/pikachu.py` (add import + sidebar selector + CSS injection)

- [ ] **Step 1: Add import in pikachu.py**

After the `load_css()` call around line 611, add:

```python
from src.dashboard.theme_manager import get_theme_names, build_theme_css, DEFAULT_THEME
```

- [ ] **Step 2: Initialize session state for theme**

Before `def main():` (around line 1458), add:

```python
# Initialize theme in session state
if "theme" not in st.session_state:
    st.session_state.theme = DEFAULT_THEME
```

- [ ] **Step 3: Add theme selector to the sidebar**

In the `main()` function, right after the brand section and before the expander group loop (around line 1469), add:

```python
    # ── Theme Selector ──
    selected_theme = st.sidebar.selectbox(
        "🎨 Theme",
        options=get_theme_names(),
        index=get_theme_names().index(st.session_state.theme),
        key="theme_selector",
    )
    if selected_theme != st.session_state.theme:
        st.session_state.theme = selected_theme
        st.rerun()
```

- [ ] **Step 4: Inject theme CSS before DARK_THEME_CSS**

In `main()`, right before the existing `st.markdown(DARK_THEME_CSS, ...)` line (around 1461), add:

```python
    # Inject selected theme CSS variables
    theme_css = build_theme_css(st.session_state.theme)
    st.markdown(theme_css, unsafe_allow_html=True)
```

So the injected order is: (1) `assets/styles.css` loaded by `load_css()`, (2) theme variable overrides, (3) DARK_THEME_CSS (component-specific styles that use the vars).

---

### Task 3: Restart Server & Verify

- [ ] **Step 1: Kill old server and restart**

```powershell
Get-Process -Id (Get-NetTCPConnection -LocalPort 8523).OwningProcess -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
```

Then manually restart for testing.

- [ ] **Step 2: Select each theme from dropdown**

Open http://localhost:8523 → verify: (1) Theme dropdown appears in sidebar, (2) Selecting a different theme changes colors, (3) No console errors in dev tools.

- [ ] **Step 3: Check backend log**

`Get-Content U:\PythonN\st_err.log -Tail 10` → no tracebacks.

---

### Task 4: Playwright Full UI Test — Navigate Every Page on Default Theme

- [ ] **Step 1: Navigate to dashboard, verify brand + theme dropdown render**

- [ ] **Step 2: Click through every section and page:**

| Section | Pages |
|---------|-------|
| DATA HUB | Database Viewer, Curve Browser, Worksheets, Variable Workshop |
| EQUITIES | Equities Monitor |
| RATES | Rates Analytics |
| FX | FX Volatility, Cross-Asset Corr, CFETS Model |
| ANALYSIS | QuantLib Pricer, Data Analysis, Economics, Macro Surprise, CB Policy, COT Positioning, FX Carry Model, ... |
| PLANNING | Scenario Planner |
| COMMODITIES | Commodity Monitor |
| AI | Quantamental, Signal Radar, T-Agents, Macro Monitor |
| OTHER ENGINES | XVA, LLM Assistant, RiskV, BFIX, Kronos AI, Demark, Trade Expression, Vision Quant, CBBC, Seasonality, Macro Scoring, Strategy Backtester |

- [ ] **Step 3: Verify 0 console errors after full navigation tour**

- [ ] **Step 4: Switch to Bloomberg theme, repeat navigation (spot-check 5 key pages)**

- [ ] **Step 5: Switch to Onyx theme, spot-check 3 pages**

- [ ] **Step 6: Switch to Dawn theme, spot-check 3 pages**

- [ ] **Step 7: Final console error check + backend log check**
