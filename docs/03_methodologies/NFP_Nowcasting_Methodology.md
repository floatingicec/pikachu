# US Nonfarm Payrolls (NFP) Nowcasting & Walk-Forward Calibration Methodology

## Overview

The NFP Nowcasting and Calibration subsystem generates point-in-time monthly estimates of US Total Nonfarm Payrolls (`PAYEMS`) prior to the Bureau of Labor Statistics (BLS) Employment Situation release. The pipeline ingests public macroeconomic series from FRED, enforces release-calendar alignment without lookahead, standardizes mixed-frequency indicators, combines top-down regularized shrinkage and factor models with bottom-up sectoral regressions, and audits out-of-sample predictive accuracy via expanding walk-forward validation and direct MSE-loss Combinatorially Symmetric Cross-Validation (CSCV).

The subsystem spans six modules:
- `src/data/macro_nfp_fetcher.py` for point-in-time FRED CSV ingestion and local Parquet caching.
- `src/analytics/engines/nfp_feature_engine.py` for expanding-window standardization, PCA factor extraction, and shock adjustments.
- `src/analytics/engines/nfp_predictor_engine.py` for dual-track model estimation, empirical quantile intervals, and consensus blending.
- `src/backtest/nfp_validation_engine.py` for causal walk-forward evaluation, Diebold-Mariano testing, and CSCV Probability of Backtest Overfitting (PBO).
- `src/analytics/engines/macro_inflation_nfp_bridge.py` for real wage transmission, Beveridge curve tightness, and four-quadrant macro regime classification.
- `src/dash_app/tabs/nfp_nowcast_tab.py` (route `/nfp-nowcast` in `src/dash_app/router.py`) for interactive visualization and regime-window inspection.

---

## Academic and Institutional Desk Foundations

Each architectural choice maps to established macro-econometric literature and sell-side payroll desk practice:

1. **Ragged-Edge Mixed-Frequency Nowcasting (Giannone, Reichlin, and Small, 2008)**: Monthly labor market releases arrive asynchronously between the BLS survey week and the first-Friday payroll print. `compute_news_timeline` updates the conditional expectation sequentially as weekly claims, regional Fed surveys, and ADP payrolls publish.
2. **Shrinkage on Small Macro Samples (Faust and Wright, 2013)**: Monthly macroeconomic panels contain roughly 40 to 120 post-sample observations per regime. Over-parameterized tree ensembles or deep networks overfit noise in this sample regime. `NFPPredictorModel` uses `ElasticNetCV` (L1/L2 shrinkage) and low-dimensional Ridge regressions on orthogonal PCA factors (`dfm`) to control variance.
3. **Inflation Nowcasting and Sequential Revisions (Knotek and Zaman, Cleveland Fed)**: `macro_inflation_nfp_bridge.py` integrates external Cleveland Fed CPI nowcasts (`cleveland_fed_nowcast_cpi_mom`) alongside Core CPI (`CPILFESL`), PPI (`PPIACO`), and 10-year TIPS breakevens (`T10YIE`) to link labor tightness to price pressure.
4. **Beveridge Curve Labor Slack (Bernanke and Blanchard, 2023)**: The ratio of JOLTS Job Openings to Unemployed Persons ($V/U = \text{JTSJOL} / \text{UNEMPLOY}$) measures structural labor market tightness and governs the transition between inflationary and disinflationary growth regimes.
5. **Anti-Overfitting CSCV Audit (Bailey, Borwein, Lopez de Prado, and Zhu, 2017)**: `_compute_pbo_from_trials` evaluates model selection stability across combinatorial in-sample and out-of-sample partitions of the squared-error loss matrix.
6. **Desk Bottom-Up Decomposition and Shock Adjustments**: Sell-side US economics desks decompose headline payrolls into Goods-Producing, Private Services, and Government sectors, track Census Business Formation (`BABATOTALSAUS`) as a proxy for the BLS CES Birth-Death model, and adjust reference-week estimates for major weather disruptions and strike headcounts.

---

## Point-in-Time Data Ingestion and Calendar Alignment

`src/data/macro_nfp_fetcher.py` fetches 14 FRED series via `https://fred.stlouisfed.org/graph/fredgraph.csv?id=` and stores each series under `data/cache/macro/fred_<SERIES>.parquet` (`NFPPublicDataset`). No synthetic fallback values are generated; missing series log `DataStatus.UNAVAILABLE` and remain `NaN` or `None`.

### BLS Calendar Anchors

Two calendar functions anchor every monthly record `target_date` (month-start `YYYY-MM-01`):

- **BLS Survey Reference Week (`get_bls_survey_reference_week`)**: Returns the Saturday ending the week that contains the 12th day of `target_date`:
  $$\text{ref\_sat} = d_{12} + \big((5 - \text{weekday}(d_{12})) \bmod 7\big)\text{ days}$$
  where Monday is `0` and Saturday is `5`.
- **NFP Release Date (`get_nfp_release_date`)**: Returns the first Friday of the following month. If that Friday falls on January 1, the release shifts forward 7 days; if it falls on July 4, the release shifts backward 1 day to July 3.

### Sectoral Accounting Identity

Headline Nonfarm Payrolls obey the exact additive BLS identity across monthly first differences:

$$\Delta \text{PAYEMS}_t = \Delta \text{USGOOD}_t + \Delta \text{CES0800000001}_t + \Delta \text{USGOVT}_t$$

where `USGOOD` covers Goods-Producing payrolls, `CES0800000001` covers Private Service-Providing payrolls, and `USGOVT` covers Government payrolls (all in thousands of jobs).

### Strict Point-in-Time Release Cutoffs

To prevent forward-looking leakage during historical backtests, `_build_nfp_record` enforces per-series availability rules relative to `target_date` ($T$) and `release_date` ($R$):

| Feature / Target | FRED Series ID | Availability Rule | Padding Policy |
| :--- | :--- | :--- | :--- |
| Headline & Sectoral Actuals | `PAYEMS`, `USGOOD`, `CES0800000001`, `USGOVT` | Month $T$ observation | `allow_pad=False` |
| Initial Jobless Claims | `ICSA` | Latest print $\le \text{ref\_sat}$ within 7 days; 4-week MA | Strict $\le \text{ref\_sat}$ |
| ADP National Employment | `ADPMNUSNERSA` | Month $T$ MoM diff cut at $R$ | `allow_pad=False` |
| Philly Fed Employment | `GACDFSA066MSFRBPHI` | Month $T$ value cut at $R$ | `allow_pad=False` |
| Core CPI & All-Commodity PPI | `CPILFESL`, `PPIACO` | $T - 1$ month MoM % change cut at $R$ | Pad prior to $R$ |
| Average Hourly Earnings | `CES0500000003` | $T - 1$ month MoM % change (in UI bridge) | Causal slice $\le T - 1$ |
| Census Business Applications | `BABATOTALSAUS` | $T - 1$ month level cut at $R$ | `allow_pad=False` |
| JOLTS Openings & Unemployment | `JTSJOL`, `UNEMPLOY` | $T - 2$ month levels cut at $R$ | Pad prior to $R$ |
| 10Y TIPS Breakeven Inflation | `T10YIE` | Daily level at $R - 1\text{ day}$ (`pre_rel_ts`) | Pad prior to $R - 1\text{d}$ |

`align_jobless_claims_to_ref_week` scales raw `ICSA` counts greater than `10,000` by dividing by `1000.0` so all claims features are expressed in thousands. `ADPMNUSNERSA` monthly differences with magnitude greater than `10,000` are scaled by `1000.0` for the same reason.

---

## Feature Engineering and Idiosyncratic Adjustments

`NFPFeatureTransformer` (`src/analytics/engines/nfp_feature_engine.py`) prepares point-in-time feature matrices without future leakage.

1. **Stationarity (`_apply_stationarity`)**:
   - Level columns in `LEVEL_COLUMNS` (`claims_ref_week`, `claims_4w_avg`, `census_business_apps`) are converted to first differences ($\Delta x_t = x_t - x_{t-1}$).
   - Diffusion columns in `DIFFUSION_50_COLUMNS` (`ism_mfg_emp`, `ism_srv_emp`) are centered around the expansion/contraction threshold ($x_t - 50.0$).
2. **Causal Expanding Standardization (`_expanding_zscore_series`)**:
   Each stationarized column $x_t$ is standardized using only observations up to $t$:
   $$z_t = \frac{x_t - \mu_{1:t}(x)}{\max(\sigma_{1:t}(x), \epsilon)}$$
   with `min_periods=2` and zero-variance guard (`safe_std = exp_std.replace(0.0, np.nan).fillna(1.0)`). Backward-fill (`bfill`) is prohibited.
3. **Orthogonal PCA Factors (`extract_macro_factors` / `transform_macro_factors`)**:
   When `extract_factors=True`, full-SVD PCA extracts up to 3 orthogonal components (`Factor_Labor_Momentum`, `Factor_Cyclical_Activity`, `Factor_Inflation_Pressure`). Out-of-sample rows project onto the training PCA basis via `transform_macro_factors`.
4. **Idiosyncratic Shock Adjustments (`compute_idiosyncratic_adjustments`)**:
   Computes additive shock offsets for weather disruptions ($-\text{weather\_disruption\_index}$), strike headcounts ($\text{strike\_impact\_headcount}$), and Census business-application birth-death momentum ($\Delta \text{census\_business\_apps} \times 0.0001$).

---

## Dual-Track Nowcasting and Calibration Engine

`NFPPredictorModel` (`src/analytics/engines/nfp_predictor_engine.py`) supports four `model_type` configurations:

- **`ensemble`** (default): Equal blend ($0.5 \hat{y}_{\text{top}} + 0.5 \sum_{s} \hat{y}_{s}$) of a top-down `ElasticNetCV` model (`l1_ratio=0.5`, adaptive 2-to-5 fold CV) and the sum of three sectoral `ElasticNetCV` regressions (`goods`, `services`, `gov`).
- **`elastic_net`**: Top-down `ElasticNetCV` regression directly on `PAYEMS` first differences.
- **`dfm`**: Dynamic Factor Model extracting `n_factors=3` PCA components from standardized features and fitting `Ridge(alpha=1.0)` in factor space. Feature-space attributions project back through the PCA loading matrix $W_{\text{PCA}}$:
  $$\beta_{\text{top}} = \beta_{\text{Ridge}} \cdot W_{\text{PCA}}$$
- **`sectoral_bottom_up`**: Sum of the three independent `ElasticNetCV` sector models ($\hat{y}_{\text{goods}} + \hat{y}_{\text{services}} + \hat{y}_{\text{gov}}$). When any sector target contains missing observations, `_predict_sectors` falls back to `DEFAULT_SECTOR_RATIOS` (`goods: 0.14`, `services: 0.71`, `gov: 0.15`).

### Empirical Quantile Intervals and Consensus Blending

- **80% Confidence Intervals (`calibrate_intervals`)**: Uses the 10th and 90th empirical quantiles of in-sample residuals (`residuals_`) when at least 5 residuals exist with $\sigma \ge 10^{-4}$, enforcing negative lower and positive upper bounds (minimum half-width `5.0k`). Otherwise it uses $\pm 1.28155 \sigma$.
- **Inverse-Variance Consensus Blending (`_blend_consensus`)**: When `blend_consensus=True` and sell-side `consensus_median` is provided, the model weights its forecast against consensus by inverse variance:
  $$\hat{y}_{\text{blend}} = \frac{w_{\text{model}} \hat{y} + w_{\text{cons}} c_{\text{med}}}{w_{\text{model}} + w_{\text{cons}}}, \quad w_i = \frac{1}{\max(\sigma_i^2, 10^{-4})}$$

---

## Inflation-Labor Transmission and Regime Bridge

`evaluate_inflation_labor_linkage` (`src/analytics/engines/macro_inflation_nfp_bridge.py`) computes five transmission metrics and classifies the macro environment into four quadrants (`classify_macro_regime`):

- **Real Wage Growth**: $\Delta\%\text{AHE}_t - \Delta\%\text{CPI}_{\text{core}, t}$.
- **Wage-Push Pressure**: Z-score of AHE monthly growth relative to its trailing window.
- **Margin Compression Risk**: $\Delta\%\text{PPI}_t - \Delta\%\text{CPI}_{\text{core}, t}$.
- **Breakeven Momentum Z-Score**: Standardized level of `T10YIE` relative to its sample distribution.
- **Beveridge Ratio ($V/U$)**: $\text{JTSJOL} / \text{UNEMPLOY}$ with zero-division guard (`compute_beveridge_ratio`).
- **Consensus IQR and Whisper Skew (`compute_consensus_dispersion`)**: Interquartile range $Q_{75} - Q_{25}$ of survey estimates and $\text{median}(\text{whisper}) - \text{median}(\text{consensus})$.

Let `high_inflation` hold when $\text{CPI}_{\text{core MoM}} \ge 0.25\%$ or $Z_{\text{BE}} > 0.5$:

| Regime | Inflation Condition | Labor / Wage Condition |
| :--- | :--- | :--- |
| **Stagflationary** | `high_inflation` is True | `real_wage_growth < 0.0` or `vu_ratio < 1.0` |
| **Reflationary** | `high_inflation` is True | `real_wage_growth >= 0.0` and `vu_ratio >= 1.0` |
| **Goldilocks** | `cpi_mom < 0.25` | `real_wage_growth > 0.0` |
| **Disinflationary** | All other states (or missing inputs) | Otherwise |

---

## Anti-Overfitting Walk-Forward Validation and CSCV PBO

`run_walk_forward_nfp_validation` (`src/backtest/nfp_validation_engine.py`) performs strictly causal out-of-sample testing. At each step $t \in [\text{min\_train\_months}, N-1]$, `_step_forecast` fits `NFPPredictorModel` exclusively on rows `0..t-1`, predicts row `t`, and compares the error $e_{1,t} = y_t - \hat{y}_t$ against the naive trailing 12-month mean error $e_{2,t} = y_t - \bar{y}_{t-12:t-1}$ and optional sell-side consensus error.

### Validation Metrics

1. **Error Accuracy**: Out-of-sample MSE, RMSE, MAE, and empirical 80% interval coverage (`coverage_80_pct`).
2. **Directional Hit Rate (`_compute_directional_hit_rate`)**: Fraction of months where the predicted acceleration or deceleration relative to prior actual payrolls ($\hat{y}_t - y_{t-1}$) matches the sign of $y_t - y_{t-1}$.
3. **Diebold-Mariano Test (`compute_diebold_mariano`)**: Tests $H_0: \mathbb{E}[e_{1,t}^2 - e_{2,t}^2] = 0$ using a two-sided Student-$t$ test with $N_{\text{OOS}} - 1$ degrees of freedom. Negative DM statistics indicate lower model MSE than the naive benchmark.
4. **Direct MSE-Loss CSCV PBO (`_compute_pbo_from_trials`)**: Partitions the two-column squared-error matrix $[e_{\text{model}}^2, e_{\text{naive}}^2]$ into $S$ contiguous blocks ($S = 8$ for $N_{\text{OOS}} \ge 16$, else $S = 4$ for $N_{\text{OOS}} \ge 8$) and enumerates all $\binom{S}{S/2}$ symmetric in-sample/out-of-sample splits. On each split, the model with minimum in-sample MSE is selected and ranked out-of-sample by ascending MSE. PBO is the fraction of splits where the in-sample winner ranks below the out-of-sample median ($\omega < 0.5$). Using squared forecast error loss directly avoids the negative-mean variance inversion artifact that occurs when computing Sharpe ratios over short or negative-return error series.

---

## Measured Out-of-Sample Benchmark (`2026-12-02` Live FRED Cache)

The table below records verified out-of-sample walk-forward results executed on cached live FRED series as of `2026-12-02` across two structural sample windows.

### Full Cycle (2015 to 2026, 94 OOS Months Including 2020 COVID Shocks)

This window includes the March/April 2020 lockdown shock (`-20,500k`) and subsequent rebound (`+4,500k`), which dominate squared-error losses.

| Model | OOS MSE | OOS RMSE (k) | OOS MAE (k) | DM Stat vs Naive ($p$-val) | Dir. Hit Rate | 80% Coverage | CSCV PBO |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Naive` (12M mean) | `5,403,454.9` | `2,324.5k` | N/A | Benchmark | N/A | N/A | Benchmark |
| `ensemble` | `4,838,405.1` | `2,199.6k` | `497.0k` | `-2.54` (`p=0.013`) | `66.0%` | `70.2%` | `42.9%` |
| `dfm` | `4,677,534.7` | `2,162.8k` | N/A | N/A | N/A | N/A | `100.0%` |

### Post-COVID Regime (2021 to 2026, 40 OOS Months Excluding 2020)

Excluding the 2020 shock removes extreme residual outliers and stabilizes interval widths, though the trailing 12-month naive mean achieves lower MSE during smooth mean-reverting payroll normalization.

| Model | OOS MSE | OOS RMSE (k) | OOS MAE (k) | DM Stat vs Naive ($p$-val) | Dir. Hit Rate | 80% Coverage | CSCV PBO |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Naive` (12M mean) | `9,799.7` | `99.0k` | N/A | Benchmark | N/A | N/A | Benchmark |
| `ensemble` | `16,995.3` | `130.4k` | `104.3k` | `+2.50` (`p=0.017`) | `65.0%` | `75.0%` | `0.0%` |
| `dfm` | `14,889.3` | `122.0k` | `96.0k` | `+1.74` (`p=0.089`) | `70.0%` | `85.0%` | `2.9%` |

### Live Snapshot (`2026-12-02` for Target `2026-11-01`, Release `2026-12-04`)

- **Post-COVID (`2021+`) `ensemble` Nowcast**: `+158.6k` with 80% CI `[+5.5k, +319.1k]`.
- **Full 10Y (`2016+`) UI `ensemble` Nowcast**: `+64.0k` with 80% CI `[-121.0k, +482.3k]`.
- **Macro Regime**: `Reflationary` (`V/U = 1.06`, `Real Wage = +0.074%`).
- **Live Telemetry**: Reference-week `ICSA = 202.0k` (`4W avg = 197.5k`), `Philly Fed = +6.30`, `10Y Breakeven = 2.15%`.

---

## Known Limitations and Structural Risks

1. **COVID Outlier Inflation of Residual Quantiles**: Including 2020 in the training sample inflates empirical 10th and 90th residual quantiles, widening the 10-year `ensemble` 80% confidence interval to `[-121.0k, +482.3k]` (`603.3k` width) compared to `[+5.5k, +319.1k]` (`313.6k` width) on the `post_covid` 2021+ regime window.
2. **Unpopulated Optional Feeds in Public-Only Mode**: When running solely on public FRED CSVs without proprietary or supplemental feeds, `ism_mfg_emp`, `ism_srv_emp`, `empire_state_emp`, `umich_labor_diff`, `weather_disruption_index`, and `strike_impact_headcount` remain `None` (`0.0` after standardization/adjustment).
3. **ADP Seasonal Adjustment Mismatch**: FRED series `ADPMNUSNERSA` is Not Seasonally Adjusted (NSA), whereas `PAYEMS` and its sector components are Seasonally Adjusted (SA). Calendar holiday shifts in `ADPMNUSNERSA` introduce seasonal noise when regressed against SA payrolls.
4. **Revised vs First-Print Vintage**: Public FRED CSV endpoints return current revised `PAYEMS` history rather than unrevised ALFRED real-time first-print vintages. Backtest error metrics therefore reflect revised target series rather than unrevised release-day prints.
