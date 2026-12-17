# Pikachu Methodology - Institutional Analytics V2.0.2

## 1. Institutional Audit Gates
All pricing and risk modules must pass the following four mandatory gates:
- **Mathematical Precision**: Models must utilize industry-standard derivations (Black-76, SABR, Key-Rate Sensitivity).
- **Economic Utility**: All risk outputs must inform actionable trading/risk management decisions; synthetic data or static fallbacks are strictly prohibited.
- **Parametric Robustness**: Engines must handle edge-case market inputs (e.g., negative rates, liquidity gaps) deterministically.
- **Financial Sanity**: Models must pass parity and boundary-condition checks (e.g., put-call parity).

## 2. Mathematical Standards & Academic References
To ensure theoretical rigor, all pricing modules must align with the following standard literature:
| Engine Component | Academic Standard | Requirement |
| :--- | :--- | :--- |
| **Futures Option** | Black (1976) | Black-76 Log-normal pricing. |
| **IR Curves** | Reitano (1991) | Key-Rate DV01 sensitivity. |
| **Vol Surface** | Hagan et al. (2002) | SABR model for smile/skew interpolation. |
| **Low-Rate Regime** | Bachelier (1900) | Bachelier/Normal model support for negative rates. |

## 3. Data Integrity & "Transparency of Failure"
- **Zero Synthetic Data Mandate**: No "ghost" pricing (e.g., static `curve_overrides.json`).
- **Standardized Response Contract**: Every valuation engine must return a `ValuationResult` object adhering to the standardized interface (see `docs/specs/ValuationResult_Interface.md`).
- **Circuit-Breaker Pattern**:
    - **Freshness**: Any asset exceeding 24h freshness threshold MUST return `DataStatus.STALE`.
    - **Failure Propagation**: Pricing engines must return `DataStatus.UNAVAILABLE` instead of throwing unmanaged exceptions.
- **Audit Logging**: Mandatory `loguru` middleware for all non-OK state transitions to ensure traceable error provenance.

## 4. Standard Backtesting Methodologies
All strategy and signal backtests must align with the five canonical validation pillars defined in [`docs/03_methodologies/Backtest_Robustness_Methodology.md`](03_methodologies/Backtest_Robustness_Methodology.md):
1. **Resampling and Bootstrapping**: Sampling with replacement or in blocks (stationary, circular-block, IID) over historical returns/data to construct alternative test paths and curb single-path overfitting.
2. **Purged and Embargoed k-Fold Cross-Validation**: Multi-segment $k$-fold and causal walk-forward splits with purging and embargo gaps around test windows to prevent overlapping-label and serial-correlation leakage (paired with CSCV PBO).
3. **Multiple Randomized Backtests**: Repeated walk-forward-style evaluations across randomized subsets of assets and contiguous time windows, preserving chronological order across alternative slices of history *(specification defined; runner planned)*.
4. **Historical Scenario and Stress Testing**: Isolating adverse or distinct market regimes (recessions, high-inflation stretches, flash crashes, liquidity squeezes, and slippage/spread spikes) instead of relying solely on full-sample averages.
5. **Parameter Sensitivity (Neighborhood) Testing**: Perturbing nearby parameter values (e.g., moving-average windows, RSI lengths) around the chosen baseline to verify returns sit on a broad, smooth plateau rather than a fragile spike.
