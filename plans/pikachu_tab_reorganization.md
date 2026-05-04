# Pikachu Tab Reorganization Plan

## Current State (13+ tabs, flat structure)

From [`pikachu.py`](u:/PythonN/pikachu.py) analysis, current tabs are:

1. 🗄️ Database Viewer
2. 📋 Worksheets
3. 🔧 Variable Workshop
4. 📊 Data Analysis
5. 📐 QuantLib Pricer
6. 🔮 Scenario Planner
7. 🤖 LLM Assistant
8. 🇨🇳 CFETS Model
9. 📅 Bond Issuance Monitor
10. 🎯 Signal Radar
11. 🎲 Monte Carlo (4 sub-tabs)
12. 📊 Vol Monitor (4 sub-tabs)
13. 🔬 RiskV Pre-Trade (5 sub-tabs)

**Plus planned additions:**
- Tab 11: 📸 Vision Quant (from Fincept)
- Tab 12: 🌐 Data Explorer (yfinance + akshare market data)
- Tab 13: 🌍 Economics Dashboard (FRED/WB/IMF/OECD/ECB/China)

**Problem:** 16 tabs = cognitive overload, hard to navigate

---

## Proposed Reorganization: 6 Top-Level Groups

### Group 1: 📊 **Data & Markets**
*Data sourcing, exploration, and market monitoring*

| Tab | Current | Rationale |
|-----|---------|-----------|
| **Database Viewer** | Tab 1 | Core data infrastructure |
| **Worksheets** | Tab 2 | Bloomberg + DB dual source |
| **Data Explorer** | NEW (Tab 12) | YFinance + AKShare market data browser |
| **Economics Dashboard** | NEW (Tab 13) | FRED/WB/IMF/OECD/ECB/China macro |
| **Bond Issuance Monitor** | Tab 9 | Specialized bond data |

**Navigation:** `st.sidebar.radio("Data & Markets", [...])`

---

### Group 2: 🔬 **Analytics & Research**
*Quantitative analysis, variable engineering, and pattern recognition*

| Tab | Current | Rationale |
|-----|---------|-----------|
| **Variable Workshop** | Tab 3 | Universe manager + transforms |
| **Data Analysis** | Tab 4 | VAR, bubble detection, momentum |
| **Vision Quant** | NEW (Tab 11) | Chart pattern scorer (V+F+Q) |
| **Vol Monitor** | Tab 12 | Volatility analysis (4 sub-tabs) |

**Navigation:** `st.sidebar.radio("Analytics & Research", [...])`

---

### Group 3: 💰 **Pricing & Risk**
*Derivatives pricing, risk metrics, and pre-trade analytics*

| Tab | Current | Rationale |
|-----|---------|-----------|
| **QuantLib Pricer** | Tab 5 | IR curves, FX forwards, options |
| **Monte Carlo** | Tab 11 | Price paths, portfolio risk, options MC, FX forward MC |
| **RiskV Pre-Trade** | Tab 13 | VaR/CVaR, carry monitor, bucket risk (5 sub-tabs) |

**Navigation:** `st.sidebar.radio("Pricing & Risk", [...])`

---

### Group 4: 🎯 **Trading & Signals**
*Signal generation, scenario planning, and trade optimization*

| Tab | Current | Rationale |
|-----|---------|-----------|
| **Signal Radar** | Tab 10 | 7 quant strategies + ML models (future) |
| **Scenario Planner** | Tab 6 | Scenario builder + trade ideas + results + IR curves |
| **CFETS Model** | Tab 8 | China fixing model (specialized trading tool) |

**Navigation:** `st.sidebar.radio("Trading & Signals", [...])`

---

### Group 5: 🤖 **AI & Automation**
*LLM assistants, AI agents, and automated workflows*

| Tab | Current | Rationale |
|-----|---------|-----------|
| **LLM Assistant** | Tab 7 | Chat + tool execution + Obsidian News Vault |
| **AI Personas** | NEW (Phase 3) | Buffett/Soros/etc + Alpha Arena |
| **AI Quant Lab** | NEW (Phase 2) | ML models (qlib) — sub-tab in Signal Radar |

**Navigation:** `st.sidebar.radio("AI & Automation", [...])`

---

### Group 6: ⚙️ **Settings & Admin**
*Configuration, diagnostics, and system management*

| Tab | Current | Rationale |
|-----|---------|-----------|
| **API Keys** | NEW | FRED, Bloomberg, LLM providers |
| **Diagnostics** | NEW | DB connectivity, data quality checks |
| **Export/Import** | NEW | Workspace save/load, CSV exports |

**Navigation:** `st.sidebar.radio("Settings & Admin", [...])`

---

## Implementation: Two-Level Navigation

### Option A: Sidebar Radio + Main Tabs (Recommended)

```python
# Sidebar: Group selector
group = st.sidebar.radio(
    "Navigation",
    ["📊 Data & Markets", "🔬 Analytics", "💰 Pricing & Risk", 
     "🎯 Trading", "🤖 AI", "⚙️ Settings"],
    key="nav_group"
)

# Main area: Tabs within group
if group == "📊 Data & Markets":
    tab = st.tabs(["Database", "Worksheets", "Data Explorer", "Economics", "Bond Issuance"])
    with tab[0]:
        render_database_tab()
    with tab[1]:
        render_worksheet_tab()
    # ... etc

elif group == "🔬 Analytics":
    tab = st.tabs(["Variable Workshop", "Data Analysis", "Vision Quant", "Vol Monitor"])
    # ... etc
```

**Pros:**
- Clean 6-item sidebar (vs 16 tabs)
- Logical grouping by workflow
- Easy to add new tabs within groups

**Cons:**
- Two clicks to reach any tab (group → tab)

---

### Option B: Sidebar Expander + Direct Links

```python
with st.sidebar:
    with st.expander("📊 Data & Markets", expanded=True):
        if st.button("Database Viewer"):
            st.session_state.active_tab = "database"
        if st.button("Worksheets"):
            st.session_state.active_tab = "worksheets"
        # ... etc
    
    with st.expander("🔬 Analytics"):
        if st.button("Variable Workshop"):
            st.session_state.active_tab = "variable_workshop"
        # ... etc

# Main area: Single render based on active_tab
if st.session_state.active_tab == "database":
    render_database_tab()
elif st.session_state.active_tab == "worksheets":
    render_worksheet_tab()
# ... etc
```

**Pros:**
- One click to any tab
- Collapsible groups save space

**Cons:**
- More complex state management
- No visual indication of current tab in main area

---

### Option C: Hybrid (Best of Both)

```python
# Sidebar: Group selector with quick links
group = st.sidebar.radio("Navigation", [...], key="nav_group")

with st.sidebar.expander("Quick Jump"):
    st.caption("Recently used:")
    for tab in st.session_state.get("recent_tabs", [])[:5]:
        if st.button(tab, key=f"quick_{tab}"):
            st.session_state.nav_group = get_group_for_tab(tab)
            st.session_state.active_tab = tab

# Main area: Tabs within group (Option A)
```

**Pros:**
- Combines logical grouping with quick access
- Learns user workflow patterns

---

## Recommended: Option A (Sidebar Radio + Main Tabs)

**Rationale:**
- Simplest to implement (minimal refactoring)
- Clear mental model (group → tab)
- Streamlit-native UI patterns
- Easy to extend

**Migration path:**
1. Wrap existing `render_*_tab()` functions (no changes needed)
2. Add group selector to sidebar
3. Add tab navigation within each group
4. Update session state keys to include group prefix

---

## Visual Mockup

```
┌─────────────────────────────────────────────────────────────┐
│ Pikachu Dashboard                                    ⚡      │
├──────────────┬──────────────────────────────────────────────┤
│              │                                              │
│ Navigation   │  📊 Data & Markets                          │
│              │  ┌─────────────────────────────────────────┐│
│ ○ 📊 Data    │  │ Database │ Worksheets │ Data Explorer ││
│ ○ 🔬 Analytics│  └─────────────────────────────────────────┘│
│ ○ 💰 Pricing │                                              │
│ ○ 🎯 Trading │  [Database Viewer content here]             │
│ ○ 🤖 AI      │                                              │
│ ○ ⚙️ Settings│                                              │
│              │                                              │
│ Quick Jump   │                                              │
│ • Signal Radar│                                             │
│ • CFETS Model│                                              │
│ • LLM Chat   │                                              │
│              │                                              │
└──────────────┴──────────────────────────────────────────────┘
```

---

## Implementation Checklist

- [ ] Add `nav_group` to session state initialization
- [ ] Create `get_group_for_tab()` helper function
- [ ] Wrap main area in `if group == "..."` blocks
- [ ] Update all `render_*_tab()` calls to be within group blocks
- [ ] Add "Quick Jump" recent tabs tracker
- [ ] Update [`pikachu_dashboard_plan.md`](u:/PythonN/plans/pikachu_dashboard_plan.md) with new structure
- [ ] Test navigation flow with all 16 tabs

---

## Benefits

1. **Reduced Cognitive Load:** 6 groups vs 16 tabs
2. **Logical Workflow:** Grouped by PM tasks (data → analysis → pricing → trading → AI)
3. **Scalability:** Easy to add new tabs within groups (e.g., Phase 2-5 additions)
4. **Discoverability:** New users understand structure immediately
5. **Power User Friendly:** Quick Jump for frequent tabs

---

## Alternative: Keep Flat Structure with Search

If you prefer flat navigation, add a **search/filter bar**:

```python
search = st.sidebar.text_input("🔍 Search tabs", key="tab_search")
all_tabs = ["Database Viewer", "Worksheets", "Variable Workshop", ...]
filtered = [t for t in all_tabs if search.lower() in t.lower()]
selected = st.sidebar.radio("Tabs", filtered if search else all_tabs)
```

**Pros:** No grouping needed  
**Cons:** Still 16+ items in list (even with search)
