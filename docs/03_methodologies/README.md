# Methodologies Reference

This directory contains key institutional research and methodology documents that drive the quantitative models and strategies within the project. 

## Macro & Regimes
*   [BNP_MarFA Macro.md](BNP_MarFA%20Macro.md) - Methodology for BNP Paribas's Macro Regime Identification (underpins Macro Monitor).
*   [BNP_MarFA Macro.pdf](BNP_MarFA%20Macro.pdf) - Original source PDF for the BNP Macro methodology.
*   [NFP_Nowcasting_Methodology.md](NFP_Nowcasting_Methodology.md) - Point-in-time US Nonfarm Payrolls nowcasting, dual-track ElasticNet/DFM/sectoral calibration, Beveridge curve inflation bridge, and direct MSE-loss CSCV validation (`/nfp-nowcast`).
*   **Orthogonal Howard Marks Cycle Map (`src/data/cycle_map_inputs.py`, `src/analytics/engines/macro_monitor_engine.py`)**: 5-axis macro cycle gauge (`Policy`, `Credit`, `Liquidity`, `Business`, `Valuation`) built on 69 daily-aligned orthogonal inputs separating equity price shocks from macro/credit/liquidity dimensions.
*   **Unified PIT Macro Lead-Lag & Signal Factory (`src/analytics/lead_lag/macro_panel.py`, `signal_factory.py`)**: Systematic two-stage `All → Target` screening across `498` PIT-aligned indicators (Newey-West HAC, bidirectional Granger, BH-FDR, expanding OOS $R^2$) converted into causal OOS composite signals.

## Systematic Trend & Momentum
*   [UBS_CTA.md](UBS_CTA.md) - Replicates the UBS Q-Series CTA momentum model (CTAs: How $375 bln Influences Global Assets) across 22 assets / 5 asset classes with Baz et al. (2015) random-walk spread scaling, seeded Monte Carlo 2W expected signals, exact additive Signal vs. Vol flow decomposition, and SPX crisis-alpha regime analytics (`src/risk/cta_momentum_engine.py`).
*   **Multi-Dealer CTA Consensus & Reversal Risk Radar (`src/risk/cta_multi_dealer_engine.py`)**: Aggregates UBS Q-Series EWMA, Barclays/SocGen-style Donchian/SMA breakout with exact flip trigger levels, BofA/GS vol-adjusted TSMOM, live CFTC COT crowding, and RAG dealer commentary extracts into a `0–100` composite reversal risk score.
*   [DB_QC_TSM_MR.md](DB_QC_TSM_MR.md) - Deutsche Bank strategy note on Time Series Momentum (TSM) and Mean Reversion.

## Statistical Arbitrage & Factors
*   **Multi-Asset Factor & Carry Basket Lab (`src/data/fx_tot_loader.py`, `src/data/factor_panel_adapters.py`, `src/analytics/engines/factor_basket_lab.py`)**: Cross-sectional ranked baskets across `FX` (18-CCY Citi Terms of Trade `CTOT*` + Δ-Rate-Diff `(n, m)` sweeps), `Rates`, `Equities`, `Commodities`, and `Credit / Cross-Asset`, comparing `7×5` signal aggregation × position sizing schemes and 4-regime P&L cycle diagnostics.
*   [Backtest_Robustness_Methodology.md](Backtest_Robustness_Methodology.md) - Purged expanding/rolling walk-forward CV, 1D/2D parameter sensitivity plateau scoring (DSR & CSCV PBO), and Politis-Romano block bootstrapping (`/backtest`).
*   [DB_QC_meanreversion.md](DB_QC_meanreversion.md) - Deutsche Bank methodology covering mean reversion strategies and market impact models.
*   [DB_QC_Factors_Monitor.md](DB_QC_Factors_Monitor.md) - Deutsche Bank guide on tracking quantitative factors and cross-asset factor monitoring.
*   [DB_QC_tail_hedging.md](DB_QC_tail_hedging.md) - Deutsche Bank methodology on systematic tail hedging strategies.
*   [DB_QC_tail_hedging_presentation.md](DB_QC_tail_hedging_presentation.md) - Presentation accompanying the tail hedging research.
*   [DB_QC_fundamentals_finance.md](DB_QC_fundamentals_finance.md) - Fundamentals and Financials methodologies.

## Derivatives Pricing & Volatility
*   [FX_Vol_Surface_and_Vanna_Volga_Pricing.md](FX_Vol_Surface_and_Vanna_Volga_Pricing.md) - FX volatility surface modeling and Gatheral (2004) SVI no-arbitrage boundary conditions ($b \ge 0$, slope wing bounds, and no-butterfly arbitrage).
*   **Rates Relative Value & Swap Pricing**: QuantLib duration-weighted butterfly spreads ($w_{\text{wing}} = D_{\text{body}} / (2 D_{\text{wing}})$) and ISDA semi-annual discounted annuity swap DV01 pricing ($A = \sum \frac{0.5}{(1 + y/2)^i}$).
*   **Portfolio Euler Risk Allocation**: Euler marginal VaR decomposition enforcing positive semi-definiteness on covariance and non-negative Marginal Risk Contributions (MRC).

## Special Topics
*   [BNP_Gold_Bubble_Detect.md](BNP_Gold_Bubble_Detect.md) - BNP methodology on quantitative gold bubble detection.
*   [CFETS_Engine_and_Monitor.md](CFETS_Engine_and_Monitor.md) - Multi-currency basket engine (CFETS, SGD, THB, TWD, Custom), anchor FX cross triangulation, exponential weighting index, CIP forward curves, and synthetic outright hedges.
