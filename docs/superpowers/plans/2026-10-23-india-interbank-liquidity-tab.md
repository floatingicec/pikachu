# India Interbank Market Liquidity & Policy Rates Tab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an institutional-grade India Interbank Market Liquidity & Policy Rates tab under Rates (both as a sub-tab in `/rates` `Rates Analytics` and a dedicated route `/india-rates` under the `RATES` sidebar group) with strict Zero-Mock DAO governance.

**Architecture:**
1. Extend `TickerRegistry` (`src/core/dao/registry.py`) with canonical RBI policy corridor, overnight money market (WACR, TREPS, FBIL MIBOR), LAF net liquidity, and INR OIS / G-Sec benchmark symbols.
2. Refactor `INRLiquidityEngine` (`src/pricing/rates/inr_liquidity_engine.py`) and `InterbankLiquidityEngine.get_india_liquidity_summary` (`src/pricing/rates/interbank_liquidity_engine.py`) to eliminate synthetic trigonometric/hardcoded fallbacks (`np.sin`/`np.cos`), query governed DAO time-series & `curve_objects` (`INR-OFFSHORE`, `INR-OIS`, `INR-GOVT`), compute corridor positioning metrics, LAF liquidity regime z-scores, and return explicit `DataStatus.UNAVAILABLE` alerts when DAO series are unpopulated.
3. Build `src/dash_app/tabs/india_rates_tab.py` and wire it into both `/rates` (`src/dash_app/tabs/rates_tab.py` as `tab-inr-liquidity`) and the `RATES` navigation group (`src/dash_app/layout.py` & `src/dash_app/router.py` at `/india-rates`).

**Tech Stack:** Python 3.11+, Plotly Dash (`dash`, `dash_bootstrap_components`, `dash_table`), `pandas`, `numpy`, SQLAlchemy / UnifiedDAO (`src.data.dao`), `pytest`.

**Spec:** Inline architectural specification in this document.

## Global Constraints

- **Strict Zero-Mock / Synthetic Data Policy**: Never generate `np.sin`, `np.cos`, `np.random.normal`, or static time-series arrays when DAO data is missing. Missing series must return `DataStatus.UNAVAILABLE` (`status="unavailable"`) and render a `dbc.Alert(..., color="warning")` in the UI.
- **DAO-First & Dialect Neutrality**: All market series and curve fetches must go through `src.data.dao` / `UnifiedDAO` and `TickerRegistry` (`src/core/dao/registry.py`). Any SQL queries on `curve_objects` must remain dialect-neutral across MariaDB and SQLite.
- **Defensive Numerics**: Guard against zero corridor width (`msf_ceiling - sdf_floor <= 0`), empty DataFrames, NaN fixings, and missing curve tenors.
- **Max Function Length**: Keep helper functions modular and $\le 50$ lines where practical; use `import logging; logger = logging.getLogger(__name__)`.
- **Router Performance**: Do not add unconditional module reloads in `src/dash_app/router.py`; preserve `if os.environ.get("DASH_HOT_RELOAD") == "1":` guard.

## Review Focus

1. **Unpopulated DAO Series (Zero-Mock Compliance)**: When RBI Repo/SDF/MSF, WACR, TREPS, MIBOR, or LAF liquidity series are absent from the database, `get_india_liquidity_summary()` must return `data_status = DataStatus.UNAVAILABLE` (with empty history and `None` metrics) rather than synthesizing sine/cosine waves or static 6.50%/6.55% history.
2. **Degenerate Corridor Width (`msf_ceiling == sdf_floor`)**: Computing the normalized corridor position $\frac{\text{WACR} - \text{SDF}}{\text{MSF} - \text{SDF}}$ must guard against zero or negative denominator and return `None` or `0.5` without `ZeroDivisionError`.
3. **Partial Curve Tenors in `INR-OFFSHORE` / `INR-OIS`**: When `curve_objects` has `1Y` and `5Y` but lacks `2Y` or `1M`, curve slope (`2Y - 1M`, `1s2s`, `2s5s`) and `INRLiquidityEngine.compute_fixing_model()` must gracefully degrade without raising `KeyError` or computing bogus spreads from hardcoded defaults.
4. **Date Filtering & Lookback Horizon**: Passing `as_of_date` (as `datetime.date` or ISO `str`) and `lookback_days` (`30`, `90`, `180`, `365`) must bound DAO queries cleanly without `ArrowNotImplementedError` or timezone comparison crashes.
5. **Callback Idempotency & Shared Component Rendering**: Rendering the India Liquidity & Policy view inside `/rates` (`tab-inr-liquidity` in `rates_tab.py`) and standalone at `/india-rates` (`india_rates_tab.py`) must not register duplicate Dash callback outputs.

---

### Task 1: Canonical India Policy, Money Market & Liquidity Ticker Registry

**Files:**
- Modify: `src/core/dao/registry.py`
- Test: `tests/unit/test_india_rates_liquidity.py`

**Interfaces:**
- Produces: `INDIA_RATES_TICKERS: Dict[str, str]` in `src/core/dao/registry.py` and mappings inside `TickerRegistry._mapping`:
  - `'RBI Repo Rate'`: `'INRREPO Index'`
  - `'RBI SDF Rate'`: `'INRSDF Index'`
  - `'RBI MSF Rate'`: `'INRMSF Index'`
  - `'RBI CRR'`: `'INRCASHR Index'`
  - `'India WACR'`: `'INWACR Index'`
  - `'India TREPS'`: `'INTREPS Index'`
  - `'FBIL MIBOR O/N'`: `'IN00O/N Index'`
  - `'FBIL MIBOR 1M'`: `'IN001M Index'`
  - `'FBIL MIBOR 3M'`: `'IN003M Index'`
  - `'RBI Net LAF Liquidity'`: `'INRLAFNT Index'`
  - `'INR OIS 1Y'`: `'IRSWNI1 Curncy'`
  - `'INR OIS 2Y'`: `'IRSWNI2 Curncy'`
  - `'INR OIS 5Y'`: `'IRSWNI5 Curncy'`
  - `'India G-Sec 10Y'`: `'GIND10YR Index'`

- [ ] **Step 1: Write the failing registry resolution test**

```python
# tests/unit/test_india_rates_liquidity.py
from src.core.dao.registry import TickerRegistry, INDIA_RATES_TICKERS

def test_india_rates_tickers_registered():
    reg = TickerRegistry()
    expected = {
        "RBI Repo Rate": "INRREPO Index",
        "RBI SDF Rate": "INRSDF Index",
        "RBI MSF Rate": "INRMSF Index",
        "RBI CRR": "INRCASHR Index",
        "India WACR": "INWACR Index",
        "India TREPS": "INTREPS Index",
        "FBIL MIBOR O/N": "IN00O/N Index",
        "RBI Net LAF Liquidity": "INRLAFNT Index",
        "INR OIS 1Y": "IRSWNI1 Curncy",
        "INR OIS 2Y": "IRSWNI2 Curncy",
        "INR OIS 5Y": "IRSWNI5 Curncy",
        "India G-Sec 10Y": "GIND10YR Index",
    }
    for alias, bbg_ticker in expected.items():
        assert alias in INDIA_RATES_TICKERS
        assert reg.resolve_ticker(alias) == bbg_ticker
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/unit/test_india_rates_liquidity.py::test_india_rates_tickers_registered -v`
Expected: FAIL with `ImportError: cannot import name 'INDIA_RATES_TICKERS'`

- [ ] **Step 3: Export `INDIA_RATES_TICKERS` and merge into `TickerRegistry._mapping` in `src/core/dao/registry.py`**

Define `INDIA_RATES_TICKERS: dict[str, str]` at module level in `src/core/dao/registry.py` and unpack `**INDIA_RATES_TICKERS` into `self._mapping`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/unit/test_india_rates_liquidity.py::test_india_rates_tickers_registered -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/core/dao/registry.py tests/unit/test_india_rates_liquidity.py
git commit -m "feat(dao): register canonical India RBI policy and interbank liquidity tickers"
```

---

### Task 2: Zero-Mock Remediation & Corridor Analytics in `INRLiquidityEngine` and `InterbankLiquidityEngine`

**Files:**
- Modify: `src/pricing/rates/inr_liquidity_engine.py`
- Modify: `src/pricing/rates/interbank_liquidity_engine.py`
- Test: `tests/unit/test_india_rates_liquidity.py`

**Interfaces:**
- Produces in `src/pricing/rates/inr_liquidity_engine.py`:
  - `CorridorMetrics` dataclass:
    - `repo_rate: Optional[float]`
    - `sdf_floor: Optional[float]`
    - `msf_ceiling: Optional[float]`
    - `crr_rate: Optional[float]`
    - `wacr_rate: Optional[float]`
    - `treps_rate: Optional[float]`
    - `mibor_rate: Optional[float]`
    - `wacr_to_repo_bps: Optional[float]`
    - `treps_to_wacr_bps: Optional[float]`
    - `mibor_to_wacr_bps: Optional[float]`
    - `corridor_position_pct: Optional[float]` (0% = at SDF floor, 50% = at Repo, 100% = at MSF ceiling; clamped or `>100%` if breaching MSF)
    - `corridor_regime: str` (`"UPPER_CORRIDOR_TIGHT"`, `"NEAR_REPO_NEUTRAL"`, `"LOWER_CORRIDOR_SURPLUS"`, `"BREACH_ABOVE_MSF"`, `"BREACH_BELOW_SDF"`, or `"UNAVAILABLE"`)
  - `INRLiquidityEngine.compute_corridor_metrics(repo_rate, sdf_floor, msf_ceiling, wacr_rate, treps_rate=None, mibor_rate=None, crr_rate=None) -> CorridorMetrics`
  - `INRLiquidityEngine.compute_fixing_model(inr_5y_yield: Optional[float], imm_spreads: Optional[Dict[str, float]] = None) -> List[INRFixingOpportunity]` (returns `[]` when `inr_5y_yield is None` or `imm_spreads` is empty/None instead of hardcoded `-30.9, -29.5, ...` mock spreads).
- Produces in `src/pricing/rates/interbank_liquidity_engine.py`:
  - `InterbankLiquidityEngine.get_india_liquidity_summary(cls, as_of_date: Optional[date] = None, lookback_days: int = 90) -> Dict[str, Any]`
  - Returns keys:
    - `"status"`: `DataStatus.OK.value` (`"ok"`) or `DataStatus.UNAVAILABLE.value` (`"unavailable"`)
    - `"status_message"`: actionable diagnostic string when unavailable or partial
    - `"country"`: `"India"`, `"currency"`: `"INR"`, `"as_of_date"`: `str`
    - `"repo_rate"`, `"sdf_floor"`, `"msf_ceiling"`, `"crr_rate"`: `Optional[float]`
    - `"wacr_current"`, `"treps_current"`, `"mibor_current"`, `"net_liquidity_lakh_cr"`: `Optional[float]`
    - `"wacr_spread_to_repo_bps"`, `"treps_wacr_spread_bps"`, `"mibor_wacr_spread_bps"`, `"corridor_position_pct"`: `Optional[float]`
    - `"corridor_regime"`, `"regime"`, `"regime_color"`: `str`
    - `"liquidity_z_score"`: `Optional[float]` (rolling z-score of `net_liquidity_lakh_cr` or `wacr_spread_to_repo_bps` when $\ge 5$ observations exist)
    - `"inr_history"`: `List[Dict[str, Any]]` (strictly DAO-backed historical rows; empty list `[]` if DAO has no observations — zero `np.sin`/`np.cos` synthesis)
    - `"curve_rows"`: `List[Dict[str, Any]]`, `"imm_opportunities"`: `List[Dict[str, Any]]`
    - `"inr_1y_yield"`, `"inr_2y_yield"`, `"inr_5y_yield"`, `"inr_10y_yield"`, `"inr_1s2s_bps"`, `"inr_2s5s_bps"`, `"model_1s2s_fair_value_bps"`: `Optional[float]`

- [ ] **Step 1: Write failing tests for corridor math, degenerate corridor guards, and Zero-Mock fallback**

```python
# Append to tests/unit/test_india_rates_liquidity.py
import pytest
from src.pricing.rates.inr_liquidity_engine import INRLiquidityEngine
from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine

def test_corridor_metrics_calculation_and_zero_width_guard():
    eng = INRLiquidityEngine()
    metrics = eng.compute_corridor_metrics(
        repo_rate=6.50,
        sdf_floor=6.25,
        msf_ceiling=6.75,
        wacr_rate=6.65,
        treps_rate=6.45,
        mibor_rate=6.70,
        crr_rate=4.50,
    )
    assert metrics.wacr_to_repo_bps == pytest.approx(15.0)
    assert metrics.treps_to_wacr_bps == pytest.approx(-20.0)
    assert metrics.mibor_to_wacr_bps == pytest.approx(5.0)
    assert metrics.corridor_position_pct == pytest.approx(80.0)
    assert metrics.corridor_regime == "UPPER_CORRIDOR_TIGHT"

    # Degenerate zero-width corridor guard
    deg = eng.compute_corridor_metrics(
        repo_rate=6.50, sdf_floor=6.50, msf_ceiling=6.50, wacr_rate=6.50
    )
    assert deg.corridor_position_pct is None
    assert deg.corridor_regime == "UNAVAILABLE"

def test_fixing_model_returns_empty_when_inputs_missing():
    eng = INRLiquidityEngine()
    assert eng.compute_fixing_model(inr_5y_yield=None, imm_spreads=None) == []
    assert eng.compute_fixing_model(inr_5y_yield=6.74, imm_spreads=None) == []

def test_india_liquidity_summary_zero_mock_when_dao_empty(monkeypatch):
    monkeypatch.setattr(
        InterbankLiquidityEngine,
        "_fetch_india_dao_data",
        classmethod(lambda cls, as_of_date=None, lookback_days=90: {"curve_tenors": {}, "history": []}),
    )
    summary = InterbankLiquidityEngine.get_india_liquidity_summary(lookback_days=30)
    assert summary["status"] == "unavailable"
    assert summary["inr_history"] == []
    assert summary["wacr_current"] is None
    assert summary["repo_rate"] is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/unit/test_india_rates_liquidity.py -v`
Expected: FAIL (`AttributeError: 'INRLiquidityEngine' object has no attribute 'compute_corridor_metrics'`)

- [ ] **Step 3: Implement `CorridorMetrics` and Zero-Mock `compute_fixing_model` in `src/pricing/rates/inr_liquidity_engine.py`, and refactor `get_india_liquidity_summary` in `src/pricing/rates/interbank_liquidity_engine.py`**

In `src/pricing/rates/inr_liquidity_engine.py`:
- Add `CorridorMetrics` dataclass and `compute_corridor_metrics`. Classify `corridor_regime` using `corridor_position_pct`: `> 100.0` → `"BREACH_ABOVE_MSF"`, `< 0.0` → `"BREACH_BELOW_SDF"`, `>= 65.0` → `"UPPER_CORRIDOR_TIGHT"`, `<= 35.0` → `"LOWER_CORRIDOR_SURPLUS"`, else `"NEAR_REPO_NEUTRAL"`.
- Remove the hardcoded default `imm_spreads` dictionary in `compute_fixing_model`; return `[]` if `inr_5y_yield is None` or `not imm_spreads`.

In `src/pricing/rates/interbank_liquidity_engine.py`:
- Extract `_fetch_india_dao_data(cls, as_of_date=None, lookback_days=90) -> Dict[str, Any]` which queries `dao` / `curve_objects` (`INR-OFFSHORE`, `INR-OIS`) and `dao.get_Clean_data` / `unified_dao` for canonical `INDIA_RATES_TICKERS`.
- Remove all `np.sin`, `np.cos`, and hardcoded fallback loops (`lines 229-265`).
- If neither curve tenors nor historical rate series exist in DAO, return `"status": "unavailable"` with `None` scalar fields and empty lists.
- Update `get_comparative_summary()` to format `None` India metrics safely as `"UNAVAILABLE"` instead of throwing `TypeError` on `None` formatting.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/unit/test_india_rates_liquidity.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pricing/rates/inr_liquidity_engine.py src/pricing/rates/interbank_liquidity_engine.py tests/unit/test_india_rates_liquidity.py
git commit -m "feat(rates): enforce zero-mock policy and add RBI corridor analytics in India liquidity engines"
```

---

### Task 3: Build Reusable India Interbank Liquidity & Policy Rates UI Module (`india_rates_tab.py`)

**Files:**
- Create: `src/dash_app/tabs/india_rates_tab.py`
- Modify: `src/dash_app/tabs/interbank_liquidity_tab.py`
- Test: `tests/unit/test_india_rates_liquidity.py`

**Interfaces:**
- Produces in `src/dash_app/tabs/india_rates_tab.py`:
  - `layout() -> html.Div`: Full standalone page layout with header banner (RBI CIMS / DBIE, FBIL, CCIL NDS-CALL / TREPS badges), lookback horizon selector (`india-rates-lookback`, values `30`, `90`, `180`, `365`, default `90`), refresh button (`india-rates-refresh-btn`), and content container (`india-rates-content-container`).
  - `render_india_liquidity_dashboard(lookback_days: int = 90) -> html.Div`: Pure, stateless component builder (callable directly from both `india_rates_tab.py` callback, `rates_tab.py` sub-tab `tab-inr-liquidity`, and `interbank_liquidity_tab.py` `_render_india_view`).
  - Visual sections inside `render_india_liquidity_dashboard`:
    1. **Zero-Mock Status Banner**: Renders `dbc.Alert` with `DataStatus.UNAVAILABLE` details when `summary["status"] == "unavailable"` or when partial series are missing.
    2. **6 KPI Cards Row**:
       - RBI Policy Repo Rate & Corridor (`SDF – Repo – MSF`, CRR)
       - WACR (Operating Target) & Spread to Repo (bps)
       - TREPS (Secured Tri-Party Repo) & Collateral Spread vs. WACR (bps)
       - Overnight FBIL MIBOR & Unsecured Spread vs. WACR (bps)
       - RBI Net System LAF Liquidity (`₹ Lakh Crore`, Surplus/Deficit badge & Z-Score)
       - Corridor Positioning Gauge (`0% SDF Floor` → `50% Repo` → `100% MSF Ceiling` progress bar + regime badge)
    3. **Chart Row 1**:
       - Left (md=7): *RBI Policy Rate Corridor (MSF, Repo, SDF) vs. Overnight Fixings (WACR, TREPS, MIBOR)* (`plotly_dark` / institutional styling)
       - Right (md=5): *RBI Net LAF Liquidity Injection / Absorption (`₹ Lakh Crore`) & WACR-Repo Transmission Spread*
    4. **Chart Row 2**:
       - Left (md=6): *INR NDOIS / MIBOR OIS Term Structure (`1M`–`10Y`) & Key Curve Slopes (`1s2s`, `2s5s`)*
       - Right (md=6): *NDOIS 1s2s IMM Forward Fixing Mispricing Table (`INRLiquidityEngine` vs. 5Y Yield Fair Value)*

- [ ] **Step 1: Write failing UI rendering tests (both populated and `DataStatus.UNAVAILABLE` states)**

```python
# Append to tests/unit/test_india_rates_liquidity.py
from src.dash_app.tabs.india_rates_tab import layout, render_india_liquidity_dashboard
from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine

def test_india_rates_tab_renders_unavailable_alert(monkeypatch):
    monkeypatch.setattr(
        InterbankLiquidityEngine,
        "_fetch_india_dao_data",
        classmethod(lambda cls, as_of_date=None, lookback_days=90: {"curve_tenors": {}, "history": []}),
    )
    view = render_india_liquidity_dashboard(lookback_days=90)
    rendered_str = str(view)
    assert "DataStatus.UNAVAILABLE" in rendered_str

def test_india_rates_tab_renders_populated_data(monkeypatch):
    sample_dao = {
        "as_of_date": "2026-10-23",
        "curve_tenors": {"1M": 6.45, "3M": 6.50, "6M": 6.52, "1Y": 6.48, "2Y": 6.32, "5Y": 6.40, "10Y": 6.65},
        "imm_spreads": {"Spot (1s2s)": -16.0, "IMM1": -14.5, "IMM2": -11.0},
        "history": [
            {
                "date": "2026-10-22",
                "repo_rate": 6.50,
                "sdf_floor": 6.25,
                "msf_ceiling": 6.75,
                "crr_rate": 4.50,
                "wacr": 6.58,
                "treps": 6.41,
                "mibor": 6.63,
                "net_liquidity_lakh_cr": -0.65,
            },
            {
                "date": "2026-10-23",
                "repo_rate": 6.50,
                "sdf_floor": 6.25,
                "msf_ceiling": 6.75,
                "crr_rate": 4.50,
                "wacr": 6.62,
                "treps": 6.44,
                "mibor": 6.66,
                "net_liquidity_lakh_cr": -0.82,
            },
        ],
    }
    monkeypatch.setattr(
        InterbankLiquidityEngine,
        "_fetch_india_dao_data",
        classmethod(lambda cls, as_of_date=None, lookback_days=90: sample_dao),
    )
    root = layout()
    assert root is not None
    view = render_india_liquidity_dashboard(lookback_days=90)
    rendered_str = str(view)
    assert "6.620%" in rendered_str or "6.62%" in rendered_str
    assert "UPPER_CORRIDOR_TIGHT" in rendered_str or "DEFICIT" in rendered_str
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/unit/test_india_rates_liquidity.py::test_india_rates_tab_renders_unavailable_alert -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.dash_app.tabs.india_rates_tab'`

- [ ] **Step 3: Create `src/dash_app/tabs/india_rates_tab.py` and delegate `_render_india_view` in `src/dash_app/tabs/interbank_liquidity_tab.py`**

Implement `layout()`, `render_india_liquidity_dashboard(lookback_days: int = 90)`, and the callback updating `india-rates-content-container` in `src/dash_app/tabs/india_rates_tab.py`. Update `_render_india_view(lookback_days)` in `src/dash_app/tabs/interbank_liquidity_tab.py` to delegate to `render_india_liquidity_dashboard(lookback_days)` so both views stay DRY and Zero-Mock compliant.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/unit/test_india_rates_liquidity.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/tabs/india_rates_tab.py src/dash_app/tabs/interbank_liquidity_tab.py tests/unit/test_india_rates_liquidity.py
git commit -m "feat(ui): create India Interbank Liquidity & Policy Rates dashboard tab"
```

---

### Task 4: Wire Sub-Tab Under `/rates` (`rates_tab.py`) and Route Under `RATES` Sidebar (`layout.py`, `router.py`)

**Files:**
- Modify: `src/dash_app/tabs/rates_tab.py:73-90,600-603`
- Modify: `src/dash_app/layout.py:35-42`
- Modify: `src/dash_app/router.py:70-80`
- Test: `tests/unit/test_india_rates_liquidity.py`

**Interfaces:**
- Consumes: `render_india_liquidity_dashboard(lookback_days: int = 90)` from `src/dash_app/tabs/india_rates_tab.py`
- Produces:
  - In `src/dash_app/tabs/rates_tab.py`:
    - New `dbc.Tab(label="🇮🇳 India Liquidity & Policy", tab_id="tab-inr-liquidity")` inside `id="rates-tabs"`.
    - Branch `elif active_tab in ["tab-inr-liquidity", "tab-10", 10]: return render_india_liquidity_dashboard(lookback_days=90)` inside `render_rates_content(active_tab)`.
  - In `src/dash_app/router.py`:
    - Route mapping `"/india-rates": "india_rates_tab"` and `"/india-liquidity": "india_rates_tab"` in `TAB_MAP`.
  - In `src/dash_app/layout.py`:
    - Entry `("🇮🇳 India Rates & Liquidity", "/india-rates", "akar-icons:bank")` inside `SIDEBAR_GROUPS` under `"value": "rates"`.

- [ ] **Step 1: Write failing integration tests for `/rates` sub-tab and `/india-rates` router/sidebar registration**

```python
# Append to tests/unit/test_india_rates_liquidity.py
from src.dash_app.router import TAB_MAP
from src.dash_app.layout import SIDEBAR_GROUPS
from src.dash_app.tabs import rates_tab

def test_india_rates_routing_and_rates_subtab():
    assert TAB_MAP.get("/india-rates") == "india_rates_tab"
    assert TAB_MAP.get("/india-liquidity") == "india_rates_tab"

    rates_group = next(g for g in SIDEBAR_GROUPS if g["value"] == "rates")
    routes_in_rates = [link[1] for link in rates_group["links"]]
    assert "/india-rates" in routes_in_rates

    rates_layout_str = str(rates_tab.layout())
    assert "tab-inr-liquidity" in rates_layout_str

    subtab_content = rates_tab.render_rates_content("tab-inr-liquidity")
    assert subtab_content is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/unit/test_india_rates_liquidity.py::test_india_rates_routing_and_rates_subtab -v`
Expected: FAIL (`AssertionError: assert None == 'india_rates_tab'`)

- [ ] **Step 3: Wire `tab-inr-liquidity` in `src/dash_app/tabs/rates_tab.py`, `/india-rates` in `src/dash_app/router.py`, and `SIDEBAR_GROUPS` in `src/dash_app/layout.py`**

Add the tab and branch in `src/dash_app/tabs/rates_tab.py`, the route keys in `src/dash_app/router.py`, and the sidebar link under `RATES` in `src/dash_app/layout.py`.

- [ ] **Step 4: Run full unit test suite for India rates & router**

Run: `pytest tests/unit/test_india_rates_liquidity.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/tabs/rates_tab.py src/dash_app/router.py src/dash_app/layout.py tests/unit/test_india_rates_liquidity.py
git commit -m "feat(rates): wire India Liquidity & Policy sub-tab in /rates and /india-rates sidebar route"
```
