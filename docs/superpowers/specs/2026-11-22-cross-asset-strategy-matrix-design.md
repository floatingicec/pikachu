# Cross-Asset Multi-Horizon Strategy Backtest Matrix — Design Specification

**Date:** 2026-11-22  
**Status:** Approved for Spec Review  
**Architecture Path:** Engine-First (`src/backtest/matrix/`), followed by Shared Dash UI Panel (`/strategy-matrix` + `/backtest` sub-tab)  
**Compliance:** 4-Gate Institutional Standard, Strict Zero-Mock Policy (`DataStatus.UNAVAILABLE`), DAO-First (`src.data.unified_dao`), Max Function Length ≤ 50 lines, TDD Mandatory

---

## 1. Purpose & Intent

Build a unified, risk-normalized quantitative backtesting engine and comparative dashboard table that evaluates **FX spot/carry/momentum**, **FX option structures across moneyness**, and **Rates curve slope & curvature/butterfly trades** over **1W (5d), 2W (10d), 1M (21d), and 3M (63d)** horizons side-by-side so portfolio managers can objectively see *what worked*, *in native desk units and risk-adjusted terms*, and *under which volatility/signal regimes*.

### Core Design Constraints (Agreed with User)
1. **Engine-First Delivery:** Build, verify, and parity-test the standalone Python package (`src/backtest/matrix/`) before wiring Dash UI components.
2. **Strict Fixed-Strike Default for FX Options:** On each trade entry date $t_0$, absolute strike(s) $K$ are locked at inception and held fixed until expiry $t_0 + H$ (never re-struck mid-trade), marked-to-market daily with shrinking time-to-expiry $\tau_t$ off the live historical smile, and settled at exact intrinsic payoff.
3. **Optional Floating-Strike Mode with Configurable Roll Window:** Users can toggle to floating-strike mode with an explicit roll interval (`1D`, `5D / 1W`, `10D / 2W`, `21D / 1M`), closing existing legs at live MTM (paying option bid-ask TC) and opening fresh legs re-centered to target moneyness at each roll boundary.
4. **Dual Moneyness & Hedging Modes:** Default to **Delta-Anchored** strikes (`ATM / 35D / 25D / 15D / 10D`) across both **Unhedged** and **Daily Delta-Hedged** modes, with a toggle for **Fixed % OTM** (`ATM / ±1% / ±2% / ±3%`) alongside **DNT Corridors** (`±1.0% / ±1.5% / ±2.0% / ±2.5%`).
5. **Dual Entry & Regime Modes:** **Unconditional Rolling** baseline by default + toggleable **Signal-Triggered** entries (strictly zero-lookahead) and **3-State HMM Vol Regime** slicing (`Low / Normal / Crisis`).
6. **Dual Rates Fly Weighting:** **Duration-Neutral** modified-duration weights by default + toggle for **50/50 Equal-Weighted** flies.
7. **Dual UI Mounting (Zero Duplication):** Mount one shared panel component both at standalone route `/strategy-matrix` and as a new sub-tab `"Cross-Asset Matrix (1W–3M)"` inside `/backtest`.
8. **Optional Real-Data Bloomberg Backfill:** Include an idempotent DAO backfill script (`scripts/backfill_matrix_market_data.py`) to populate confirmed DB gaps using live Bloomberg (`127.0.0.1:8194`), while keeping the engine 100% offline-safe under Zero-Mock rules.

---

## 2. Verified Data Landscape & Provenance Rules

### 2.1 Existing Canonical Data (`UnifiedDAO` → MariaDB `daily_prices` & `fx_forwards`)
- **FX Spot (`daily_prices`):** 19+ pairs (`EURUSD`, `USDJPY`, `GBPUSD`, `AUDUSD`, `NZDUSD`, `USDCAD`, `USDCHF`, `USDCNH`, `USDKRW`, `USDSGD`, `USDINR`, `USDIDR`, `USDTHB`, `USDTWD`, `USDMXN`, `USDZAR`, `AUDNZD`, `EURJPY`, `EURGBP`, `XAUUSD`), `2015-01-01 → 2026-11-20` (~3,100 rows each).
- **FX Forwards / Carry (`fx_forwards` + `daily_prices`):** 33 pairs × `1W, 1M, 3M, 6M, 12M` in `fx_forwards` (`2021-06 → 2026-07`) plus `1M/3M/12M` forward/NDF series in `daily_prices` through `2026-11-20`.
- **FX Vol Smiles (`daily_prices` — NOT legacy `vol_surfaces` which stops at 2024-06 with zero RR/BF):**
  - *Tier 1 (Full 5-point smile):* `EURUSD` (`V1W, V2W, V1M, V3M`, `25R1W/1M/3M`, `25B1W/1M/3M`, `10R1M`, `10B1M`).
  - *Tier 2 (3-point smile):* `USDJPY`, `GBPUSD`, `USDCNH` (`V1W/1M/3M`, `25R1W/1M/3M`, `25B1M/3M`); `AUDUSD`, `USDCAD`, `USDCHF` (`V1M/3M`, `25R1M/3M`, `25B1M/3M`).
  - *Tier 3 (ATM + 25R skew):* `USDKRW`, `EURPLN`, `XAUUSD` (`V1W/1M/3M`, `25R1W/1M/3M`).
  - *Tier 4 (ATM-only):* `USDIDR`, `USDINR`, `USDMYR`, `USDPHP`, `AUDJPY`, `EURAUD`, `EURGBP`, `NZDUSD` (`V1M/3M`).
- **Rates Curves (`daily_prices`):**
  - Multi-year ready: `USD UST` (`USGG2/3/5/7/10/30YR`), `USD SOFR` (`USOSFR1/2/3/5/7/10/20/30`), `USD Breakevens` (`USGGBE02/05/10/30`), `EUR ESTR` (`EESWE2/5/10/30`), `SGD SORA` (`SDSOA2/5/10`), `JPY TONA` (`JYSOA2/5/10`).
  - Short histories needing backfill: `GBP SONIA` (`BPSWS2/30` = 64d), `AUD Swap` (`ADSW2/5/10` = 65d).

### 2.2 Starter Default Universe
- **FX & FX Options:** `EURUSD`, `USDJPY`, `GBPUSD`, `USDCNH`, `USDKRW` (user can multi-select any additional DB pair).
- **Rates Curves:** `USD SOFR`, `USD UST`, `EUR ESTR`, `SGD SORA` (user can add `USD BEI`, `JPY TONA`, `GBP SONIA`, `AUD Swap`).

### 2.3 Smile Interpolation & Zero-Mock Provenance
- **Ticker Alias Resolution:** `data_loader.py` resolves canonical Bloomberg short/full aliases (e.g., `EURV1W Curncy` / `EURUSDV1W Curncy`, `JPY25R1M Curncy` / `USDJPY25R1M Curncy`, `CNH25R1M Curncy` / `USDCNH25R1M Curncy`, `KRW25R1M Curncy` / `USDKRW25R1M Curncy`) picking the deepest, freshest canonical series per node.
- **2W Tenor Interpolation:** Where `V2W` (or `25R2W`/`25B2W`) is not directly stored, total variance $w(T) = \sigma^2(T) T$ is linearly interpolated between `1W` and `1M`:
  $$\sigma_{2W} = \sqrt{\frac{w_{1W} + \frac{T_{2W} - T_{1W}}{T_{1M} - T_{1W}}(w_{1M} - w_{1W})}{T_{2W}}}$$
  with calendar-arbitrage clamp $w_{2W} \ge w_{1W}$ and explicit `data_provenance = "2W Var-Interp"`.
- **Missing Series Policy:** If a required spot, ATM vol, or curve pillar is missing or has `< max(20, H)` observations in the requested date range, that `(instrument, strategy, window)` row is emitted with `data_status = "UNAVAILABLE"` and an explicit reason — never fabricated with synthetic data or random walks.

### 2.4 Idempotent Real-Data Bloomberg Backfill (`scripts/backfill_matrix_market_data.py`)
- Uses `UnifiedDAO` / Bloomberg Desktop API (`127.0.0.1:8194`) to backfill only missing date ranges (never overwrites newer valid data) for:
  - `2W` FX ATM vols: `USDJPYV2W`, `GBPUSDV2W`, `USDCNHV2W`, `USDKRWV2W`, `AUDUSDV2W`, `USDCADV2W`, `USDCHFV2W` (`Curncy`).
  - Missing `25B` / `10R` / `10B` smile wings: `USDKRW25B1M/3M`, `USDJPY10R1M/10B1M`, `GBPUSD10R1M/10B1M`, `USDCNH10R1M/10B1M`, plus refreshing `25B1M/3M` from Oct 2026 to current.
  - Rates tails & short histories: `BPSWS2/3/7/30 Curncy`, `ADSW2/5/10 Curncy`, `JYSOA2/5/10 Curncy` (Jun→Nov 2026), `SDSOA2/5/10 Curncy` (Oct→Nov 2026).
- Fails gracefully with clear logging if Bloomberg is offline; never blocks engine execution.

---

## 3. Phase 1: Standalone Engine Architecture (`src/backtest/matrix/`)

```text
src/backtest/matrix/
├── __init__.py          # Public API: run_strategy_matrix, MatrixConfig, MatrixRunResult
├── types.py             # Dataclasses, enums, window specs, validation helpers
├── data_loader.py       # Single-batch UnifiedDAO loader, ticker alias map, variance interp
├── gk_pricer.py         # Vectorized Garman-Kohlhagen pricer + Malz/quadratic-delta smile
├── signal_regime.py     # Zero-lookahead signals & 3-state HMM vol regime tagging
├── fx_spot_runner.py    # FX spot/carry/TSMOM/MR evaluator across 1W/2W/1M/3M
├── fx_option_runner.py  # Fixed & Floating strike FX options (unhedged & daily delta-hedged) + DNT
├── rates_fly_runner.py  # Duration-neutral & 50/50 rates slopes and butterflies + carry/roll
├── metrics_adapter.py   # Risk normalization (10% vol target) + native metrics + PSR/DSR
└── orchestrator.py      # Parallel/batch execution, disk cache (.dash_background_cache/matrix/)
```

### 3.1 Core Data Contracts (`types.py`)
- **`HorizonSpec`**: `{"1W": 5, "2W": 10, "1M": 21, "3M": 63}` trading days (calendar year fraction $T \in \{7/365, 14/365, 30/365, 91/365\}$ for option pricing).
- **`StrikeMode`**: `"fixed"` (default) | `"floating"`.
- **`MoneynessMode`**: `"delta"` (default: `ATM/35D/25D/15D/10D`) | `"pct_otm"` (`ATM/±1%/±2%/±3%`).
- **`HedgeMode`**: `"both"` (default) | `"unhedged"` | `"delta_hedged"`.
- **`FlyWeightMode`**: `"duration_neutral"` (default) | `"equal_50_50"`.
- **`EntryMode`**: `"unconditional"` (default) | `"signal"`.
- **`SamplingMode`**: `"non_overlapping"` (default) | `"overlapping"`.
- **`MatrixConfig`**: start_date, end_date, asset_classes, fx_pairs, rates_curves, windows, strike_mode, floating_roll_days (`1 | 5 | 10 | 21`), moneyness_mode, delta_grid, pct_otm_grid, hedge_mode, fly_weight_mode, entry_mode, signal_name, signal_threshold, sampling_mode, target_vol (`0.10`), spot_tc_bps (`2.0` G10 / `5.0` EM), option_tc_vol_pts (`0.15`), rates_tc_bps (`0.5`), include_dnt (`True`).
- **`StrategyWindowRow`**: Unified scoreboard record containing:
  - *Identity:* `row_id`, `asset_class`, `instrument`, `strategy`, `direction` (`Long`/`Short`/`Receive`/`Pay`), `moneyness`, `strike_mode`, `hedge_mode`, `window`, `entry_mode`, `sampling_mode`.
  - *Native Desk Performance:* `native_total_pnl`, `native_mean_trade_pnl`, `native_unit` (`%` | `% notional` | `bps`), `carry_theta_share_pct`.
  - *Risk-Normalized Performance (10% Ann. Target Vol):* `ann_return_pct`, `ann_vol_pct`, `sharpe`, `sortino`, `calmar`, `max_dd_pct`, `dsr` (Deflated Sharpe Ratio adjusted for number of trials $N_{\text{trials}}$).
  - *Trade Diagnostics:* `hit_rate_pct`, `payoff_ratio`, `n_trades`, `start_date`, `end_date`, `data_status`, `data_provenance`.
- **`StrategyDetail`**: Per-`row_id` drill-down bundle: daily equity series (native + vol-targeted), drawdown series, regime-sliced stats (`Low / Normal / Crisis`), and trade ledger DataFrame (`entry_date`, `expiry_date`, `entry_spot`, `expiry_spot`, `locked_strikes`, `entry_vol`, `entry_regime`, `gross_pnl`, `carry_theta_pnl`, `hedge_pnl`, `tc_cost`, `net_pnl`).

---

## 4. Quantitative Math & Strategy Mechanics

### 4.1 Vectorized Garman-Kohlhagen & Smile (`gk_pricer.py`)
- Standard FX Garman-Kohlhagen closed-form price, spot delta $\Delta_S = e^{-r_f T}\Phi(\pm d_1)$ (supporting spot and forward delta conventions consistent with `src/pricing/ql_opt.py`), gamma $\Gamma$, vega $\mathcal{V}$, theta $\Theta$.
- **Implied Rate Differential ($r_d, r_f$):** Derived from DAO forward points via $F = S + \text{pts}/\text{FWD\_SCALE}$ (using `FXForwardPricer.pip_scale`), with USD OIS (`USOSFR1`/`USGG3M` fallback) as anchor domestic/foreign rate so forward parity $F = S e^{(r_d - r_f)T}$ holds exactly on every date.
- **Smile Model:** Quadratic-delta Malz smile calibrated from historical `(ATM, 25R, 25B)`:
  $$\sigma(\Delta_c) = \sigma_{\text{ATM}} + 2\cdot\text{RR}_{25}\cdot(\Delta_c - 0.5) + 16\cdot\text{BF}_{25}\cdot(\Delta_c - 0.5)^2$$
  When `10R/10B` are present (e.g., `EURUSD 1M`), refine wings via piecewise-cubic interpolation across `(10P, 25P, ATM, 25C, 10C)` with a positivity floor $\sigma \ge 0.005$.
- **Strike Solving:** Solve $K$ from target delta $\Delta_{\text{target}}$ via vectorized Newton-Raphson / Brent (`<1e-6` parity verified against `ql_opt.solve_strike_for_delta`).
- **Mid-Trade Fixed-Strike MTM Repricing:** On intermediate day $t \in (t_0, T_{\text{exp}})$ with fixed strike $K$ and remaining $\tau_t > 0$, evaluate sticky-delta vol $\sigma(K, \tau_t)$ iteratively (2 fixed-point updates mapping fixed $K \to \Delta(S_t, K, \tau_t) \to \sigma(\Delta, \tau_t)$ using term-interpolated ATM/25R/25B at $\tau_t$).

### 4.2 FX Option Structures & Strike Modes (`fx_option_runner.py`)
- **Delta-Anchored Structures (Long & Short):**
  - `ATM Straddle (50D)` (Long/Short 50D Call + 50D Put)
  - `25D Strangle`, `10D Strangle` (+ optional `35D`, `15D`)
  - `25D Risk Reversal` (Long 25D Call / Short 25D Put, and reversed)
  - `25D Butterfly` (Long 1× 25D Strangle / Short 1× ATM Straddle, equal notional across all 4 legs matching Bloomberg `25B` convention)
  - `50D/25D Call Spread`, `50D/25D Put Spread`
  - `Single Call / Put` (`ATM`, `25D`, `10D`)
- **Fixed % OTM Mode:** Same structures with $K_C = F_{t_0}(1 + m)$, $K_P = F_{t_0}(1 - m)$ for $m \in \{0\%, 1\%, 2\%, 3\%\}$, plus **DNT Corridors** (`±1.0%, ±1.5%, ±2.0%, ±2.5%`) delegating directly to `DNTBarrierBacktester`.
- **Fixed Strike Lifecycle (Default):**
  1. At $t_0$: compute locked absolute strikes $K_i$ and initial premium $V(t_0)$ in `% of base notional`, deduct entry TC ($\sum_i |\mathcal{V}_i| \cdot \text{option\_tc\_vol\_pts}$).
  2. For each day $t \in (t_0, T_{\text{exp}})$: re-value contract at **unchanged** $K_i$ with $\tau_t$; daily unhedged MTM change $\Delta V_t = V_t - V_{t-1}$.
  3. If `delta_hedged`: daily hedge P&L $= -\Delta_{t-1}^{\text{net}} \cdot \frac{S_t - S_{t-1}}{S_{t_0}} + \text{hedge\_carry}_t - |\Delta_t^{\text{net}} - \Delta_{t-1}^{\text{net}}| \cdot \text{spot\_tc}$.
  4. At expiry $T_{\text{exp}}$: settle to exact intrinsic payoff $\frac{1}{S_{t_0}}\sum_i w_i \max(\phi_i (S_T - K_i), 0)$ (cash-settled in base % notional; zero expiry closing TC on vanilla exercise).
- **Floating Strike Lifecycle (`strike_mode == "floating"`):**
  - At every roll boundary $t_r = t_0 + k \cdot \text{roll\_days}$ (where `roll_days` $\in \{1, 5, 10, 21\}$ and `roll_days < H`): close existing legs at live MTM with remaining maturity $H - \text{roll\_days}$ (deducting closing TC), solve fresh strikes $K_i^{\text{new}}$ at $S_{t_r}$ and current smile, and enter fresh legs of constant maturity $H$ (paying opening TC). If `roll_days >= H`, floating mode collapses to standard fixed-strike hold-to-expiry.

### 4.3 FX Spot Strategies (`fx_spot_runner.py`)
- Strategies: `Long Spot+Carry`, `Short Spot+Carry`, `TSMOM (20D/60D)`, `Mean Reversion (20D Z)`, `Carry Direction`.
- Daily total return: $r_t = \text{pos}_{t-1} \cdot \left(\frac{S_t - S_{t-1}}{S_{t-1}} + \frac{r_{f,t-1} - r_{d,t-1}}{252}\right) - |\Delta \text{pos}_t|\cdot \text{spot\_tc}$.

### 4.4 Rates Slope & Curvature / Butterfly Strategies (`rates_fly_runner.py`)
- **Slopes:** `2s10s`, `5s30s`, `2s5s` (Steepener / Flattener).
- **Flies:** `2s5s10s`, `2s10s30s`, `5s10s30s`, `1s2s5s`, `3s5s7s` (Receive Belly / Pay Belly).
- **Weighting:**
  - `duration_neutral` (Default): modified durations $D_i = T_i / (1 + y_i/100)$ via `ButterflyEngine.compute_duration_weights` → $w_2 = (D_{\text{body}} - D_{w1})/(D_{w2} - D_{w1})$, $w_1 = 1 - w_2$; Fly yield $= y_{\text{body}} - (w_1 y_{w1} + w_2 y_{w2})$ in bps.
  - `equal_50_50`: $w_1 = w_2 = 0.5$; Fly yield $= y_{\text{body}} - 0.5(y_{w1} + y_{w2})$ (reported consistently on 1× body DV01 scale so 1 bp of fly move = 1 bp native P&L).
- **Native P&L (`bps`):** For a Receive Belly trade over $[t_0, t_0 + H]$:
  $$\text{PnL}_{\text{bps}} = -(y^{\text{fly}}_{t_0+H} - y^{\text{fly}}_{t_0}) + \text{CarryRoll}_{\text{bps}}(t_0 \to t_0+H) - \text{TC}_{\text{bps}}$$
  where Carry + Rolldown is computed by rolling each pillar down the observed spot yield curve by $\Delta T = H/252$ years (cubic/linear curve interpolation across available pillars, minus funding rate anchor `USOSFR1`/`USGG3M` when present, weighted by $(1, -w_1, -w_2)$).

### 4.5 Signals, HMM Vol Regime & Overlap Adjustment (`signal_regime.py`, `metrics_adapter.py`)
- **Zero-Lookahead Guarantee:** All signals (`TSMOM`, `Mean-Reversion Z`, `VRP = IV - 20D RV`, `Carry Z`, `25D RR Skew Z`, `Fly Z`) and **3-state HMM Vol Regimes** (`fit_gaussian_hmm` from `src/risk/cross_asset_vol.py` fit on expanding/causal rolling windows or pre-entry history) evaluated at $t_0$ strictly use data $\le t_0$.
- **Window Sampling:**
  - `non_overlapping` (default): disjoint trades $t_0, t_0+H, t_0+2H, \dots$ → clean independent trade P&Ls and continuous daily MTM series.
  - `overlapping`: daily-start staggered book (equal weight $1/H$ allocated to each active daily cohort — identical to an institutional constant-roll index!) so the portfolio daily MTM return series is naturally variance-calibrated without inflating Sharpe by $\sqrt{H}$.
- **Risk Normalization & DSR:** Daily MTM return series is scaled to `target_vol = 10%` annualized volatility for cross-asset `Ann. Return`, `Max DD`, `Calmar`; `Sharpe`, `Sortino`, and **Deflated Sharpe Ratio (DSR)** (from `src/backtest/validation.py`, setting `num_trials` = total rows evaluated in the matrix run) are scale-invariant and reported directly.

---

## 5. Phase 2: Shared UI Integration & Execution

### 5.1 Shared Component & Dual Mounting
- **`src/dash_app/components/strategy_matrix_panel.py`**: Single layout factory `render_strategy_matrix_panel()` + callback registration using `smx-*` component IDs.
- **Standalone Route (`/strategy-matrix`):** Thin wrapper `src/dash_app/tabs/strategy_matrix_tab.py` registered in `src/dash_app/router.py` (`TAB_MAP["/strategy-matrix"] = "strategy_matrix_tab"`) and sidebar navigation (`src/dash_app/layout.py`).
- **Backtest Sub-Tab (`/backtest`):** Add a new sub-tab `"Cross-Asset Matrix (1W–3M)"` inside `src/dash_app/tabs/backtest_tab.py` that renders `render_strategy_matrix_panel()` (lazy-mounted on tab activation so existing `/backtest` sub-tabs remain fast and untouched).

### 5.2 UI Layout & Interactive Flow
1. **Top Control Card:** Date range, Asset Classes (`FX Spot`, `FX Options`, `Rates`), Pair & Curve multi-selects, Horizons (`1W, 2W, 1M, 3M`), **Strike Mode** (`Fixed` / `Floating`) + **Roll Window** (`1D, 1W, 2W, 1M` enabled when Floating), **Moneyness** (`Delta` / `% OTM`), **Hedge** (`Both / Unhedged / Delta-Hedged`), **Fly Weights** (`Duration-Neutral / 50/50`), **Entry Mode** (`Unconditional / Signal` + indicator + threshold), **Sampling** (`Non-Overlapping / Overlapping`), **Transaction Costs**, and **Run Matrix** / **Cancel** buttons.
2. **Instant Regime & Filter Bar (Client/Memory-Fast, No Re-Run):** Filter loaded results by `Asset Class`, `Instrument`, `Window`, `Hedge`, `HMM Vol Regime Slice (All / Low / Normal / Crisis)`, and toggle between:
   - **Unified Ranked Table** (native P&L + unit alongside 10%-vol normalized Sharpe / Sortino / MaxDD / DSR / Hit Rate / Payoff Ratio / Provenance).
   - **Horizontal Horizon Pivot Heatmap** (`1W | 2W | 1M | 3M` Sharpe or Native Return side-by-side per strategy).
3. **Row-Click Drill-Down Panel:** Clicking any strategy row displays:
   - Cumulative P&L & Drawdown chart (toggleable Native vs. 10%-Vol Normalized).
   - Performance by HMM Vol Regime bar chart (`Low / Normal / Crisis`).
   - `1W vs 2W vs 1M vs 3M` horizon comparison bar chart for that exact strategy.
   - Trade Ledger table (with locked entry strikes $K$, expiry spot, entry vol, regime, gross/carry/hedge/TC/net P&L) + **Export CSV** & **Export HTML5 Tearsheet** (`export_html_tearsheet`).
4. **Background Execution & Cold-Start Cache:** Heavy runs execute asynchronously via `TaskManager` (`multiprocessing.Process` with kill button and progress polling). Default starter-pack results are cached to `.dash_background_cache/matrix/default_snapshot.json` so both `/strategy-matrix` and `/backtest` render populated tables & charts on cold start without blocking WSGI.

---

## 6. Error Handling & Testing / Verification Plan

### 6.1 Error Handling
- Missing DAO series or empty date windows produce `DataStatus.UNAVAILABLE` row flags + non-blocking yellow `dbc.Alert` banner listing affected tickers (never 500 crashes, never synthetic random walks).
- Division-by-zero guards on zero volatility, zero variance, zero loss trades (`payoff_ratio = None`), and $\tau \le 0$ option expiry boundaries.

### 6.2 Verification Suite (TDD)
- **`tests/backtest/matrix/test_gk_pricer.py`**: Exact price & delta parity (`<1e-6`) against `src/pricing/ql_opt.py` across ATM, 25D, 10D, call/put, positive & negative carry.
- **`tests/backtest/matrix/test_fx_option_runner.py`**:
  - Fixed-strike invariance test: verify $K$ locked at $t_0$ never changes across intermediate days and expiry P&L equals exact intrinsic payoff minus entry premium & TC.
  - Floating-strike roll test: verify strike re-centers at every `roll_days` boundary and deducts round-trip TC.
  - Delta-hedge P&L conservation test (ATM straddle on zero-vol-change path recovers realized vs implied gamma-theta identity).
- **`tests/backtest/matrix/test_fx_spot_and_rates_runner.py`**: Spot+carry arithmetic, duration-neutral vs 50/50 fly weights against `ButterflyEngine`, carry+rolldown sign/magnitude sanity.
- **`tests/backtest/matrix/test_signal_regime_and_orchestrator.py`**: Zero-lookahead assertion (mutating data after $t_0$ does not change entry decision at $t_0$), DSR trial-count scaling, overlapping vs non-overlapping consistency, Zero-Mock `DataStatus.UNAVAILABLE` test.
- **`tests/e2e/test_strategy_matrix_ui.py`**: Playwright UAT covering cold-start load on `/strategy-matrix` and `/backtest`, running a sweep, toggling Fixed vs Floating strike, toggling Regime slice & Horizontal Pivot, clicking a row for drill-down, and confirming 0 console errors / 0 NaNs.
