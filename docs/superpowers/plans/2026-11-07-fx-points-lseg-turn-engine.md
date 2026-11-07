# LSEG-Aligned FX Forward Points, Market-Specific Turn Calendar, Historical Turn Predictor & Override Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the FX forward and points engine so day-by-day forward points, broken dates, and OIS front-end curves incorporate market-specific joint holiday calendars, LSEG `FWDS` / Adfin `FxDatesAndRates` conventions, historical similar-turn TN/ON predictions, and persistent/per-call manual overrides with a Dash Turn Analyzer in `/quantlib`.

**Architecture:**
1. `src/strategies/turn_detector.py` provides joint currency holiday calendars (combining `QuantLib`, `holidays`, and cleaned regional tables), LSEG `FxDatesAndRates` spot/pillar date rolling, and market-specific turn window geometry (`turn_start`, `turn_end`, `accrual_days`, `turn_days`, `signature`).
2. `src/pricing/turn_predictor.py` + `config/turn_overrides.json` measure past turns from historical TN/ON swap point series, compute recency-weighted similar-turn predictions with `[min_bps, max_bps]` bands, and resolve manual overrides (`call_override > config_date > config_signature > historical_similar > model_default`).
3. `src/pricing/fx_forward_pricer.py`, `src/analytics/engines/fx_points_engine.py`, `src/analytics/engines/quantlib_dash_engine.py`, and `src/dash_app/tabs/quantlib_tab.py` unify turn-jump pricing across pillar and OIS modes and expose an interactive LSEG `FWDS` Turn & Broken-Date Analyzer in `/quantlib`.

**Tech Stack:** Python 3.11+, `QuantLib`, `holidays`, `pandas`, `numpy`, `plotly`, `dash`, `dash-bootstrap-components`, `pytest`.

## Global Constraints

- Preserve backward compatibility with all existing tests in `tests/strategies/test_turn_detector.py` and `tests/pricing/test_fx_forward_pricer.py`.
- Single source of truth for day-count basis (`FXForwardPricer.basis_divisor(pair)`) and pip scaling (`FXForwardPricer.pip_scale(pair)`).
- Never double-count Central Bank meetings as both OIS slope steps and discrete turn jumps when `types=None`.
- All new UI callbacks in `/quantlib` must guard against invalid/missing inputs and avoid slow blocking network calls on initial render (`prevent_initial_call=True`).

---

### Task 1: Upgrade `src/strategies/turn_detector.py` with Joint Currency Calendars, LSEG Value-Date Rolling, and Market-Specific Turn Windows

**Files:**
- Modify: `src/strategies/turn_detector.py`
- Test: `tests/strategies/test_turn_detector.py`

**Interfaces:**
- Produces:
  - `is_joint_business_day(d: dt.date, pair: str | None = None) -> bool`
  - `add_joint_business_days(d: dt.date, n: int, pair: str | None = None) -> dt.date`
  - `last_joint_business_day_of_month(year: int, month: int, pair: str | None = None) -> dt.date`
  - `get_spot_lag(pair: str) -> int`
  - `get_spot_date(trade_date: dt.date, pair: str) -> dt.date`
  - `get_standard_pillar_dates(trade_date: dt.date, pair: str, tenors: list[str] | None = None) -> dict[str, dt.date]`
  - `get_turns_in_interval(start_date: dt.date | str, end_date: dt.date | str, pair: str | None = None, types: list[str] | None = None) -> list[dict[str, Any]]` (enriched with `turn_start`, `turn_end`, `boundary_date`, `accrual_days`, `turn_days`, `signature`, `turn_type`, `description`)
  - `compute_turn_jump_premium(...)` aligned with `FXForwardPricer.basis_divisor(pair)` and `FXForwardPricer.pip_scale(pair)`

- [ ] **Step 1: Add unit tests for holiday data sanity, joint currency calendars, market-specific turn windows, and basis alignment in `tests/strategies/test_turn_detector.py`**
- [ ] **Step 2: Run pytest on `tests/strategies/test_turn_detector.py` to confirm new tests fail**
- [ ] **Step 3: Implement cleaned 2030 SG/HK holidays, JP Dec 31 / Jan 2–3 bank holidays, QuantLib + `holidays` currency calendar expansion (`KRW`, `TWD`, `INR`, `IDR`, `AUD`, `NZD`, `CAD`, `CHF`, `MXN`, `BRL`, `ZAR`, `TRY`), joint business day helpers, LSEG spot/pillar date rolling, market-specific turn signatures (`JP-Fiscal-Year-End`, `JP-Fiscal-Half-Year`, `CN-Golden-Week`, `Lunar-New-Year`, `KR-Chuseok`), and basis alignment in `src/strategies/turn_detector.py`**
- [ ] **Step 4: Run pytest on `tests/strategies/test_turn_detector.py` and verify all tests pass**

---

### Task 2: Create `src/pricing/turn_predictor.py` and `config/turn_overrides.json` for Historical Similar-Turn Prediction & Manual Overrides

**Files:**
- Create: `config/turn_overrides.json`
- Create: `src/pricing/turn_predictor.py`
- Create: `tests/pricing/test_turn_predictor.py`

**Interfaces:**
- Consumes: `get_turns_in_interval`, `add_joint_business_days`, `is_joint_business_day` from `src/strategies/turn_detector.py`; `FXForwardPricer.turn_jump_to_points`, `FXForwardPricer.points_to_turn_jump` from `src/pricing/fx_forward_pricer.py`.
- Produces:
  - `TurnPredictor` class and module-level helpers:
    - `measure_historical_turns(pair: str, hist_tn: pd.Series | None = None, hist_spot: pd.Series | None = None, lookback_years: int = 5, ref_date: dt.date | None = None) -> list[dict[str, Any]]`
    - `predict_turn(pair: str, turn: dict[str, Any], spot: float, historical_turns: list[dict[str, Any]] | None = None, ref_date: dt.date | None = None, half_life_years: float = 2.0, use_default_priors: bool = True) -> dict[str, Any]`
    - `load_overrides(path: str | Path | None = None) -> dict[str, Any]`
    - `set_override(pair: str, key: str, jump_rate_bps: float | None = None, jump_points: float | None = None, mode: str = "date", note: str = "", path: str | Path | None = None) -> dict[str, Any]`
    - `remove_override(pair: str, key: str, mode: str = "date", path: str | Path | None = None) -> dict[str, Any]`
    - `resolve_turns(pair: str, start_date: dt.date | str, end_date: dt.date | str, spot: float, types: list[str] | None = None, turn_overrides: dict | list | None = None, hist_tn: pd.Series | None = None, hist_spot: pd.Series | None = None, overrides_path: str | Path | None = None, use_default_priors: bool = True, day_count_basis: float | None = None) -> list[dict[str, Any]]`

- [ ] **Step 1: Write unit tests in `tests/pricing/test_turn_predictor.py` covering historical TN turn extraction, recency-weighted median & `[min_bps, max_bps]` band, override CRUD in a temporary JSON file, and full precedence hierarchy (`call_override > config_date > config_signature > historical_similar > model_default`)**
- [ ] **Step 2: Run pytest on `tests/pricing/test_turn_predictor.py` to confirm failure**
- [ ] **Step 3: Create `config/turn_overrides.json` and implement `src/pricing/turn_predictor.py`**
- [ ] **Step 4: Run pytest on `tests/pricing/test_turn_predictor.py` and verify all tests pass**

---

### Task 3: Unify Day-by-Day Turn Pricing & LSEG `FWDS` Mechanics in `src/pricing/fx_forward_pricer.py`

**Files:**
- Modify: `src/pricing/fx_forward_pricer.py`
- Modify: `tests/pricing/test_fx_forward_pricer.py`

**Interfaces:**
- Consumes: `TurnPredictor.resolve_turns` from `src/pricing/turn_predictor.py`; `is_joint_business_day`, `add_joint_business_days`, `get_standard_pillar_dates` from `src/strategies/turn_detector.py`.
- Produces:
  - `FXForwardPricer._normalize_turn_entry(turn, spot, pair, day_count_basis=None)`
  - `FXForwardPricer._turn_accrual_fraction(d, turn_norm)`
  - Updated `interpolate_broken_date_points(...)` (supports `turn_overrides`, fractional turn window accrual $\alpha_k(t)$ so pre-turn value date $t = t_{\text{start}}$ has 0 jump and first post-turn value date $t = t_{\text{end}}$ has 100% jump, auto-resolves predicted/overridden turns when `turns=None`)
  - Updated `interpolate_broken_date_with_meeting_steps(...)` (supports both `jump_points` and `jump_rate_bps`, `turn_overrides`, and auto-resolved turns when `turns=None`)
  - Updated `front_end_ois_forward_curve(...)` (incorporates `turns` and `turn_overrides` into `daily_slope`, `forward_points`, `fwd_1w_points`, `smooth_daily_slope`, `turn_daily_points`)
  - Updated `build_daily_points_ladder(...)` (supports `turn_overrides` and `schedule_mode: Literal["calendar", "value_dates"] = "calendar"`, outputting `value_date`, `period_days`, `period_points`, `pts_per_day`, `smooth_pts_per_day`, `turn_pts_per_day`, `naive_points`, `turn_adjustment`, `turn_signature`, `turn_source`)

- [ ] **Step 1: Add regression tests in `tests/pricing/test_fx_forward_pricer.py` for: (a) auto-detected turns producing non-zero turn adjustments, (b) `jump_rate_bps` working in `interpolate_broken_date_with_meeting_steps` and ladder, (c) OIS curve incorporating turns, (d) pre-turn value date having 0 jump and post-turn value date having 100% jump with daily accrual in between, (e) `schedule_mode="value_dates"` LSEG `FWDS` ladder**
- [ ] **Step 2: Run pytest on `tests/pricing/test_fx_forward_pricer.py` to confirm new tests fail**
- [ ] **Step 3: Implement the unified turn normalization, fractional window accrual, OIS turn integration, and LSEG `FWDS` ladder fields in `src/pricing/fx_forward_pricer.py`**
- [ ] **Step 4: Run pytest on `tests/pricing/test_fx_forward_pricer.py` and verify all existing + new tests pass**

---

### Task 4: Wire `FXPointsEngine`, `quantlib_dash_engine`, and `/quantlib` LSEG `FWDS` Turn & Broken-Date Analyzer UI

**Files:**
- Modify: `src/analytics/engines/fx_points_engine.py`
- Modify: `src/analytics/engines/quantlib_dash_engine.py`
- Modify: `src/dash_app/tabs/quantlib_tab.py`
- Test: `tests/pricing/test_fx_forward_pricer.py`

**Interfaces:**
- Consumes: `TurnPredictor` and `FXForwardPricer`.
- Produces:
  - `FXPointsEngine.get_turn_analysis(pair, spot=None, days_lookahead=180, val_date=None, broken_date=None, schedule_mode="calendar", turn_overrides=None)`
  - Updated `FXPointsEngine.get_daily_points_ladder(...)` and `FXPointsEngine.price_broken_date(...)` accepting `turn_overrides` and `schedule_mode`
  - `quantlib_dash_engine.run_turn_analyzer_backend(...)`, `save_turn_override_backend(...)`, `clear_turn_override_backend(...)`
  - New `"Turn & Broken-Date (FWDS)"` tab (`quantlib-turn-analyzer-tab`) and callbacks in `src/dash_app/tabs/quantlib_tab.py`

- [ ] **Step 1: Add tests for `FXPointsEngine.get_turn_analysis` and override round-tripping in `tests/pricing/test_fx_forward_pricer.py`**
- [ ] **Step 2: Implement `get_turn_analysis` and enhanced `get_daily_points_ladder` / `price_broken_date` in `src/analytics/engines/fx_points_engine.py`, plus service wrappers in `src/analytics/engines/quantlib_dash_engine.py` and UI layout/callbacks in `src/dash_app/tabs/quantlib_tab.py`**
- [ ] **Step 3: Run full test suite (`pytest tests/pricing/test_fx_forward_pricer.py tests/pricing/test_turn_predictor.py tests/strategies/test_turn_detector.py`) and verify all pass**
- [ ] **Step 4: Update `docs/02_architecture/MASTER_SPECIFICATION.md` §4.14 to document the LSEG Adfin turn-adjusted interpolation, historical similar-turn predictor, and manual override hierarchy**
