# Chronos-Bolt & Nixtla StatsForecast Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement Amazon Chronos-Bolt and Nixtla StatsForecast engines in Pikachu, update the `/kronos` UI with multi-engine selection, and add OpenBB/AkShare fallback to `TODO.md`.

**Architecture:** Create `ChronosBoltEngine` in `src/dashboard/engines/` and `StatsForecastEngine` in `src/pricing/`, connect both to `/kronos` UI with quantile fan charts, update `TODO.md`, and verify with pytest.

**Tech Stack:** Python 3.12, `chronos`, `statsforecast`, PyTorch, NumPy, Pandas, Plotly, Dash, Pytest.

## Global Constraints
- Target files: `TODO.md`, `src/dashboard/engines/chronos_bolt_engine.py`, `src/pricing/stats_forecast_engine.py`, `src/dash_app/tabs/kronos_tab.py`, `src/dashboard/kronos_tab.py`.
- Both engines must provide graceful offline/lightweight fallbacks so unit tests and UI never crash.
- Unit tests must be placed in `tests/dashboard/test_chronos_bolt_engine.py` and `tests/pricing/test_stats_forecast_engine.py`.

---

### Task 1: Update `TODO.md` with OpenBB & AkShare Governed Public Data Fallback

**Files:**
- Modify: `u:\PythonN\TODO.md`

- [ ] **Step 1: Add OpenBB & AkShare Fallback item to `TODO.md`**
Add item under Data Infrastructure / Core Architecture.

---

### Task 2: Implement Nixtla StatsForecast Engine

**Files:**
- Create: `u:\PythonN\src\pricing\stats_forecast_engine.py`
- Modify: `u:\PythonN\requirements\ai_agentic.txt`

- [ ] **Step 1: Update requirements**
Add `statsforecast` to `requirements/ai_agentic.txt`.

- [ ] **Step 2: Create `StatsForecastEngine` in `src/pricing/stats_forecast_engine.py`**
Implement AutoARIMA, AutoETS, AutoTheta, and SeasonalNaive with prediction interval calculations and graceful numpy fallback.

---

### Task 3: Implement Amazon Chronos-Bolt Engine

**Files:**
- Create: `u:\PythonN\src\dashboard\engines\chronos_bolt_engine.py`

- [ ] **Step 1: Create `ChronosBoltEngine` in `src/dashboard/engines/chronos_bolt_engine.py`**
Implement Chronos-Bolt model loader (`amazon/chronos-bolt-tiny`, `mini`, `small`, `base`) and quantile forecast generator ($10\%, 25\%, 50\%, 75\%, 90\%$) with fallback.

---

### Task 4: Integrate Engines into `/kronos` UI

**Files:**
- Modify: `u:\PythonN\src\dash_app\tabs\kronos_tab.py`
- Modify: `u:\PythonN\src\dashboard\kronos_tab.py`

- [ ] **Step 1: Update Dash `kronos_tab.py`**
Add engine dropdown (Chronos-Bolt Tiny/Small/Base, Nixtla AutoARIMA/AutoETS, Kronos K-Lines) and render multi-quantile shaded fan charts.

- [ ] **Step 2: Update Streamlit `kronos_tab.py`**
Add model selection for Streamlit interface.

---

### Task 5: Unit Testing & Verification

**Files:**
- Create: `u:\PythonN\tests\dashboard\test_chronos_bolt_engine.py`
- Create: `u:\PythonN\tests\pricing\test_stats_forecast_engine.py`

- [ ] **Step 1: Write unit tests for `ChronosBoltEngine`**
- [ ] **Step 2: Write unit tests for `StatsForecastEngine`**
- [ ] **Step 3: Run pytest to verify all tests pass**
Run: `.\.venv312\Scripts\python.exe -m pytest tests/dashboard/test_chronos_bolt_engine.py tests/pricing/test_stats_forecast_engine.py -v`
