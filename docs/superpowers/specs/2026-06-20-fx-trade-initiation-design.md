# Pikachu FX Trade Initiation & Backtesting Engine

## 1. Overview
A unified engine for portfolio managers to backtest systematic FX trade ideas, filter them using risk/reward and volatility overlays, track sub-optimal signals via paper-trading, and initiate live trades directly from the dashboard.

## 2. Architecture & Pricing Engine

### 2.1 QuantLib Backtesting Engine
- **Methodology**: Hybrid QuantLib + Cached Discount Factors.
- **Curve Construction**: Bootstraps exact zero/discount curves from the `ir_curves` table and forward point curves from `fx_forwards` at startup.
- **Contract Aging**: When backtesting a scheduled roll (e.g. Hold 30 days), the contract's fixed settlement date $T$ is tracked. On each subsequent day $t_1$, the exact remaining days $D = T - t_1$ is interpolated from the cached curves to compute daily mark-to-market.
- **PnL Decomposition**: Separates daily PnL into **Carry & Slide** (time decay) and **Market Move** (spot/curve shifts).

### 2.2 Volatility-Adjusted Carry (Carry/Vol)
- Replaces absolute carry with a risk-adjusted ratio: `Carry (bps) / Volatility`.
- **Volatility Sourcing**: Uses 1M Implied Volatility from `vol_surfaces` (primary) or a 60-day realized spot volatility (fallback).
- **Net Carry Filter**: Deducts the 25-delta put skew premium from the gross carry. Trades are blocked if `Net Carry < 0`.
- **Exit Trigger**: If the rolling z-score of the Carry/Vol ratio drops below -1.5, the system forces an automated exit due to spiking volatility.

## 3. Macro Portfolio Classification
All signals in Pikachu are grouped into 6 macro themes to allow PMs to filter and balance allocations:
1. **Carry & Value**: Yield-driven (`carry`, `basis_swap_arb`)
2. **Trend & Momentum**: Trend-following (`momentum`, `mtf_momentum`)
3. **Mean Reversion & Exhaustion**: Contrarian technicals (`rsi`, `zscore`, `demark`)
4. **Regime Shifts & Policy**: Structural turning points (`vol_regime`, `macro_regime_trend`, `cb_nlp_divergence`)
5. **Crowdedness & Flow**: Sentiment extremes (`positioning`)
6. **Structural & Seasonal**: Temporal anomalies (`seasonality`)

## 4. Signal Logging & Data Model

### 4.1 `fx_signal_log`
Logs every generated signal, including sub-optimal ones, for out-of-sample forward tracking.
- `signal_id` (PK), `timestamp`, `pair`, `direction`, `strategy`, `confidence`
- `entry_price`, `target_price`, `stop_price`, `rationale`
- `is_optimal` (Boolean) - True if confidence >= 0.60 and passes risk filters
- `forward_pips_pnl` - Ex-post tracked PnL

### 4.2 `fx_active_trades`
Tracks live trades initiated by the PM from the dashboard.
- `trade_id` (PK), `signal_id` (FK), `pair`, `direction`
- `entry_date`, `expiry_date`, `entry_rate`, `current_mtm_pips`
- `status` (active/closed), `realised_pnl_pips`

## 5. UI / Dashboard (Streamlit)

### 5.1 Global Controls
- Overrides for Universe (G10 vs EM), Roll Model (Scheduled vs Daily), and Backtest Horizon. Includes a "Run On-Demand Scan" trigger.

### 5.2 Recommended Trades Tab
- Displays only `is_optimal = True` signals.
- Includes historical Sharpe, Net Carry, and a pre-computed **Risk-Parity Sizing** (based on inverse volatility).
- **Action**: An "Initiate" button that opens a trade ticket overlay to push the signal to `fx_active_trades`.

### 5.3 Signal Log / Paper Trading Tab
- Displays all signals (`is_optimal` True and False).
- Live MTM forward PnL (pips) column to audit the system's filtering quality out-of-sample.

## 6. Sizing & Risk Controls
- **200d MA Trend Filter**: Long carry trades are blocked if spot is below the 200d MA (no catching falling knives).
- **Funding Stress Exit**: Exits all carry trades if global swap spreads (e.g. OIS-Libor) exceed the 90th percentile.
- **Risk Parity Allocation**: Dynamic USD capital sizing based on the inverse volatility of the asset, ensuring ZAR and SGD contribute equal risk.
