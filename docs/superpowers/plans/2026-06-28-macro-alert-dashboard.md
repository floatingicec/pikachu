# Macro Alert & Trade Formulation Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Streamlit dashboard tab that monitors the 7-pillar macro composite, triggers alerts on threshold breaches, and suggests macro trades based on a hardcoded playbook.

**Architecture:** We will extract the logic for alerting and playbook generation into a testable backend module (`src/risk/macro_alert_logic.py`). The frontend (`src/dashboard/macro_alert_tab.py`) will import this logic and render the Streamlit UI, including a Plotly radar chart. We will then hook the new tab into `src/dashboard/pikachu.py`.

**Tech Stack:** Python, Streamlit, Plotly, Pytest, Pandas.

---

### Task 1: Alert and Playbook Logic Engine

**Files:**
- Create: `src/risk/macro_alert_logic.py`
- Create: `tests/risk/test_macro_alert_logic.py`

- [ ] **Step 1: Write the failing tests for alerts and playbook**

```python
# tests/risk/test_macro_alert_logic.py
import pytest
from src.risk.macro_alert_logic import check_alert_thresholds, get_regime_playbook

def test_check_alert_thresholds():
    # Test breach > 1.5
    alert = check_alert_thresholds(current_z=1.6, previous_z=1.0)
    assert alert['is_alert'] is True
    assert "Extreme Expansionary" in alert['message']

    # Test breach < -1.5
    alert = check_alert_thresholds(current_z=-1.6, previous_z=-1.0)
    assert alert['is_alert'] is True
    assert "Extreme Contractionary" in alert['message']

    # Test velocity (change > 0.5)
    alert = check_alert_thresholds(current_z=0.8, previous_z=0.2)
    assert alert['is_alert'] is True
    assert "Rapid Velocity" in alert['message']

    # Test no alert
    alert = check_alert_thresholds(current_z=0.5, previous_z=0.4)
    assert alert['is_alert'] is False

def test_get_regime_playbook():
    playbook = get_regime_playbook(regime="Contractionary / Risk-Off", dominant_pillar="Volatility")
    assert "Long USD" in playbook
    assert "Long Duration" in playbook
    
    playbook_exp = get_regime_playbook(regime="Expansionary / Risk-On", dominant_pillar="Chinese Macro")
    assert "Long Base Metals" in playbook_exp
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/risk/test_macro_alert_logic.py -v`
Expected: FAIL (ModuleNotFoundError or ImportError)

- [ ] **Step 3: Write minimal implementation**

```python
# src/risk/macro_alert_logic.py

def check_alert_thresholds(current_z: float, previous_z: float) -> dict:
    if current_z > 1.5:
        return {"is_alert": True, "message": f"Extreme Expansionary levels reached (Z: {current_z})"}
    if current_z < -1.5:
        return {"is_alert": True, "message": f"Extreme Contractionary levels reached (Z: {current_z})"}
    
    if abs(current_z - previous_z) >= 0.5:
        direction = "upward" if current_z > previous_z else "downward"
        return {"is_alert": True, "message": f"Rapid Velocity detected: {direction} shift of {abs(current_z - previous_z):.2f}"}
        
    return {"is_alert": False, "message": ""}

def get_regime_playbook(regime: str, dominant_pillar: str) -> str:
    if "Contractionary" in regime:
        if "Volatility" in dominant_pillar:
            return "- **Theme**: Risk-Off via Volatility Shock\n- **Trades**: Long USD, Long Duration, Short High Beta EM"
        return "- **Theme**: Broad Contraction\n- **Trades**: Defensive posture, receive rates, long USD"
    
    if "Expansionary" in regime:
        if "Chinese Macro" in dominant_pillar:
            return "- **Theme**: China-Led Expansion\n- **Trades**: Long Base Metals, Long AUD, Short USD"
        return "- **Theme**: Broad Expansion\n- **Trades**: Pro-cyclical equity, short USD, short duration"
        
    return "- **Theme**: Neutral/Transitioning\n- **Trades**: Relative value trades, carry optimization"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/risk/test_macro_alert_logic.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/risk/test_macro_alert_logic.py src/risk/macro_alert_logic.py
git commit -m "feat(risk): add macro alert thresholds and playbook logic"
```

### Task 2: Build the Dashboard UI Tab

**Files:**
- Create: `src/dashboard/macro_alert_tab.py`

- [ ] **Step 1: Write the Streamlit tab UI layout**

```python
# src/dashboard/macro_alert_tab.py
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from src.risk.macro_alert_logic import check_alert_thresholds, get_regime_playbook

# Note to implementing agent: Adapt the mock data fetch below to use the 
# actual data fetcher in src/risk/macro_surprise_monitor.py

def render_radar_chart(pillar_data):
    fig = go.Figure(data=go.Scatterpolar(
      r=list(pillar_data.values()),
      theta=list(pillar_data.keys()),
      fill='toself'
    ))
    fig.update_layout(polar=dict(radialaxis=dict(visible=True, range=[-3, 3])), showlegend=False)
    return fig

def render_macro_alert_tab():
    st.header("Macro Alert & Trade Formulation")
    
    # Mock data payload
    current_composite_z = 1.6
    prev_composite_z = 0.9
    current_regime = "Expansionary / Risk-On"
    dominant_pillar = "Chinese Macro"
    pillar_scores = {
        "Chinese Macro": 2.1, "Breakevens": 1.1, "Yield Curve": 0.5, 
        "FX Sentiment": 1.2, "Credit": 0.8, "FCI": 1.5, "Vol": 1.0
    }
    
    st.subheader(f"Current Regime: {current_regime}")
    
    alert = check_alert_thresholds(current_composite_z, prev_composite_z)
    if alert["is_alert"]:
        st.error(f"🚨 **ALERT**: {alert['message']}")
    else:
        st.success("✅ Macro composite is within normal bounds.")
        
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("### 7-Pillar Breakdown")
        fig = render_radar_chart(pillar_scores)
        st.plotly_chart(fig, use_container_width=True)
        
    with col2:
        st.markdown("### Significant Movers (1M / 3M)")
        # Mock significant movers table
        movers_df = pd.DataFrame([
            {"Pillar": "Chinese Macro", "1M Change (Z)": "+1.2", "3M Change (Z)": "+2.0"},
            {"Pillar": "FCI", "1M Change (Z)": "+0.8", "3M Change (Z)": "+1.1"}
        ])
        st.dataframe(movers_df, hide_index=True)
        
    st.divider()
    
    st.markdown("### 💡 Actionable Trade Formulation")
    playbook_md = get_regime_playbook(current_regime, dominant_pillar)
    st.markdown(playbook_md)
```

- [ ] **Step 2: Commit**

```bash
git add src/dashboard/macro_alert_tab.py
git commit -m "feat(dashboard): build macro alert and formulation UI components"
```

### Task 3: Integrate Tab into Main Dashboard

**Files:**
- Modify: `src/dashboard/pikachu.py`

- [ ] **Step 1: Wire the new tab into the navigation menu**

```bash
# Agent Action: Inspect src/dashboard/pikachu.py to find the tab navigation list (usually st.sidebar.radio or st.tabs).
grep -n "st.sidebar.radio" src/dashboard/pikachu.py || grep -n "st.tabs" src/dashboard/pikachu.py
```

- [ ] **Step 2: Modify `pikachu.py`**

Modify `src/dashboard/pikachu.py` to import `render_macro_alert_tab` and call it when the user selects "Macro Alerts" from the menu.

*(Example snippet)*
```python
from src.dashboard.macro_alert_tab import render_macro_alert_tab

# ... inside the navigation logic ...
# elif selection == "Macro Alerts":
#     render_macro_alert_tab()
```

- [ ] **Step 3: Run the dashboard to verify compile (Dry Run)**

Run: `python -m py_compile src/dashboard/pikachu.py src/dashboard/macro_alert_tab.py`
Expected: Silent completion (no syntax errors)

- [ ] **Step 4: Commit**

```bash
git add src/dashboard/pikachu.py
git commit -m "feat(dashboard): integrate macro alert tab into main application"
```