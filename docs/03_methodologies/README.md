# Methodologies Reference

This directory contains key institutional research and methodology documents that drive the quantitative models and strategies within the project. 

## Macro & Regimes
*   [BNP_MarFA Macro.md](file:///u:/PythonN/docs/methodologies/BNP_MarFA%20Macro.md) - Methodology for BNP Paribas's Macro Regime Identification (underpins Macro Monitor).
*   [BNP_MarFA Macro.pdf](file:///u:/PythonN/docs/methodologies/BNP_MarFA%20Macro.pdf) - Original source PDF for the BNP Macro methodology.

## Systematic Trend & Momentum
*   [UBS_CTA.md](file:///u:/PythonN/docs/methodologies/UBS_CTA.md) - Replicates the UBS Q-Series CTA momentum model (CTAs: How $375 bln Influences Global Assets).
*   [DB_QC_TSM_MR.md](file:///u:/PythonN/docs/methodologies/DB_QC_TSM_MR.md) - Deutsche Bank strategy note on Time Series Momentum (TSM) and Mean Reversion.

## Statistical Arbitrage & Factors
*   [DB_QC_meanreversion.md](file:///u:/PythonN/docs/methodologies/DB_QC_meanreversion.md) - Deutsche Bank methodology covering mean reversion strategies and market impact models.
*   [DB_QC_Factors_Monitor.md](file:///u:/PythonN/docs/methodologies/DB_QC_Factors_Monitor.md) - Deutsche Bank guide on tracking quantitative factors and cross-asset factor monitoring.
*   [DB_QC_tail_hedging.md](file:///u:/PythonN/docs/methodologies/DB_QC_tail_hedging.md) - Deutsche Bank methodology on systematic tail hedging strategies.
*   [DB_QC_tail_hedging_presentation.md](file:///u:/PythonN/docs/methodologies/DB_QC_tail_hedging_presentation.md) - Presentation accompanying the tail hedging research.
*   [DB_QC_fundamentals_finance.md](file:///u:/PythonN/docs/methodologies/DB_QC_fundamentals_finance.md) - Fundamentals and Financials methodologies.

## Derivatives Pricing & Volatility
*   [FX_Vol_Surface_and_Vanna_Volga_Pricing.md](file:///u:/PythonN/docs/methodologies/FX_Vol_Surface_and_Vanna_Volga_Pricing.md) - FX volatility surface modeling and Gatheral (2004) SVI no-arbitrage boundary conditions ($b \ge 0$, slope wing bounds, and no-butterfly arbitrage).
*   **Rates Relative Value & Swap Pricing**: QuantLib duration-weighted butterfly spreads ($w_{\text{wing}} = D_{\text{body}} / (2 D_{\text{wing}})$) and ISDA semi-annual discounted annuity swap DV01 pricing ($A = \sum \frac{0.5}{(1 + y/2)^i}$).
*   **Portfolio Euler Risk Allocation**: Euler marginal VaR decomposition enforcing positive semi-definiteness on covariance and non-negative Marginal Risk Contributions (MRC).

## Special Topics
*   [BNP_Gold_Bubble_Detect.md](file:///u:/PythonN/docs/methodologies/BNP_Gold_Bubble_Detect.md) - BNP methodology on quantitative gold bubble detection.
*   [CFETS_Engine_and_Monitor.md](file:///u:/PythonN/docs/methodologies/CFETS_Engine_and_Monitor.md) - CFETS RMB Index replication engine, basket weights, DAO access policy, and cache governance.
