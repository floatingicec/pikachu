# Backtesting & Robustness Validation Methodology

This document defines the canonical backtesting validation methodologies for the Pikachu platform. Rather than relying on a single historical path, strategies promoted through `/backtest` and `src/backtest/` are evaluated across five complementary validation pillars plus multiple-testing selection-bias controls, under strict **Zero-Mock** (`DataStatus.UNAVAILABLE` on insufficient canonical market history) and point-in-time (`AccessPolicy.BACKTEST`) governance.

## Summary & Implementation Status Matrix

| # | Methodology | Primary Anti-Overfitting Goal | Status | Canonical Modules / Routes |
| :--- | :--- | :--- | :--- | :--- |
| **1** | **Resampling and Bootstrapping** | Build alternative test worlds from historical returns/data to cut down single-path overfitting | **Implemented** (return-level block & IID bootstrap); *input-series path resampling planned* | `src/backtest/validation.py` (`bootstrap_performance_ci`), `src/backtest/metrics.py` (`compute_bootstrap_ci`), `/backtest` (`bt-tab-robustness`) |
| **2** | **Purged and Embargoed k-Fold Cross-Validation** | Test across $k$ historical segments without label-overlap or serial-correlation leakage | **Implemented** (core `kfold` splitter, causal expanding/rolling WF CV & CSCV PBO); *`kfold` runner/UI wiring planned* | `src/backtest/validation.py` (`PurgedWalkForwardCV`, `probability_of_backtest_overfitting`), `src/backtest/optimization.py` (`PurgedWalkForwardAnalysis`, `run_walk_forward_backtest`), `/backtest` |
| **3** | **Multiple Randomized Backtests** | Repeatedly test walk-forward slices across randomized asset subsets and contiguous time windows while preserving time order | **Planned** (specification defined below; backlog tracked in `TODO.md` / `ROADMAP.md`) | Target: `src/backtest/validation.py` / `src/backtest/optimization.py`, `/backtest` |
| **4** | **Historical Scenario and Stress Testing** | Isolate adverse/distinct regimes (recessions, high inflation, flash crashes, slippage/spread spikes) instead of averaging across history | **Partially Implemented** (portfolio stress engines + causal HMM regime slicing); *`/backtest` regime-window replay & cost-shock sweep planned* | `src/risk/scenario_engine.py`, `src/risk/nonlinear_stress_engine.py`, `/scenario`, `src/backtest/matrix/signal_regime.py`, `src/backtest/matrix/metrics_adapter.py` (`slice_detail_by_regime`) |
| **5** | **Parameter Sensitivity (Neighborhood) Testing** | Verify performance sits on a broad, smooth parameter plateau rather than a fragile isolated spike | **Implemented** (1D/2D sweeps + Moore-neighbor Plateau Stability Score) | `src/backtest/validation.py` (`analyze_parameter_sensitivity`, `compute_plateau_score`, `build_perturbation_grid`, `VectorizedSweepEngine`), `/backtest` (`bt-tab-robustness`) |

---

## 1. Resampling and Bootstrapping
- **Concept:** Draws samples (with replacement, or in contiguous blocks to preserve local temporal dependence, autocorrelation, and volatility clustering) from historical returns or market data to build alternative test worlds and cut down on single-path overfitting. Compared with path-dependent single-pass walk-forward tests, resampling methods such as bootstrapping and cross-validation generate multiple data paths to assess performance dispersion and tail risk ([[1]](#ref-1), [[2]](#ref-2), [[3]](#ref-3)).
- **Current Implementation:** `src/backtest/validation.py` (`bootstrap_performance_ci`), `src/backtest/metrics.py` (`PerformanceMetrics.compute_bootstrap_ci`).
- **Supported Resampling Schemes:**
  - `stationary` (Politis & Romano 1994): random geometric block lengths with restart probability $p = 1/b$ to preserve stationarity, autocorrelation, and volatility clustering.
  - `circular_block` (Politis & Romano 1992): fixed circularly wrapped blocks of length $b$.
  - `iid`: i.i.d. daily resampling baseline for measuring autocorrelation impact against block schemes.
  - When `block_size=None`, automatic block length $b = \min(\max(5, \lfloor T^{1/3} \rceil), \max(5, \lfloor T/4 \rfloor))$.
- **Outputs & Zero-Mock Contract:** Resamples genuine realized strategy returns only (minimum 20 observations and non-zero variance; otherwise returns `data_status="UNAVAILABLE"`). Produces empirical mean, median, 5th/95th percentiles, and confidence intervals (default 95%) for Annualized Sharpe, Sortino Ratio, Annualized Return, and Max Drawdown, plus empirical $P(\text{Sharpe}_{\text{boot}} \le 0)$ and $P(\text{Total Return}_{\text{boot}} < 0)$.
- **Planned Extension:** Pre-signal **input market-series block bootstrapping** (re-running strategy signal generation over resampled historical return blocks of underlying instruments) while maintaining strict Zero-Mock provenance tagging (explicitly labeled as resampled canonical history, never synthetic random noise).

## 2. Purged and Embargoed k-Fold Cross-Validation
- **Concept:** Splits historical data into $k$ folds to evaluate a strategy across multiple out-of-sample segments while inserting **purging** and **embargo** gaps around every test window so that overlapping forward labels, multi-bar signals, or serial correlation do not leak information between training and testing sets ([[2]](#ref-2), [[4]](#ref-4), [[7]](#ref-7)).
- **Current Implementation:**
  - **Core Splitter:** `src/backtest/validation.py` (`PurgedWalkForwardCV`) supports three leakage-controlled split modes:
    - `mode="kfold"` *(Purged & Embargoed k-Fold)*: partitions the sample into $k$ contiguous test folds and removes `[test_start - purge_gap, test_end + embargo_n]` (where $\text{embargo\_n} = \lceil T \cdot \text{embargo\_pct} \rceil$) from each fold's training set, retaining `[0, pre_stop)` $\cup$ `[post_start, T)`.
    - `mode="walk_forward"` / `"expanding"`: causal expanding walk-forward splits enforcing $\max(\text{train}) + \text{purge\_gap} < \min(\text{test})$.
    - `mode="rolling"`: fixed-length causal rolling training windows (`train_window`) ending strictly before `test_start - purge_gap`.
  - **Walk-Forward Optimizer:** `src/backtest/optimization.py` (`PurgedWalkForwardAnalysis`, `run_walk_forward_backtest`) instantiates candidates via `create_strategy_with_adapters` with full forwarding of `symbol`, `mode` (`vectorized` / `event`), `roll_spec`, `commission_rate`, `slippage`, and `base_params`. Outputs include fold-level IS/OOS scorecards, stitched continuous OOS `returns` and `equity_curve`, IS-to-OOS Sharpe retention ratio, parameter stability (`stability_ratio`, `n_changes`), and Deflated Sharpe Ratio (DSR) penalized by total grid trials.
  - **Companion Combinatorial CV:** `probability_of_backtest_overfitting` implements Combinatorially Symmetric Cross-Validation (CSCV) across $S$ equal subsamples (Bailey et al. 2017).
- **Planned Extension:** Wire `mode="kfold"` (handling pre-test and post-test disjoint training segments cleanly without stitching return jumps across the removed test block) directly into `PurgedWalkForwardAnalysis`, `run_walk_forward_backtest`, and the `/backtest` `bt-wf-mode` selector.

## 3. Multiple Randomized Backtests
- **Concept:** Executes walk-forward-style backtests repeatedly across **randomized subsets of assets** (drawn from the eligible canonical universe) and **randomized contiguous time windows**, strictly preserving chronological order inside every sampled window while testing many alternative slices of history ([[2]](#ref-2), [[4]](#ref-4)). Unlike single-window backtests, this quantifies robustness across both cross-sectional selection and calendar-regime timing without destroying intraday/interday autocorrelation.
- **Methodology Requirements & Reporting Contract:**
  - Every draw $m = 1, \dots, M$ selects (a) a deterministic seeded asset subset $U_m \subseteq U$ (with size $|U_m| \ge k_{\min}$) and (b) a contiguous historical time window $[t_{m,0}, t_{m,1}]$ of length $L_m \ge L_{\min}$ preserving strict chronological bar order.
  - Point-in-time universe and `AccessPolicy.BACKTEST` rules apply on every draw; windows with insufficient valid canonical observations return explicit exclusion counts rather than synthetic imputation.
  - Report the full cross-draw distribution (median, IQR, 5th/95th percentiles, worst slice, and fraction of positive-Sharpe draws) for OOS Sharpe, Sortino, annualized return, max drawdown, and turnover.
  - Apply deterministic RNG seeding (`seed`) so institutional audit reruns are reproducible.
- **Status:** **Planned.** No runner currently samples randomized asset subsets and contiguous time slices (`RandomSearch` in `src/backtest/optimization.py` performs randomized hyperparameter search only).

## 4. Historical Scenario and Stress Testing
- **Concept:** Isolates distinct or adverse market regimes—such as recessions, high-inflation stretches, flash crashes, liquidity squeezes, or sharp spikes in slippage and bid-ask spreads—to expose where a strategy breaks rather than masking tail vulnerabilities behind full-sample averages ([[3]](#ref-3), [[5]](#ref-5)).
- **Current Implementation:**
  - **Portfolio Scenario & Nonlinear Multi-Factor Stress Testing (`/scenario`):** `src/risk/scenario_engine.py` (`PREDEFINED_SCENARIOS`: China Hard Landing, Fed Panic Easing, Global Recession, FX Liquidity Crisis) and `src/risk/nonlinear_stress_engine.py` (`NonlinearStressEngine` with Cholesky-correlated empirical fat-tail sigma shocks, asset-class convexity corrections, blow-up detection `< -50%` of notional, and `TAIL_SCENARIOS`: `2008 GFC Analog`, `2020 COVID Crash`, `2022 Rate Shock`, `2013 Taper Tantrum`, `FX Liquidity Crisis`).
  - **Causal Volatility Regime Slicing (Strategy Matrix):** `src/backtest/matrix/signal_regime.py` and `src/backtest/matrix/metrics_adapter.py` (`slice_detail_by_regime`) partition backtest returns strictly causally (using observations $\le t$ only) across 3-state Gaussian HMM volatility regimes (`Low`, `Normal`, `Crisis`).
  - **Baseline Execution Friction:** `run_backtest` in `src/backtest/engine.py` accepts explicit `commission_rate` and `slippage` inputs.
- **Standard Stress Axes for Strategy Evaluation:**
  1. **Named Historical Macro/Crisis Windows:** Isolate realized strategy performance across canonical episodes covered by the dataset (e.g., GFC recession, 2013 Taper Tantrum, 2020 COVID crash, 2022 inflation & rate-hiking shock, flash-crash / FX liquidity squeezes).
  2. **Macro & Volatility Regime Conditioning:** Report conditional Sharpe, return, hit rate, and max drawdown separately in `Low`, `Normal`, and `Crisis` volatility regimes (and Fed policy lifecycle phases where applicable).
  3. **Execution Friction & Liquidity Stress:** Re-evaluate backtests under escalated slippage, commission, and bid-ask spread multipliers (e.g., $1\times, 2\times, 3\times, 5\times$ baseline costs) to locate the break-even cost threshold where edge turns negative.
- **Planned Extension:** Add a dedicated historical regime-window replay table and transaction-cost / slippage multiplier stress sweep inside `src/backtest/validation.py` and `/backtest` (`bt-tab-robustness`).

## 5. Parameter Sensitivity (Neighborhood) Testing
- **Concept:** Evaluates nearby parameter values around a chosen configuration (for example, testing moving-average windows or RSI lookback lengths around the baseline setting) to confirm that profitability sits on a broad, smooth **plateau** rather than a fragile, isolated **spike** ([[5]](#ref-5), [[6]](#ref-6)).
- **Current Implementation:** `src/backtest/validation.py` (`analyze_parameter_sensitivity`, `compute_plateau_score`, `build_perturbation_grid`, `VectorizedSweepEngine`).
- **Sweep Execution:** Uses `VectorizedSweepEngine` (fast NumPy paths for `sma_crossover` and `momentum` when `roll_spec` is `none`) and general adapter-backed execution for all `/backtest` strategies (e.g., `rsi_oscillator`, `mean_reversion`, `breakout`, `fx_opt_straddle`, `krw_flow`, `vol_risk`, `global_rates_pca`, `cross_fx_vecm`, `seasonality_calendar`) across 1D or 2D user ranges or automatic `[-40%, -20%, 0%, +20%, +40%]` baseline perturbation neighborhoods.
- **Plateau Stability Score:** Locates peak Sharpe `(iy, ix)` and evaluates its immediate Moore neighborhood (`max(|Δr|, |Δc|) = 1`):
  $$\text{Plateau Score} = \frac{1}{|N_{\text{valid}}|} \sum_{(r,c) \in N_{\text{valid}}} \mathbf{1}\{S_{r,c} \ge 0.75\, S_{\max} \;\wedge\; S_{r,c} > 0\}$$
  - `>= 0.50`: `ROBUST_PLATEAU`
  - `0.25 – 0.50`: `MODERATE_STABILITY`
  - `< 0.25`: `OVERFIT_SPIKE` (`overfit_spike_warning=True`)

---

## 6. Multiple-Testing & Selection-Bias Controls
Across parameter sweeps, walk-forward grids, and cross-asset strategy matrices, Pikachu pairs the five validation methodologies above with formal selection-bias metrics in `src/backtest/validation.py`:
- **Probabilistic Sharpe Ratio (`probabilistic_sharpe_ratio`):** Non-normal standard error adjusting for sample skewness and excess kurtosis (Bailey & Lopez de Prado 2014).
- **Deflated Sharpe Ratio (`deflated_sharpe_ratio`):** Penalizes the observed Sharpe ratio by the expected maximum Sharpe across `n_trials` using the Euler-Mascheroni False Strategy Theorem (`>= 0.95` `PASS`, `0.50 – 0.95` `CAUTION`, `< 0.50` `FAIL`).
- **Probability of Backtest Overfitting (`probability_of_backtest_overfitting`):** Exact CSCV OOS rank-logit probability (`< 0.25` `PASS`, `0.25 – 0.50` `CAUTION`, `>= 0.50` `FAIL`; Bailey et al. 2017).

## 7. `/backtest` Dash UI Integration & Zero-Mock Contract
- **Files:** `src/dash_app/components/backtest_robustness_panel.py`, `src/dash_app/tabs/backtest_tab.py`.
- Mounts a dedicated robustness tab (`bt-tab-robustness`: `"Walk-Forward, Sensitivity & Bootstrap"`) inside `bt-main-tabs` wired to left-rail symbol/strategy/date/cost/roll controls (`BacktestData.load_from_sql` + `AccessPolicy.BACKTEST`), session-scoped `dcc.Store(storage_type="session")`, `prevent_initial_call=True` on every callback, compact Bootstrap CI metrics in `build_institutional_validation_card`, and Bootstrap CI reporting in `export_html_tearsheet`.
- Every validation runner must return explicit `data_status="UNAVAILABLE"` (never synthesized prices or mock return series) when canonical market observations are missing, too short, or zero-variance.

---

## 8. References
1. <a id="ref-1"></a>r/quant discussion — *The three types of backtesting*: https://www.reddit.com/r/quant/comments/1ga8k9u/the_three_types_of_backtesting/
2. <a id="ref-2"></a>Palomar, D. P. — *Portfolio Optimization: Theory and Application*, §8.4 *Backtesting Market Data*: https://portfoliooptimizationbook.com/book/8.4-backtesting-market-data.html
3. <a id="ref-3"></a>CFA Institute (2026) — *Backtesting and Simulation* (Refresher Reading): https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/backtesting-and-simulation
4. <a id="ref-4"></a>Palomar, D. P. — HKUST MAFS5310 Lecture Slides, *Backtesting*: https://palomar.home.ece.ust.hk/MAFS5310_lectures/slides_backtesting.pdf
5. <a id="ref-5"></a>Coding Nexus (Medium) — *4 Backtesting Techniques I Used to Find 10+ Profitable Trading Algorithms*: https://medium.com/coding-nexus/4-backtesting-techniques-i-used-to-find-10-profitable-trading-algorithms-e305a80a5ce4
6. <a id="ref-6"></a>Parameter sensitivity & neighborhood robustness walkthrough (YouTube): https://www.youtube.com/watch?v=W722Ca8tS7g&t=64
7. <a id="ref-7"></a>Lopez de Prado, M. (2018) — *Advances in Financial Machine Learning*, Ch. 7 (*Cross-Validation in Finance*).
8. <a id="ref-8"></a>Bailey, D. H. & Lopez de Prado, M. (2014) — *The Deflated Sharpe Ratio*; Bailey, D. H. et al. (2017) — *The Probability of Backtest Overfitting*.
9. <a id="ref-9"></a>Politis, D. N. & Romano, J. P. (1992) — *A Circular Block-Resampling Procedure for Stationary Data*; Politis, D. N. & Romano, J. P. (1994) — *The Stationary Bootstrap*.
