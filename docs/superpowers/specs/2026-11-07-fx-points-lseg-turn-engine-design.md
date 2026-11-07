# LSEG-Aligned FX Forward Points, Market-Specific Turn Calendar, Historical Turn Predictor & Override Engine — Design Specification

**Date:** 2026-11-07  
**Status:** Approved for Implementation Planning  
**Target Modules:**
- `src/strategies/turn_detector.py` (Joint-calendar value-date engine, market-specific turn windows & signatures)
- `src/pricing/turn_predictor.py` (Historical similar-turn TN/ON estimator, LSEG pillar-kink extractor, and manual override resolver)
- `config/turn_overrides.json` (Persistent trader override store by pair+date and pair+signature)
- `src/pricing/fx_forward_pricer.py` (LSEG Adfin `FWDS` / `FxDatesAndRates` broken-date interpolation, OIS step + turn curve, and day-by-day points ladder)
- `src/analytics/engines/fx_points_engine.py` (Engine API for Turn Table, Broken-Date Calculator, and Day-by-Day Ladder)
- `src/dash_app/tabs/quantlib_tab.py` (LSEG `FWDS`-style Turn & Broken-Date Analyzer panel in `/quantlib`)

---

## 1. Problem Statement & Audit Findings

An audit of the FX Forward & Points engine (`FXForwardPricer`, `FXPointsEngine`, `turn_detector`, `ForwardScanner`) identified six structural gaps preventing accurate day-by-day forward points pricing across market-specific turns:

1. **Auto-detected turns carry zero magnitude:** `get_turns_in_interval()` returns `{turn_date, turn_type, turn_days, description}` without `jump_points` or `jump_rate_bps`. Consequently, `build_daily_points_ladder()` and `interpolate_broken_date_points()` produce **0.0 points** of turn adjustment unless the caller manually constructs turn dictionaries.
2. **Inconsistent turn input handling across pricers:** `interpolate_broken_date_with_meeting_steps()` reads `turn.get("jump_points", 0.0)` only and ignores `jump_rate_bps`, whereas `interpolate_broken_date_points()` supports both. Furthermore, `front_end_ois_forward_curve()` accepts `turns` in its signature but never references the parameter.
3. **Turn dates ignore currency holidays (weekend-only):** `_last_business_day_of_month()` and `_add_business_days()` only skip Saturday/Sunday. As a result, `EURUSD`, `USDJPY`, `USDCNH`, `USDKRW`, and `AUDUSD` receive identical turn dates:
   - `USDJPY` Year-End is dated Dec 31 instead of spanning the Japanese bank holiday window (`Dec 30 -> Jan 4`, 5 nights).
   - `USDCNH` Q3/Golden Week is dated Sep 30 with `turn_days=3` instead of spanning across China National Day Golden Week (`Sep 30 -> Oct 8`, 8 nights).
   - Currencies outside `{USD, EUR, GBP, JPY, CNY, CNH, HKD, SGD}` fall back to the US calendar.
4. **Conflation of detection window with accrual days:** `WINDOW_DAYS` (`Year-End: 5`, `Quarter-End: 3` business days) is a historical signal-detection window, not the calendar nights $N_{\text{turn}} = (t_{\text{end}} - t_{\text{start}}).\text{days}$ over which the turn funding rate accrues.
5. **Off-by-one value-date jump application:** Using `turn_d <= t` applies the full turn jump on the pre-turn value date itself rather than across $(t_{\text{start}}, t_{\text{end}}]$ (landing in full on the first post-turn value date $t_{\text{end}}$).
6. **Corrupted holiday entries & inconsistent day-count basis:** `HOLIDAYS_BY_REGION["SG"]` for 2030 contains 64 consecutive weekdays; `HOLIDAYS_BY_REGION["HK"]` for 2030 contains 9 consecutive days in early January; `turn_detector.compute_turn_jump_premium` uses a 365 basis for `USDJPY` while `FXForwardPricer.basis_divisor` uses 360.

---

## 2. Reference Methodology: LSEG Workspace `FWDS` & Adfin `FxDatesAndRates`

This design follows the **LSEG Workspace `FWDS` (FX Forwards Calculator)** and **Adfin `FxDatesAndRates` Turn-Impact Adjusted Curve** methodology, combined with the academic FX swap microstructure literature (Fei 2023; Borio et al. 2018 BIS; Clark 2011):

### 2.1 Joint Calendar & Settlement Conventions (`FxDatesAndRates`)
- **Spot Lag ($N_{\text{spot}}$):**
  - $T+1$ pairs: `USDCAD`, `USDTRY`, `USDPHP`, `USDRUB`.
  - $T+2$ pairs: All other G10 and EM pairs (`EURUSD`, `USDJPY`, `GBPUSD`, `AUDUSD`, `NZDUSD`, `USDCHF`, `USDCNH`, `USDHKD`, `USDSGD`, `USDKRW`, `USDTWD`, `USDINR`, `USDIDR`, `USDMYR`, `USDTHB`, `USDBRL`, `USDMXN`, `USDZAR`, etc.).
  - Spot date $T_{\text{spot}}$ is computed by advancing $N_{\text{spot}}$ good business days for the currency pair, ensuring $T_{\text{spot}}$ is a valid joint settlement day across Base, Quote, and (for crosses) USD.
- **Pre-Spot vs Post-Spot Tenors:**
  - `ON` (Overnight): $T_0 \to T_1$ (first joint business day after trade date $T_0$).
  - `TN` (Tom-Next): $T_1 \to T_{\text{spot}}$ (for $T+2$ pairs).
  - `Spot`: $T_{\text{spot}}$ ($\text{Forward Points} = 0.0$).
  - `SN` (Spot-Next): $T_{\text{spot}} \to T_{\text{spot}+1\text{bd}}$.
  - Standard Tenors (`1W`, `2W`, `3W`, `1M`..`12M`, `18M`, `2Y`): Rolled from $T_{\text{spot}}$ on the joint calendar using **Modified Following** and the **End-End (EOM) Rule** (when $T_{\text{spot}}$ is the last joint business day of a month, all monthly tenors `nM` settle on the last joint business day of their target month).

### 2.2 Turn Window Geometry & Conversion Identity
Every discrete calendar turn $k$ on a pair's joint calendar is defined by:
- $t_{\text{start}, k}$: Last good joint settlement date on or before the calendar boundary (the pre-turn value date).
- $t_{\text{end}, k}$: First good joint settlement date strictly after the calendar boundary / holiday cluster (the post-turn value date).
- $N_{\text{turn}, k} = (t_{\text{end}, k} - t_{\text{start}, k}).\text{days} \ge 1$: Exact calendar nights over which the turn funding rate applies.

The annualized turn jump rate $\Delta r_{\text{turn}, k}$ (in basis points, quote minus base orientation) and the discrete forward points jump $J_{\text{pts}, k}$ (in pips) satisfy the exact LSEG Adfin identity:

$$J_{\text{pts}, k} = S_0 \times \left(\frac{\Delta r_{\text{turn}, k} \times 10^{-4}}{\text{Basis}}\right) \times N_{\text{turn}, k} \times \text{PipScale}$$

$$\Delta r_{\text{turn}, k} = \left(\frac{J_{\text{pts}, k}}{S_0 \times \text{PipScale}}\right) \times \left(\frac{\text{Basis}}{N_{\text{turn}, k}}\right) \times 10^{4}$$

where $\text{Basis} \in \{360.0, 365.0\}$ is given by `FXForwardPricer.basis_divisor(pair)` and $\text{PipScale} \in \{1.0, 100.0, 10000.0\}$ by `FXForwardPricer.pip_scale(pair)`.

### 2.3 Piecewise Turn-Adjusted & Meeting-Stepped Broken-Date Interpolation
Given surrounding market pillars $(t_1, \text{FP}_1)$ and $(t_2, \text{FP}_2)$ with $t_1 < t_2$:
1. Identify all turns $k$ whose window intersects $(t_1, t_2]$ (i.e. $t_{\text{end}, k} > t_1$ and $t_{\text{start}, k} < t_2$).
2. Compute the fraction of turn $k$ accrued by any date $t$:
   $$\alpha_k(t) = \text{clip}\!\left(\frac{(t - t_{\text{start}, k}).\text{days}}{N_{\text{turn}, k}},\, 0.0,\, 1.0\right)$$
   - For $t \le t_{\text{start}, k}$: $\alpha_k(t) = 0.0$ (zero turn jump on the pre-turn value date).
   - For $t \ge t_{\text{end}, k}$: $\alpha_k(t) = 1.0$ (100% of turn jump on the first post-turn value date and beyond).
   - For intermediate calendar days $t \in (t_{\text{start}, k}, t_{\text{end}, k})$: accrues linearly at $J_{\text{pts}, k} / N_{\text{turn}, k}$ points per calendar night.
3. Total turn points inside $[t_1, t_2]$:
   $$J_{\text{total}} = \sum_{k} J_{\text{pts}, k} \cdot \left(\alpha_k(t_2) - \alpha_k(t_1)\right)$$
4. With central bank meetings $m$ at dates $\tau_m \in (t_1, t_2]$ introducing daily slope steps $\Delta m_m = S_0 \cdot (\pm \Delta r_m / \text{Basis}) \cdot \text{PipScale}$, solve for the initial smooth daily carry slope $m_0$:
   $$m_0 = \frac{(\text{FP}_2 - \text{FP}_1) - J_{\text{total}} - \sum_{m} \Delta m_m \cdot (t_2 - \tau_m).\text{days}}{(t_2 - t_1).\text{days}}$$
5. Evaluate broken-date forward points at $t \in [t_1, t_2]$:
   $$\text{FP}(t) = \text{FP}_1 + m_0 \cdot (t - t_1).\text{days} + \sum_{\tau_m < t} \Delta m_m \cdot (t - \tau_m).\text{days} + \sum_{k} J_{\text{pts}, k} \cdot \left(\alpha_k(t) - \alpha_k(t_1)\right)$$
   *(Note: A central bank decision on date $\tau_m$ changes the overnight rate starting on $\tau_m$, so its cumulative point impact at settlement date $t$ is proportional to $(t - \tau_m).\text{days}$ for $t > \tau_m$, while the instantaneous forward slope steps on $\tau_m$.)*

### 2.4 Dual Roll Metrics in the LSEG `FWDS` Ladder (`Period Pts` vs `Pts/Day`)
For consecutive ladder dates $d_{i-1} \to d_i$ with $\delta d_i = (d_i - d_{i-1}).\text{days}$:
- `period_days` ($\delta d_i$): Calendar nights in the step (1 on calendar-day grid; 1, 3, or $N_{\text{turn}}$ on value-date grid).
- `period_points` ($\Delta \text{FP}_i = \text{FP}(d_i) - \text{FP}(d_{i-1})$): Total swap points rolled over the step.
- `pts_per_day` ($\Delta \text{FP}_i / \delta d_i$): Per-calendar-day points rate (matches `daily_slope` on a 1-day grid and normalizes multi-day weekend/holiday rolls on a value-date grid).
- `smooth_pts_per_day` and `turn_pts_per_day`: Decomposition of `pts_per_day` into smooth interest-rate carry vs turn premium.

---

## 3. Component Design

### 3.1 Joint Calendar & Turn Window Engine (`src/strategies/turn_detector.py`)

#### Currency-to-Calendar Mapping
- Extend `CURRENCY_TO_REGION` and build `_get_ql_calendar(ccy)` using `QuantLib` calendars (`UnitedStates(Settlement)`, `TARGET`, `UnitedKingdom`, `Japan`, `China(IB)`, `HongKong`, `Singapore`, `SouthKorea(Settlement)`, `Taiwan`, `India`, `Indonesia`, `Australia`, `NewZealand`, `Canada`, `Switzerland`, `Norway`, `Sweden`, `Mexico`, `Brazil`, `SouthAfrica`, `Turkey`, `Poland`, `CzechRepublic`, `Hungary`) supplemented by Python `holidays` and cleaned `HOLIDAYS_BY_REGION` overrides.
- Clean `HOLIDAYS_BY_REGION`:
  - Fix `SG` 2030 (replace the 64-day corrupted block with actual 2030 Singapore public holidays).
  - Fix `HK` 2030 (replace the Jan 2–10 block with actual 2030 Hong Kong public holidays).
  - Add Japanese Bank Act year-end holidays (`Dec 31`, `Jan 2`, `Jan 3`) across 2024–2030 in `HOLIDAYS_BY_REGION["JP"]`.
- **Joint Business Day Helpers:**
  - `is_joint_business_day(d: dt.date, pair: str | None = None) -> bool`: True iff `d` is a weekday and not a holiday for either currency in `pair`.
  - `add_joint_business_days(d: dt.date, n: int, pair: str | None = None) -> dt.date`
  - `last_joint_business_day_of_month(year: int, month: int, pair: str | None = None) -> dt.date`
  - `get_spot_date(trade_date: dt.date, pair: str) -> dt.date` and `get_standard_pillar_dates(trade_date: dt.date, pair: str, tenors: list[str] | None = None) -> dict[str, dt.date]` (implementing $T+1$/$T+2$ spot lag, `ON`/`TN`/`Spot`/`SN`, and Modified Following + EOM for `1W`..`2Y`).

#### Market-Specific Turn Windows & Signatures
`get_turns_in_interval(start_date, end_date, pair=None, types=None, include_cb=False)` returns discrete turn records with exact joint-calendar windows:
- **Turn Record Schema:**
  ```python
  {
      "turn_date": dt.date,        # Alias for turn_start (last pre-turn good value date)
      "turn_start": dt.date,       # Last good joint settlement date before the turn
      "turn_end": dt.date,         # First good joint settlement date after the turn
      "boundary_date": dt.date,    # Nominal calendar boundary (e.g., 2026-12-31)
      "turn_days": int,            # Exact accrual nights = (turn_end - turn_start).days
      "turn_type": str,            # "Year-End" | "Quarter-End" | "Month-End" | "IMM" | "Holiday"
      "signature": str,            # Market-specific signature for historical matching
      "description": str,
  }
  ```
- **Market-Specific Signatures (`signature`):**
  - `Year-End`: December month-end boundary (for `USDJPY`, `turn_start` is Dec 30 and `turn_end` is Jan 4 / first good day after Jan 3).
  - `JP-Fiscal-Year-End`: March month-end when `"JPY"` in `pair`.
  - `JP-Fiscal-Half-Year`: September month-end when `"JPY"` in `pair`.
  - `CN-Golden-Week`: Late-Sep / early-Oct holiday cluster when `"CNH"` or `"CNY"` in `pair` (merges Q3-End with Golden Week when contiguous so the turn spans from the last pre-Golden-Week business day to the first post-Golden-Week business day).
  - `Lunar-New-Year`: Multi-day Jan/Feb holiday cluster (≥ 3 consecutive non-business days) for `CNH`, `CNY`, `KRW`, `TWD`, `HKD`, `SGD`.
  - `KR-Chuseok`: Sep/Oct multi-day holiday cluster for `KRW`.
  - `Quarter-End-Q1`, `Quarter-End-Q2`, `Quarter-End-Q3`: Standard Mar/Jun/Sep quarter-ends.
  - `Month-End`: Non-quarter month-ends (`Jan, Feb, Apr, May, Jul, Aug, Oct, Nov`).
  - `IMM`: 3rd Wednesday of Mar/Jun/Sep/Dec.
  - `Holiday`: Any other multi-day holiday cluster ($\ge 4$ calendar nights between consecutive joint business days, i.e., $\ge 2$ contiguous weekday holidays).
- By default (`include_cb=False`), `Central-Bank` is **not** emitted as a turn jump in `get_turns_in_interval` so it is never double-counted against `get_central_bank_meetings`.

---

### 3.2 Historical Similar-Turn Predictor & Override Engine (`src/pricing/turn_predictor.py`)

#### Historical TN/ON Measurement (`measure_historical_turns`)
1. Given `pair` and `lookback_years` (default `5`), determine the short-end roll ticker (`{fwd_prefix}TN Curncy`, falling back to `{fwd_prefix}ON Curncy` or `{fwd_prefix}SN Curncy`) and spot ticker (`{pair} Curncy`).
2. Fetch daily historical close prices via `dao.market.history` (or Bloomberg `bdh` when terminal is online, or caller-supplied `hist_tn` / `hist_spot` DataFrames for deterministic testing).
3. Enumerate all historical turns in the lookback interval via `get_turns_in_interval(hist_start, hist_end, pair=pair)`.
4. For each historical turn $k$ with window $[t_{\text{start}, k}, t_{\text{end}, k}]$ and $N_{\text{turn}, k} = (t_{\text{end}, k} - t_{\text{start}, k}).\text{days}$:
   - Find the trade date $T_{\text{obs}}$ whose TN value window $[v_{\text{start}}(T_{\text{obs}}), v_{\text{end}}(T_{\text{obs}})]$ spans the turn (or the closest trade date within $\pm 1$ business day of $t_{\text{start}, k} - 1\text{bd}$).
   - Normalize surrounding non-turn TN observations $j \in [-15, -3] \cup [+3, +15]$ business days around $T_{\text{obs}}$ by their own value-window day counts $\delta d_j = (v_{\text{end}}(T_j) - v_{\text{start}}(T_j)).\text{days}$:
     $$\hat{c}_{\text{daily}, k} = \text{median}_{j}\!\left(\frac{\text{Pts}_{\text{TN}}(T_j)}{\delta d_j}\right)$$
   - Compute excess turn points and annualized jump rate (bps per turn-night):
     $$\text{points}_{\text{turn}, k} = \text{Pts}_{\text{TN}}(T_{\text{obs}}) - \hat{c}_{\text{daily}, k} \times N_{\text{turn}, k}$$
     $$\Delta r_{\text{turn}, k}\text{ (bps)} = \text{FXForwardPricer.points\_to\_turn\_jump}\!\left(S(T_{\text{obs}}),\, \text{points}_{\text{turn}, k},\, \text{pair},\, N_{\text{turn}, k}\right)$$

#### Recency-Weighted Similar-Turn Prediction (`predict_turn`)
For a target future turn with `(pair, signature, turn_type, turn_days)` at reference date $T_{\text{ref}}$:
1. **Candidate Selection Hierarchy:**
   - **Tier 1 (`pair_signature`):** Past turns for the same `pair` with matching `signature`.
   - **Tier 2 (`pair_type`):** Past turns for the same `pair` with matching `turn_type` (if Tier 1 has $< 1$ observation).
   - **Tier 3 (`cross_pair_signature`):** Past turns with matching `signature` across cached peers in the same region.
   - **Tier 4 (`model_default`):** Calibrated market-specific prior table `DEFAULT_TURN_RATES_BPS[(pair_or_ccy, signature_or_type)]` (e.g. `USDJPY` `Year-End`: `-145.0` bps, `JP-Fiscal-Year-End`: `-85.0` bps; `EURUSD` `Year-End`: `+95.0` bps; `USDCNH` `Year-End`: `+110.0` bps, `CN-Golden-Week`: `+65.0` bps, `Lunar-New-Year`: `+80.0` bps; `USDKRW` `Year-End`: `-90.0` bps; generic `Quarter-End`: $\pm 35.0$ bps; generic `Month-End`: $\pm 15.0$ bps; `IMM`: $\pm 8.0$ bps — signed consistently with each pair's typical USD funding squeeze direction).
2. **Recency Weighting ($H = 2.0\text{ years}$):**
   - Each historical analog at date $t_i$ receives weight:
     $$w_i = 2^{-(T_{\text{ref}} - t_i).\text{days} / (365.25 \times H)}$$
   - Compute weighted median `predicted_rate_bps`, weighted 25th/75th or `[min_bps, max_bps]` range, and convert to `predicted_points` using the target turn's exact $N_{\text{turn}}$ and current `spot`.

#### Manual Override Store & Resolution (`config/turn_overrides.json`)
- **File Schema (`config/turn_overrides.json`):**
  ```json
  {
    "by_date": {
      "USDJPY": {
        "2026-12-30": {
          "jump_rate_bps": -180.0,
          "note": "Desk year-end funding squeeze override"
        }
      }
    },
    "by_signature": {
      "USDCNH": {
        "CN-Golden-Week": {
          "jump_rate_bps": 75.0,
          "note": "Golden Week offshore CNH squeeze"
        }
      }
    }
  }
  ```
- Overrides may specify either `"jump_rate_bps"` or `"jump_points"`; the resolver computes the counterpart using `(spot, pair, turn_days)` so both fields are always populated.
- **CRUD API on `TurnPredictor`:**
  - `load_overrides() -> dict`
  - `set_override(pair: str, key: str, jump_rate_bps: float | None = None, jump_points: float | None = None, mode: Literal["date", "signature"] = "date", note: str = "") -> dict`
  - `remove_override(pair: str, key: str, mode: Literal["date", "signature"] = "date") -> dict`
  - `resolve_turns(pair: str, start_date: dt.date, end_date: dt.date, spot: float, types: list[str] | None = None, turn_overrides: dict | list | None = None, hist_tn: pd.Series | None = None, hist_spot: pd.Series | None = None, use_default_priors: bool = True) -> list[dict[str, Any]]`
- **Resolution Precedence (highest to lowest):**
  1. `call_override`: Passed via `turn_overrides` argument (matched by `turn_date`/`turn_start`/`boundary_date` or `signature`/`turn_type`).
  2. `config_date`: Entry in `config/turn_overrides.json` under `by_date[pair][date_str]` (matching `turn_start`, `turn_date`, or `boundary_date`).
  3. `config_signature`: Entry in `config/turn_overrides.json` under `by_signature[pair][signature]` or `by_signature[pair][turn_type]`.
  4. `historical_similar`: Recency-weighted historical TN/ON estimate.
  5. `model_default`: Calibrated market-specific prior (when `use_default_priors=True`).

---

### 3.3 Pricing Engine Unification (`src/pricing/fx_forward_pricer.py`)

1. **Unified Turn Normalization Helper (`_normalize_turn_entry`):**
   - Accepts any turn dict (whether raw from `get_turns_in_interval`, enriched by `TurnPredictor`, or hand-passed in unit tests).
   - Resolves `turn_start`, `turn_end`, `turn_days`:
     - If `turn_start` and `turn_end` are present, uses them directly.
     - If only `turn_date` is supplied (legacy/test format), sets `turn_start = turn_date - 1d` and `turn_end = turn_date` so that `alpha(t)` is `0.0` for `t < turn_date` and `1.0` for `t >= turn_date` (preserving backward compatibility with tests that pass `{"turn_date": ..., "jump_points": ...}` while fixing real calendar turns where `turn_start` is the pre-turn value date and `turn_end` is the post-turn value date).
   - Resolves `jump_points` and `jump_rate_bps`:
     - If `jump_points` is present, computes `jump_rate_bps = points_to_turn_jump(...)`.
     - Else if `jump_rate_bps` is present, computes `jump_points = turn_jump_to_points(...)`.
   - When `turns is None` in `interpolate_broken_date_points`, `interpolate_broken_date_with_meeting_steps`, `front_end_ois_forward_curve`, or `build_daily_points_ladder`, automatically calls `TurnPredictor.resolve_turns(...)` so auto-detected turns carry non-zero market-specific predicted/overridden jumps.
2. **Unified Broken-Date & Meeting-Step Interpolation:**
   - Both `interpolate_broken_date_points` and `interpolate_broken_date_with_meeting_steps` use `_normalize_turn_entry` and fractional turn accrual $\alpha_k(t) = \text{clip}((t - t_{\text{start}, k}).\text{days} / N_{\text{turn}, k}, 0, 1)$.
   - Consequently, passing `jump_rate_bps` or `jump_points` produces identical results across both methods.
3. **OIS Curve Turn Integration (`front_end_ois_forward_curve`):**
   - Resolves `turns` via `TurnPredictor.resolve_turns(...)` when `turns is None`.
   - On each day $d \in [1, \text{days\_lookahead}]$ with date `cur_date`:
     - Computes smooth OIS daily carry slope $m_{\text{ois}}(d) = S_0 \cdot ((r_{\text{quote, inst}} - r_{\text{base, inst}}) / \text{Basis}) \cdot \text{PipScale}$.
     - Computes incremental turn points accrued on day $d$:
       $$\Delta J(d) = \sum_{k} J_{\text{pts}, k} \cdot \left(\alpha_k(\text{cur\_date}) - \alpha_k(\text{cur\_date} - 1\text{d})\right)$$
     - Sets `daily_slope = m_ois(d) + delta_J(d)` (`smooth_daily_slope = m_ois(d)`, `turn_daily_points = delta_J(d)`), and accumulates `cumulative_points += daily_slope`.
     - Includes any turn jump accrued within `[cur_date, cur_date + 7d]` in `fwd_1w_points`.
4. **LSEG `FWDS` Daily Ladder (`build_daily_points_ladder`):**
   - Supports `schedule_mode: Literal["calendar", "value_dates"] = "calendar"`:
     - `"calendar"`: Continuous $d \in [0, \text{days\_lookahead}]$ calendar-day grid (with `value_date` indicating the effective joint business day, `period_days = 1`, `pts_per_day = daily_slope`, `smooth_pts_per_day`, `turn_pts_per_day`, `naive_points`, and `turn_adjustment`).
     - `"value_dates"`: Iterates strictly across good joint settlement dates (`ON`, `TN`, `Spot`, `SN`, and each subsequent joint business day), reporting `period_days` ($\delta d_i$), `period_points` ($\Delta \text{FP}_i$), and `pts_per_day` ($\Delta \text{FP}_i / \delta d_i$).
   - Corrects milestone tenor labels using `get_standard_pillar_dates(t0, pair)` when aligned to trade date, while keeping standard day-offset labels when `val_date` is treated as Spot ($d=0$).

---

### 3.4 Engine & `/quantlib` UI Integration (`fx_points_engine.py` & `quantlib_tab.py`)

#### `FXPointsEngine` New & Enhanced Methods
- `get_turn_analysis(pair, spot=None, lookahead_days=180, val_date=None, turn_overrides=None)`:
  - Returns the resolved upcoming turns table (`df_turns`), historical analogs table (`df_analogs`), active overrides, and summary metrics.
- `get_daily_points_ladder(...)`:
  - Accepts `turn_overrides`, `schedule_mode`, and returns `df_turns` alongside `df_ladder`, plotting both `Turn-Adjusted Forward Points` and `Naive Linear Points` on the primary axis and `Pts/Day` (decomposed by smooth carry vs turn impact) on the secondary axis.
- `price_broken_date(...)`:
  - Accepts `turn_overrides` and `meetings`, returning full LSEG `FWDS` decomposition (`broken_points`, `broken_outright`, `naive_points`, `turn_adjustment`, `smooth_slope_daily`, `total_turn_jump`, `turns_applied`, `turns_straddling`).

#### `/quantlib` Tab Addition: "Turn & Broken-Date Analyzer (LSEG FWDS)"
Added as a dedicated sub-tab in `src/dash_app/tabs/quantlib_tab.py`:
- **Controls Row:** Pair selector (`ql-turn-pair`), Lookahead days slider (`ql-turn-lookahead`, 30–365d), Schedule Mode toggle (`Calendar Days` vs `Joint Value Dates`), Broken Date picker (`ql-turn-broken-date`), and `Run Turn & Ladder Analysis` button (`ql-turn-run-btn`).
- **Manual Override Editor Bar:** Turn Signature / Date selector (`ql-turn-override-key`), Override Rate (bps) input (`ql-turn-override-bps`), Note input (`ql-turn-override-note`), `Save Override` (`ql-turn-save-btn`) and `Clear Override` (`ql-turn-clear-btn`) buttons writing to `config/turn_overrides.json`.
- **Outputs:**
  1. **Broken-Date Calculator Metric Cards (`ql-turn-broken-metrics`)**: Outright, Turn-Adjusted Points, Naive Linear Points, Turn Impact (pts & bps), Smooth Pts/Day.
  2. **Upcoming Turns & Historical Prediction Table (`ql-turn-table`)**: Shows `Signature`, `Turn Window (Start -> End)`, `Nights`, `Hist Pred (bps)`, `Hist Band [Min, Max]`, `Active Rate (bps)`, `Jump (pts)`, `Source` (`call_override` / `config_date` / `config_signature` / `historical_similar` / `model_default`), `Note`.
  3. **Charts (`ql-turn-fig-ladder` & `ql-turn-fig-analogs`)**:
     - Left: Day-by-Day Forward Points Ladder (`Turn-Adjusted` vs `Naive Smooth`) + `Pts/Day` step bars with `[Turn]` and `[CB]` markers.
     - Right: Historical Similar-Turn Analogs bar chart (realized turn jump bps across past occurrences vs current active rate).
  4. **Day-by-Day Ladder Table (`ql-turn-ladder-table`)**: Full tabular output.

---

## 4. Verification & Testing Plan

1. **Unit Tests (`tests/pricing/test_fx_forward_pricer.py`, `tests/strategies/test_turn_detector.py`, `tests/pricing/test_turn_predictor.py`):**
   - Market-specific turn windows: verify `USDJPY` Dec Year-End spans Dec 30 $\to$ Jan 4 (`turn_days = 5`), `USDCNH` Oct Golden Week spans Sep 30 $\to$ Oct 8 (`turn_days = 8`), `USDKRW` Chuseok and Lunar New Year windows are detected, and SG/HK 2030 holiday counts are normal ($\le 17$ days/year).
   - Historical TN turn measurement: feed synthetic TN & spot series with known baseline carry and a known year-end spike; verify `measure_historical_turns` and `predict_turn` recover the exact jump in bps and points with recency weighting.
   - Override precedence: verify `call_override > config_date > config_signature > historical_similar > model_default` and round-trip persistence to a temporary `turn_overrides.json`.
   - Pricing mechanics:
     - Auto-detected turns (`turns=None`) produce non-zero turn adjustments in `interpolate_broken_date_points`, `interpolate_broken_date_with_meeting_steps`, `front_end_ois_forward_curve`, and `build_daily_points_ladder`.
     - Passing `jump_rate_bps` works identically in both `interpolate_broken_date_points` and `interpolate_broken_date_with_meeting_steps`.
     - Pre-turn value date $t = t_{\text{start}}$ has `0.0` turn jump applied; first post-turn value date $t = t_{\text{end}}$ has `100%` of the turn jump applied; intermediate calendar days accrue $1 / N_{\text{turn}}$ per day.
     - Basis divisor consistency between `turn_detector.compute_turn_jump_premium` and `FXForwardPricer.points_to_turn_jump` for `USDJPY`, `EURUSD`, `GBPUSD`, `USDKRW`.
2. **Engine & UI Integration Tests:**
   - Verify `FXPointsEngine.get_turn_analysis`, `get_daily_points_ladder`, and `price_broken_date` return complete dicts/figures without errors.
   - Verify `/quantlib` layout and Turn Analyzer callback execution.
