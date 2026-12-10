# CFETS Model Inputs and Methodology A Design

## Objective

Extend the existing CFETS Model dashboard with a persistent, auditable model-input pipeline and a fixing-prediction methodology based on Sun (2025), "The effects of the counter-cyclical factor on renminbi co-movements."

The feature must calculate, validate, display, and store the model inputs before enabling predictions. The existing CFETS Basket Tracker remains the default sub-tab. The new sub-tabs are `Model Inputs` and `Methodology A: Two-Pillar CCF`.

Methodology A follows the paper's rolling two-pillar residual approach to infer counter-cyclical factor intensity. Using an exponentially weighted residual forecast for next-day fixing prediction is an explicit project extension beyond the paper.

## Research Reference

Sun, Y. (2025). "The effects of the counter-cyclical factor on renminbi co-movements." *Journal of International Financial Markets, Institutions & Money*, 101, 102144. DOI: `10.1016/j.intfin.2025.102144`.

The user-supplied attribution "Yang et al. (2020)" could not be verified for this exact title. Product documentation and model metadata must cite the verified Sun (2025) publication.

## Scope

### Included

- Persistent raw observations for each currency and data cut.
- Effective-dated CFETS basket weights.
- Reproducible currency normalization, contribution, and basket-adjustment calculations.
- Scheduled preliminary capture around 07:35 China time.
- Scheduled post-fixing completion around 09:20 China time.
- Manual selected-date retry for both capture stages.
- Data-quality classification, weighted coverage, stale-data and fallback tracking.
- Rolling two-pillar regression and inferred CCF residual history.
- Independently adjustable observation horizon, calibration window, and EWMA half-life.
- Walk-forward evaluation against simple baselines.
- Streamlit views for inputs, diagnostics, forecasts, and backtests.

### Excluded

- Claims that the inferred residual is the PBOC's disclosed official CCF.
- Any data observed after the configured forecast cut in a live or historical forecast.
- Zero-filling missing market observations.
- Prediction when fewer than 20 valid historical observations are available.
- Intraday trade execution or automated order generation.
- Running a scheduler inside the Streamlit process.

## Page Structure

The existing `CFETS Model` navigation entry remains unchanged. Its renderer gains three internal sub-tabs:

1. `Basket Tracker`: current implied basket index and contributions.
2. `Model Inputs`: source observations, normalized inputs, quality controls, history, scheduling status, and manual retries.
3. `Methodology A: Two-Pillar CCF`: model controls, current forecast, inferred CCF monitor, rolling diagnostics, and walk-forward evaluation.

The Methodology A sub-tab remains visible but disabled for estimation and prediction until the repository contains at least 20 records with `VALID` quality status. It explains which data requirements remain unmet.

## Data Timing and No-Look-Ahead Rules

All timestamps use the `Asia/Shanghai` timezone. China and Singapore currently share UTC+8, but the model stores an explicit timezone rather than relying on local machine time.

For fixing date `t`:

- `Fix(t-1)`: previous official USDCNY central parity.
- `Close(t-1)`: previous onshore USDCNY close at 16:30 China time.
- `BasketClose(t-1)`: basket observations at the previous closing cut, represented by Bloomberg F043 where available.
- `BasketMorning(t)`: basket observations available at the morning forecast cut, represented by Bloomberg F193 around 07:30 by default.
- `Fix(t)`: official USDCNY central parity published around 09:15. It is unavailable to the preliminary forecast and is used only by the post-fixing completion and historical evaluation.

The preliminary record has a `forecast_cut_at` timestamp. Every raw observation used in its calculation must have `observed_at <= forecast_cut_at`. Historical reconstruction applies the same rule. A future observation invalidates the record rather than being silently excluded.

The 07:35 scheduled capture may be delayed operationally, but its model cut remains the configured 07:30 cut unless the user explicitly selects and versions a different cut. Retrieval time and market observation time are stored separately.

## Quote Normalization and Basket Calculation

Every raw record retains its original ticker, value, quote convention, and source. A deterministic normalizer converts each currency into one canonical direction before calculating returns. The canonical direction is CNY per one unit of foreign currency.

For direct foreign-currency-per-USD and USD-per-foreign-currency tickers, conversion rules must be explicit in an effective-dated instrument registry. The implementation must not infer direction from the numeric value.

For currency `i`, calculate its normalized overnight ratio:

\[
r_{i,t}=\frac{S_{i,t}^{morning}}{S_{i,t-1}^{close}}
\]

The weighted geometric basket movement is:

\[
G_t=\prod_i r_{i,t}^{w_{i,t}}
\]

The model input `basket_adjustment_bps` is the implied USDCNY change required to offset the available weighted cross-currency movement while preserving the basket reference. The implementation must define and unit-test the sign convention:

- Positive basis points mean a higher USDCNY fixing, or weaker CNY.
- Negative basis points mean a lower USDCNY fixing, or stronger CNY.

Weights are renormalized only for an explicitly labelled diagnostic calculation. The production model uses the official effective-dated weights and reports missing weighted coverage. It does not silently scale an incomplete basket to 100%.

Currency contribution records store the normalized return, effective weight, signed contribution in basis points, and inclusion status.

## Quality Classification

Daily input quality is determined after required-field and timestamp validation:

- `VALID`: weighted basket coverage is at least 95%, required CNY close observations are present, quote directions are known, and all timestamps satisfy the configured cuts.
- `WARNING`: weighted basket coverage is at least 80% but below 95%, or one or more explicitly permitted NDF substitutions were used.
- `INVALID`: weighted coverage is below 80%, a required CNY close or fixing is missing for the relevant stage, quote direction is unknown, a future observation is present, or calculation consistency checks fail.

The preliminary stage does not require `Fix(t)` and therefore is not invalid merely because the fixing has not yet been published. The post-fixing stage requires it.

Missing observations remain null. Zero is treated as an invalid market value. Staleness is measured against the expected source cut and trading calendar. Every fallback stores its original missing ticker, replacement ticker, fallback type, and reason.

## Persistence

All feature tables live in the existing `pikachu_v2` MariaDB database.

### `cfets_weight_sets`

- `weight_set_id`
- `effective_from`
- `effective_to`, nullable
- `currency`
- `weight`
- `source`
- `version`
- `created_at`
- unique key on `version`, `currency`

The sum of a complete weight set must pass a configured tolerance check. Historical calculations select the set effective on the fixing date.

### `cfets_instrument_registry`

- `instrument_id`
- `currency`
- `cut_type`: `close`, `morning`, `ndf_fallback`, `cny_close`, or `cny_fix`
- `source_ticker`
- `quote_convention`
- `effective_from`
- `effective_to`, nullable
- `priority`
- `created_at`

### `cfets_input_runs`

- `run_id`
- `fixing_date`
- `stage`: `preliminary` or `post_fixing`
- `trigger_type`: `scheduled` or `manual`
- `status`: `running`, `succeeded`, `partial`, or `failed`
- `calculation_version`
- `started_at`
- `completed_at`, nullable
- `rows_received`
- `rows_accepted`
- `rows_rejected`
- `error_message`, sanitized and nullable
- unique active-run guard for fixing date, stage, and calculation version

### `cfets_raw_inputs`

- `raw_input_id`
- `run_id`
- `fixing_date`
- `stage`
- `currency`
- `cut_type`
- `source_ticker`
- `source_name`
- `retrieved_at`
- `observed_at`
- `raw_value`
- `normalized_value`, nullable until validated
- `quote_convention`
- `weight_set_id`, nullable for CNY-only observations
- `weight`, nullable
- `is_fallback`
- `fallback_type`, nullable
- `replaces_ticker`, nullable
- `validation_status`
- `validation_message`, nullable
- `calculation_version`
- unique key covering fixing date, stage, currency, cut type, source ticker, observed timestamp, and calculation version

Raw observations are audit records. A rerun writes a new run and does not delete the earlier raw record. The latest successful run determines the active derived record.

### `cfets_daily_inputs`

- `fixing_date`
- `stage`
- `active_run_id`
- `weight_set_id`
- `previous_fixing`, nullable
- `previous_close`
- `close_fixing_gap_bps`, nullable
- `basket_adjustment_bps`
- `actual_fixing`, nullable for preliminary stage
- `realized_fixing_gap_bps`, nullable until post-fixing
- `weighted_coverage`
- `stale_count`
- `fallback_count`
- `quality_status`
- `quality_reasons_json`
- `forecast_cut_at`
- `calculation_version`
- `calculated_at`
- primary key on fixing date, stage, calculation version

### `cfets_currency_contributions`

- `fixing_date`
- `stage`
- `currency`
- `weight`
- `close_value`
- `morning_value`
- `normalized_return`
- `contribution_bps`
- `included_in_model`
- `exclusion_reason`, nullable
- `active_run_id`
- `calculation_version`
- primary key on fixing date, stage, currency, calculation version

### `cfets_model_runs`

- `model_run_id`
- `as_of_date`
- `observation_horizon`
- `calibration_window`
- `ewma_half_life`
- `winsorization_enabled`
- `winsor_lower_percentile`
- `winsor_upper_percentile`
- `confidence_level`
- `model_version`
- `created_at`

### `cfets_model_outputs`

- `model_run_id`
- `fixing_date`
- `is_live_forecast`
- `previous_close`
- `basket_adjustment_bps`
- `intercept_bps`
- `basket_effect_bps`
- `expected_ccf_bps`
- `predicted_fixing`
- `lower_bound`
- `upper_bound`
- `actual_fixing`, nullable
- `forecast_error_bps`, nullable
- `basket_beta`
- `adjusted_r_squared`
- `residual_volatility_bps`
- `sample_size`
- `quality_status`
- primary key on model run and fixing date

## Scheduled and Manual Capture Workflow

Scheduling uses standalone Python commands invoked by Windows Task Scheduler. The Streamlit server does not own background jobs.

### Preliminary Capture

- Scheduled for 07:35 on valid China business days.
- Resolve the effective weight set and instrument registry.
- Fetch the previous CNY close and close/morning basket observations.
- Persist all raw results, including rejected and fallback records.
- Validate quote directions, timestamps, values, and weighted coverage.
- Calculate contributions and preliminary daily inputs in one transaction.
- Mark the run succeeded, partial, or failed.

### Post-Fixing Completion

- Scheduled for 09:20 on valid China business days.
- Retrieve the official fixing.
- Reuse the active preliminary raw dataset rather than refetching or changing the morning cut.
- Calculate realized fixing gap and complete the post-fixing daily input.
- Preserve a direct link to the preliminary run.

### Manual Retry

- Select fixing date and stage.
- Preview the existing active run and input quality.
- Require explicit confirmation before replacing the active derived record.
- Preserve all prior raw observations and runs.
- Make the newly successful run active atomically.

Concurrent duplicate runs for the same date/stage/version are rejected. A failed run never replaces the last successful derived record.

## Methodology A

For fixing date `t`, define the realized gap from the previous close:

\[
Gap_t=10{,}000\left(Fix_t-Close_{t-1}\right)
\]

The rolling two-pillar model is:

\[
Gap_t=\alpha_t+\beta_t B_t+\epsilon_t
\]

where `B(t)` is the validated overnight basket adjustment in basis points. The inferred historical CCF intensity is the residual:

\[
CCF_t^{inferred}=\epsilon_t
\]

The product must always label this as `inferred CCF intensity`. It must not call it the official PBOC CCF.

Before EWMA calculation, residuals may be winsorized using independent UI controls. The next expected CCF is:

\[
\widehat{CCF}_{t+1}=EWMA\left(CCF_{t-h+1}^{inferred},\ldots,CCF_t^{inferred};\ half\text{-}life\right)
\]

The forecast is:

\[
\widehat{Fix}_{t+1}=Close_t+
\frac{\widehat{\alpha}_{t+1}+\widehat{\beta}_{t+1}B_{t+1}+\widehat{CCF}_{t+1}}{10{,}000}
\]

The decomposition displayed is previous close, intercept, basket effect, expected CCF, and predicted fixing. Every term is stored in basis points and converted to USDCNY only at the final step.

## Independent UI Controls

- Observation horizon: `1D`, `3D`, `1W`, `2W`, `1M`, `2M`, or `3M`.
- Calibration window: `1M`, `2M`, `3M`, `6M`, or `1Y`.
- EWMA half-life: integer from 1 to 60 trading days.
- Winsorization enabled: true or false.
- Lower and upper winsorization percentiles, default 2.5 and 97.5.
- Confidence level: 80%, 90%, 95%, or 99%.
- Weight set and forecast data cut, defaulting to the effective production versions.
- Live forecast or historical evaluation date.

The observation horizon controls only CCF charts and summary statistics. It does not alter the regression sample. The calibration window controls rolling regression estimation. EWMA half-life independently controls expected CCF responsiveness.

`1D` observation displays the latest inferred residual but does not fit a one-day regression. At least 20 `VALID` observations are required regardless of the selected calibration label.

## Model Outputs

### Today's Forecast

- Previous close.
- Overnight basket adjustment.
- Regression intercept.
- Estimated basket effect.
- Expected inferred CCF.
- Predicted fixing and confidence interval.
- Weighted coverage, fallback count, timestamps, calculation version, and quality status.

### CCF Monitor

- Inferred daily residuals over the observation horizon.
- Winsorized values when enabled, while retaining raw residuals for audit.
- EWMA expected CCF.
- Standardized CCF intensity using only prior rolling volatility.
- Distribution and positive/negative persistence statistics.

### Rolling Diagnostics

- Basket beta and intercept.
- Adjusted R-squared.
- Residual volatility.
- Valid sample size.
- Coefficient stability and regime-change warnings.

Regime warnings are diagnostic; they do not automatically change parameters or select a different model.

### Historical Evaluation

- Predicted and actual fixing.
- Forecast error in basis points.
- MAE, RMSE, median absolute error, directional accuracy, and interval coverage.
- Results by user-selected period and diagnosed regime.
- Comparison with previous-close baseline and two-pillar model without forecast CCF.

## Walk-Forward Validation

Historical evaluation must be strictly walk-forward:

1. Select only `VALID` daily inputs available before the historical forecast cut.
2. Fit the two-pillar model using the selected trailing calibration window.
3. Estimate expected CCF using only residuals generated before the forecast date.
4. Construct that date's forecast from the previous close and morning basket adjustment.
5. Compare it with the subsequently published fixing.
6. Advance one business day and repeat.

Confidence intervals use the empirical distribution of prior walk-forward forecast errors at the selected confidence level. They do not use in-sample OLS confidence intervals. If too few prior forecast errors exist, the interval is unavailable and clearly labelled.

The model comparison includes:

- `Previous Close`: predicted fixing equals previous close.
- `Two-Pillar`: previous close plus fitted intercept and basket effect.
- `Methodology A`: two-pillar prediction plus EWMA expected inferred CCF.

Methodology A is considered additive only if its out-of-sample error metrics improve versus the two baselines over a sufficiently populated evaluation period.

## Error Handling and Operational Safety

- Bloomberg failures, unavailable entitlements, stale observations, quote-direction errors, database errors, and insufficient data have distinct status codes.
- No missing value becomes zero.
- Raw observations and prior successful derived records remain available after failure.
- Error messages stored in SQL are sanitized and exclude credentials, connection strings, and stack traces.
- Calculation versions prevent formula changes from silently rewriting history.
- Weight changes are effective-dated.
- Preliminary forecasts remain immutable with respect to later observations; post-fixing data completes evaluation without changing the preliminary feature vector.
- Manual retry requires confirmation before activating a replacement derived record.

## Testing

### Input Calculation Tests

- Quote normalization for every configured convention.
- Geometric basket movement and signed USDCNY adjustment.
- Currency contribution reconciliation to the total basket adjustment.
- Effective-dated weight selection and weight-sum tolerance.
- Weighted coverage without silent renormalization.
- Missing, zero, stale, fallback, and unknown-quote handling.

### Timing Tests

- `Asia/Shanghai` cut conversion.
- Preliminary runs exclude the same day's official fixing.
- Observations after the forecast cut invalidate the relevant feature vector.
- Retrieval timestamp does not replace market observation timestamp.
- Holiday and previous-business-day resolution.

### Persistence and Workflow Tests

- Idempotent scheduled and manual retries.
- Raw audit history retention.
- Atomic activation of derived records.
- Transaction rollback after partial failure.
- Concurrent-run guard.
- Post-fixing completion links to and preserves preliminary inputs.

### Methodology Tests

- Gap and basis-point units.
- Rolling OLS uses only prior valid rows.
- Residual equals realized gap minus fitted two-pillar components.
- EWMA half-life is independent of observation and calibration controls.
- Winsorization affects forecast input but does not overwrite raw residuals.
- Prediction decomposition reconciles exactly to predicted fixing.
- Walk-forward evaluation contains no look-ahead.
- Baseline comparison metrics use identical dates.
- Prediction is disabled below 20 valid observations.

### Dashboard and Scheduling Tests

- All three CFETS sub-tabs render.
- Input status renders for valid, warning, invalid, stale, empty, and failed states.
- Manual retry dispatches the selected date and stage only after confirmation.
- Methodology controls remain independent.
- Paper citation and inferred-CCF wording are visible.
- Standalone preliminary and post-fixing commands return meaningful process exit codes for Windows Task Scheduler.
- Browser verification covers each sub-tab and control combination using the `antig` environment.

## Delivery Sequence

1. Effective-dated weights, instrument registry, and SQL repository.
2. Deterministic quote normalization and basket-input calculations.
3. Preliminary and post-fixing capture services with manual retry.
4. Standalone scheduled commands and operational documentation.
5. Model Inputs sub-tab and quality diagnostics.
6. Rolling two-pillar and inferred CCF analytics.
7. Walk-forward forecast comparison and Methodology A sub-tab.
8. Integrated tests and browser verification.

The prediction work does not begin until the input pipeline, persistence, and Model Inputs sub-tab pass their focused tests.

## Success Criteria

- Each fixing date has auditable raw cut observations and a reproducible calculated input record.
- Scheduled 07:35 and 09:20 jobs can run independently of Streamlit and can be retried manually.
- The dashboard clearly identifies missing, stale, substituted, and future-leaking inputs.
- Historical feature vectors never use information published after their forecast cut.
- Methodology A follows the rolling two-pillar residual approach and labels CCF as inferred.
- Observation horizon, calibration window, and EWMA half-life are independently adjustable.
- Walk-forward results compare Methodology A fairly with previous-close and two-pillar baselines.
- No prediction is produced from fewer than 20 valid observations.
