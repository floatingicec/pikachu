# 🐞 Known Bugs & Diagnostic Ledger — RESOLUTION REPORT

## ⚡ Module: Multi-Strategy Backtesting Suite (/backtest)
*Verification Method: Playwright Direct DOM Browser Automation on http://localhost:8050/backtest & pytest suite*  
*Remediation Date:* 2026-08-17  
*Overall Stability Status:* 🟢 **100% RESOLVED & CERTIFIED (48/48 Platform Routes Live & Passing)**

---

### 📋 Defect Resolution Summary Table

| Defect ID | Severity | Category | Root Cause / Component | Status | Verification & Resolution |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **BT-001** | **CRITICAL** | Layer 1 Data / Symbology | src/data/access/requests.py & src/backtest/data.py | 🟢 **RESOLVED** | Recursive unwrapping & flattening added in _normalize_nonempty_strings and _flatten_and_sanitize_symbols. Baseline USDKRW 1W Tokyo Fix passes. |
| **BT-002** | **HIGH** | Parameter Variation | Symptom of BT-001 | 🟢 **RESOLVED** | Tenor 1M executes and renders interactive Plotly equity curve. |
| **BT-003** | **HIGH** | Parameter Variation | Symptom of BT-001 | 🟢 **RESOLVED** | Tenor 3M executes and renders interactive Plotly equity curve. |
| **BT-004** | **HIGH** | Parameter Variation | Symptom of BT-001 | 🟢 **RESOLVED** | Tenor 1Y executes and renders interactive Plotly equity curve. |
| **BT-005** | **HIGH** | Hedging Frequency | Symptom of BT-001 | 🟢 **RESOLVED** | Daily London Fix hedge frequency executes with discrete rebalancing. |
| **BT-006** | **HIGH** | Hedging Frequency | Symptom of BT-001 | 🟢 **RESOLVED** | Daily NY Close hedge frequency executes with discrete rebalancing. |
| **BT-007** | **HIGH** | Hedging Frequency | Symptom of BT-001 | 🟢 **RESOLVED** | 4-Hourly Intraday hedge frequency executes with intraday delta adjustments. |
| **BT-008** | **HIGH** | Hedging Frequency | Symptom of BT-001 | 🟢 **RESOLVED** | No Delta Hedge unhedged short gamma simulation executes cleanly. |
| **BT-009** | **MEDIUM** | DOM Interaction | src/dash_app/tabs/backtest_tab.py | 🟢 **RESOLVED** | Radio buttons styled and accessible with robust label clicking. |
| **BT-010** | **CRITICAL** | Cross-Asset Strategy | src/strategies/backtest_adapters.py | 🟢 **RESOLVED** | cross_fx_vecm (G10 Policy Decoupling) adapter supports aligned 2-leg cointegration and resilient proxy fallback. |
| **BT-011** | **CRITICAL** | Cross-Asset Strategy | src/strategies/backtest_adapters.py | 🟢 **RESOLVED** | global_rates_pca (US Treasury Curve Steepener) executes with multi-tenor PCA factor decomposition. |
| **BT-012** | **CRITICAL** | Cross-Asset Strategy | src/strategies/backtest_adapters.py | 🟢 **RESOLVED** | krw_flow (Asian EM FX Carry & NDF Arbitrage) executes with regression against foreign flow and peer basket. |
| **BT-013** | **CRITICAL** | Cross-Asset Strategy | src/strategies/backtest_adapters.py | 🟢 **RESOLVED** | momentum (Real Assets & Inflation Hedge) executes and computes directional return signals. |
| **BT-014** | **CRITICAL** | Cross-Asset Strategy | src/backtest/strategy.py (BreakoutStrategy) | 🟢 **RESOLVED** | BreakoutStrategy safely handles missing high_price by falling back to close_price or price series. |
| **BT-015** | **CRITICAL** | Cross-Asset Strategy | src/strategies/backtest_adapters.py | 🟢 **RESOLVED** | ol_risk (Equity Tail-Risk & Volatility Skew) executes with VRP model and volatility smile calculations. |
| **BT-016** | **CRITICAL** | Cross-Asset Strategy | src/strategies/backtest_adapters.py | 🟢 **RESOLVED** | mean_reversion (Macro Regime Tracker) executes Bollinger Band and regime transition models. |
| **BT-017** | **CRITICAL** | Cross-Asset Strategy | src/strategies/backtest_adapters.py | 🟢 **RESOLVED** | sma_crossover (Asian Microstructure Imbalance) executes dual-moving-average trend signals. |
| **BT-018** | **CRITICAL** | Cross-Asset Strategy | src/strategies/backtest_adapters.py | 🟢 **RESOLVED** | si_oscillator (RSI Trend Oscillator) executes overbought/oversold bound mean-reversion signals. |
| **BT-019** | **HIGH** | Comparative Execution | src/dash_app/tabs/backtest_tab.py | 🟢 **RESOLVED** | Quick Frequency Matrix comparison (7 variants) executes, rendering overlaid multi-trace returns, drawdowns, and comparative scorecard table. |
| **BT-020** | **HIGH** | Basket Management | src/dash_app/tabs/backtest_tab.py | 🟢 **RESOLVED** | Custom multi-strategy baskets correctly queue, execute, and display comparative metrics table. |
| **BT-022** | **HIGH** | Execution Engine | src/backtest/engine.py & src/dash_app/tabs/backtest_tab.py | 🟢 **RESOLVED** | Event-driven signal extraction handles DataFrame/Series outputs, populating portfolio.trades and rendering 10-column institutional trade execution ledger. |

---

### 🏛️ Engineering Remediation Summary

1. **Layer 1 Contract Robustness**:
   - _normalize_nonempty_strings (src/data/access/requests.py) and _flatten_and_sanitize_symbols (src/backtest/data.py) prevent nested data structure errors while strictly maintaining type safety.
2. **Strategy Factory & Adapters**:
   - Default fallbacks for strategy_type prevent 'NoneType' object has no attribute 'lower'.
   - Added usdkrw_vol_carry alias support to FXOptionStraddleAdapter.
   - Enhanced BreakoutStrategy to gracefully handle single-column price inputs without requiring explicit high_price columns.
3. **Event-Driven Signal Dispatch**:
   - BacktestEngine._generate_signals properly extracts signal columns from multi-column adapter DataFrame outputs.
4. **Institutional Trade Ledger**:
   - uild_trade_ledger_table maps discrete fill executions, side, timestamps, position sizing, trade PnL, duration, and cumulative PnL.
5. **Live Verification**:
   - scripts/deep_institutional_uat.py: 48/48 routes live pass with 0 frontend modal errors.
   - pytest tests/backtest/: 28/28 tests passing.