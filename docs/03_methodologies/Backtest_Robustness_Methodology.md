# Backtest Robustness, Sensitivity & Block Bootstrapping Methodology

## 1. Purged & Embargoed Walk-Forward Cross-Validation
- **Module:** `src/backtest/validation.py` (`PurgedWalkForwardCV`), `src/backtest/optimization.py` (`PurgedWalkForwardAnalysis`, `run_walk_forward_backtest`).
- **Leakage Control:** Both expanding (`mode="walk_forward"` / `"expanding"`) and rolling fixed-window (`mode="rolling"`, configurable `train_window`) splits enforce strict causal separation:
  $$\max(\text{train}) + \text{purge\_gap} < \min(\text{test})$$
- **Adapter Integration & Outputs:** Candidates are instantiated via `create_strategy_with_adapters` with full forwarding of `symbol`, `mode` (`vectorized` / `event`), `roll_spec`, `commission_rate`, `slippage`, and `base_params`. Outputs include fold-level IS/OOS scorecards, stitched continuous OOS `returns` and `equity_curve`, IS-to-OOS Sharpe retention ratio, parameter stability (`stability_ratio`, `n_changes`), and Deflated Sharpe Ratio (DSR) penalized by total grid trials.

## 2. Parameter Sensitivity & Plateau Stability
- **Module:** `src/backtest/validation.py` (`analyze_parameter_sensitivity`, `compute_plateau_score`, `build_perturbation_grid`).
- **Sweep Execution:** Uses `VectorizedSweepEngine` (fast NumPy paths for `sma_crossover` and `momentum` when `roll_spec` is `none`) and general adapter-backed execution for all `/backtest` strategies across 1D or 2D user ranges or automatic `[-40%, -20%, 0%, +20%, +40%]` baseline neighborhoods.
- **Plateau Stability Score:** Locates peak Sharpe `(iy, ix)` and evaluates its immediate Moore neighborhood (`max(|Δr|, |Δc|) = 1`):
  $$\text{Plateau Score} = \frac{1}{|N_{\text{valid}}|} \sum_{(r,c) \in N_{\text{valid}}} \mathbf{1}\{S_{r,c} \ge 0.75\, S_{\max} \;\wedge\; S_{r,c} > 0\}$$
  - `>= 0.50`: `ROBUST_PLATEAU`
  - `0.25 – 0.50`: `MODERATE_STABILITY`
  - `< 0.25`: `OVERFIT_SPIKE` (`overfit_spike_warning=True`)
- **Multiple-Testing Gates:** Also computes Bailey & Lopez de Prado DSR (`deflated_sharpe_ratio`) and CSCV Probability of Backtest Overfitting (`probability_of_backtest_overfitting`) across the full trial return matrix.

## 3. Statistical Block Bootstrapping
- **Module:** `src/backtest/validation.py` (`bootstrap_performance_ci`), `src/backtest/metrics.py` (`PerformanceMetrics.compute_bootstrap_ci`).
- **Methods:**
  - `stationary` (Politis & Romano 1994): random geometric block lengths with restart probability $p = 1/b$ to preserve stationarity, autocorrelation, and volatility clustering.
  - `circular_block` (Politis & Romano 1992): fixed circularly wrapped blocks of length $b$.
  - `iid`: i.i.d. daily resampling baseline for autocorrelation impact comparison.
  - When `block_size=None`, $b = \min(\max(5, \lfloor T^{1/3} \rceil), \max(5, \lfloor T/4 \rfloor))$.
- **Outputs & Zero-Mock Contract:** Only resamples genuine realized strategy returns (minimum 20 observations and non-zero variance; otherwise returns `data_status="UNAVAILABLE"`). Produces empirical mean, median, 5th/95th percentiles, 95% confidence intervals for Annualized Sharpe, Sortino Ratio, Annualized Return, and Max Drawdown, plus empirical $P(\text{Sharpe}_{\text{boot}} \le 0)$ and $P(\text{Total Return}_{\text{boot}} < 0)$.

## 4. `/backtest` Dash UI Integration
- **Files:** `src/dash_app/components/backtest_robustness_panel.py`, `src/dash_app/tabs/backtest_tab.py`.
- Adds a third tab (`bt-tab-robustness`: `"Walk-Forward, Sensitivity & Bootstrap"`) inside `bt-main-tabs` wired to left-rail symbol/strategy/date/cost/roll controls (`BacktestData.load_from_sql` + `AccessPolicy.BACKTEST`), session-scoped `dcc.Store(storage_type="session")`, `prevent_initial_call=True` on every callback, compact Bootstrap CI metrics in `build_institutional_validation_card`, and Bootstrap CI reporting in `export_html_tearsheet`.
