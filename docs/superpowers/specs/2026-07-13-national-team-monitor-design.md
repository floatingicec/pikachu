# China National Team Monitor Design

## Objective

Add a China National Team (国家队) monitoring capability to the existing Wind EDB Analytics area. The first release combines a monitoring dashboard with an ETF activity monitor, persists all validated observations in the existing `pikachu_v2` MariaDB database, and supports controlled historical backfill from 2015.

The monitor must distinguish disclosed ownership facts from activity inferred from ETF data. ETF creations, redemptions, volume, and premium behavior do not identify the end investor and must never be presented as confirmed National Team transactions.

## Scope

### Included

- Quarterly top-shareholder holdings for configured National Team entities.
- Daily monitoring of the configured broad-market, central-SOE, and financial-sector ETFs.
- Latest-eight-quarter refresh for holdings.
- Controlled quarter-by-quarter holdings backfill from 2015.
- Controlled date-range ETF refresh.
- SQL persistence, idempotent refreshes, and ingestion audit history.
- Entity, security, sector, board, market-cap, valuation, and concentration analysis.
- ETF flow estimation, anomaly detection, coordinated-activity signals, and market-impact context.
- Interactive dashboard views within Wind EDB Analytics.
- Manual refresh actions and visible data-quality diagnostics.

### Excluded From First Release

- Scheduled ingestion.
- Email, chat, or mobile notifications.
- Automated report distribution.
- Trade execution or portfolio changes.
- Automatic classification of unknown shareholder names.
- Claims that ETF flows prove National Team activity.
- Synthetic data when Wind or SQL data is unavailable.

## Placement and Architecture

Add `National Team Monitor` as an option in `render_china_edb_tab`. Keep the implementation out of the already-large `equity_tab.py` except for routing. Use focused modules with explicit boundaries:

- Dashboard renderer: filters, charts, tables, refresh controls, and status messages.
- Wind client: isolated `wset`, `wsd`, and applicable ETF creation/redemption calls.
- Normalization layer: converts Wind response shapes into typed records and rejects invalid rows.
- Entity matcher: resolves exact configured aliases to canonical entities and sends unknown names to review.
- Repository: creates tables, performs idempotent upserts, records ingestion runs, and serves dashboard queries.
- Analytics service: computes holdings changes, allocations, concentration, ETF flows, anomalies, and event returns.

The dashboard always reads persisted SQL data. Wind requests are explicit ingestion operations; after a successful write, the page reloads from SQL.

## Data Model

All tables live in `pikachu_v2` and use the `national_team_` prefix.

### `national_team_entities`

Canonical entity registry and matching metadata.

- `entity_id` primary key
- `canonical_name_en`
- `canonical_name_zh`
- `entity_category`
- `parent_entity_id`, nullable
- `active_from`, nullable
- `active_to`, nullable
- `is_active`
- `created_at`
- `updated_at`

Entity aliases are stored in a separate `national_team_entity_aliases` table to support multiple exact aliases without embedding serialized lists:

- `alias_id` primary key
- `entity_id` foreign key
- `alias_name`
- `normalized_alias`
- `match_type`, initially `exact`
- unique key on `normalized_alias`

Initial entities cover Central Huijin, China Securities Finance Corporation, SAFE-related platforms including Buttonwood, Fengshan, and Kunteng, China Reform Holdings, and CNIC. The registry is editable without code changes.

### `national_team_holdings`

One normalized disclosed holding per entity, security, report date, and shareholder rank.

- `report_date`
- `filing_date`, nullable when Wind does not supply it
- `entity_id`
- `wind_code`
- `security_name`
- `shares_held`
- `holding_ratio`
- `shareholder_rank`, default `0` when unavailable
- `quarter_end_close`, nullable
- `market_value`, nullable
- `source`, fixed to `wind`
- `source_shareholder_name`
- `ingestion_run_id`
- `ingested_at`
- unique key on `report_date`, `entity_id`, `wind_code`, `shareholder_rank`

### `national_team_etf_daily`

One observation per ETF and trading date.

- `etf_code`
- `trade_date`
- `fund_nav`
- `fund_units`
- `fund_assets`
- `close_price`
- `volume`
- `turnover`
- `premium_discount_rate`
- `creation_redemption_units`, nullable
- `estimated_net_flow`, nullable
- `ingestion_run_id`
- `ingested_at`
- primary key on `etf_code`, `trade_date`

### `national_team_security_master`

Point-in-time classifications and market attributes.

- `wind_code`
- `classification_date`
- `security_name`
- `wind_industry`
- `board`
- `market_cap`
- `free_float_market_cap`
- `pe`
- `pb`
- primary key on `wind_code`, `classification_date`

### `national_team_ingestion_runs`

Audit record for every requested operation.

- `run_id` primary key
- `run_type`: `holdings_refresh`, `holdings_backfill`, or `etf_refresh`
- `requested_start`
- `requested_end`
- `status`: `running`, `succeeded`, `partial`, or `failed`
- `wind_error_code`, nullable
- `rows_received`
- `rows_accepted`
- `rows_rejected`
- `error_message`, sanitized and nullable
- `started_at`
- `completed_at`, nullable

### `national_team_rejected_rows`

Retains enough information to diagnose invalid or unmatched records without silently classifying them.

- `rejection_id` primary key
- `run_id`
- `dataset_type`
- `reason_code`
- `source_identifier`
- `source_name`
- `report_or_trade_date`, nullable
- `payload_json`, sanitized
- `created_at`

### `national_team_anomalies`

Stores reproducible inferred ETF signals.

- `anomaly_id` primary key
- `etf_code`
- `trade_date`
- `signal_type`
- `observed_value`
- `baseline_value`
- `z_score`, nullable
- `threshold_value`
- `severity`
- `evidence_class`, fixed to `inferred` for ETF anomalies
- `explanation`
- `calculation_version`
- `created_at`
- unique key on `etf_code`, `trade_date`, `signal_type`, `calculation_version`

## Wind Integration

Extend the isolated Wind subprocess interface rather than importing WindPy directly into Streamlit. It must support:

- `wset` shareholder queries by report date and configured entity alias.
- `wsd` multi-field ETF history for NAV, units, assets, close, volume, turnover, and premium/discount.
- ETF creation/redemption queries where the installed Wind entitlement supports them.
- Security classifications and quarter-end market attributes.

Wind field names and returned column shapes vary by endpoint and entitlement. Normalizers must map case-insensitively from known aliases, validate required keys, and return structured errors rather than assuming a fixed `Data` layout. The worker timeout remains bounded and all worker errors are sanitized before persistence.

If an endpoint or field is unavailable, the run is marked partial and the dashboard shows which metric is missing. Estimated net flow may use the fund-unit change multiplied by NAV when direct creation/redemption data is unavailable, but the method must be shown in the UI.

## Ingestion Workflow

1. The user chooses a refresh operation and confirms its range.
2. The service creates an ingestion run with `running` status.
3. The isolated Wind worker fetches one bounded unit of work: one report quarter or one ETF date range.
4. The normalization layer validates types, dates, identifiers, and required fields.
5. Exact aliases map to canonical entities. Unknown names are rejected for review.
6. Accepted records are upserted in a single database transaction.
7. Derived fields and anomalies are recomputed for the affected period.
8. The ingestion run records row counts and final status.
9. The dashboard invalidates its SQL cache and reloads persisted data.

A failed transaction leaves the previous valid snapshot unchanged. Completed quarters are independently recorded, so a controlled backfill can resume after a failure.

The default holdings action refreshes the latest eight calendar quarter-ends. Historical backfill presents a start quarter, end quarter, and explicit list/count of pending quarters. It processes one quarter per Wind request and skips successfully completed quarters unless the user selects force refresh.

## Analytics

### Confirmed Holdings

- Share change and percentage share change versus the previous available report for the same entity and security.
- Holding-ratio change in percentage points.
- New entry when the current quarter exists and the previous quarter does not.
- Full exit when the previous quarter exists and the current quarter does not.
- Estimated market value using quarter-end close, with missing prices clearly marked.
- Aggregation by canonical entity, entity family, security, industry, board, and market-cap bucket.
- Top-10 exposure share, Herfindahl-Hirschman concentration, and effective position count `1 / HHI`.

These outputs use the evidence class `confirmed` because they derive from disclosed shareholder records. Derived valuations remain estimates and are labelled accordingly.

### ETF Activity Proxies

- Estimated daily net flow: change in fund units multiplied by NAV. Adjusted NAV may be used only when configured and labelled.
- Unit-change z-score over a configurable 60-trading-day rolling window.
- Flow-to-assets ratio.
- Turnover and premium/discount z-scores.
- Coordinated activity when at least three configured broad-market ETFs trigger on the same date.
- Counter-cyclical score combining standardized flow with CSI 300 drawdown, volatility, and recent return context.
- CSI 300 forward returns over 1, 5, and 20 trading days after large-flow events.

ETF outputs use the evidence class `inferred`. Supporting market state uses `contextual`. The UI must use phrases such as `potential National Team activity` and must not state that an inferred event is a confirmed state transaction.

### Initial Thresholds

- Absolute ETF unit-change z-score at or above `2.0` over 60 trading days.
- Absolute estimated daily flow at or above `1%` of ETF assets.
- Turnover at or above `2.0` standard deviations with widening premium/discount.
- Coordinated signal across at least three broad-market ETFs on one date.
- Significant disclosed share change above `10%` quarter over quarter.
- Significant holding-ratio change at or above `0.10` percentage points.

Dashboard controls may override thresholds for exploration. Stored anomalies retain the threshold and calculation version used when generated.

## Dashboard

The `National Team Monitor` view contains six tabs.

### Overview

- Latest disclosed market value and quarter change.
- Active entity count and position count.
- Latest ETF proxy regime and coordinated-flow flag.
- Data freshness and stale-state banner.
- Timeline combining confirmed quarterly disclosures with inferred daily ETF events using visually distinct evidence classes.

### ETF Activity

- ETF universe and date controls.
- Fund units, estimated net flow, assets, turnover, and premium/discount charts.
- Rolling anomaly bands and event markers.
- Cross-ETF date heatmap.
- Signal table with evidence, method, threshold, and explanation.

### Disclosed Holdings

- Report-quarter, entity, security, and change-type filters.
- Position table with previous and current values.
- New-entry and full-exit views.
- Export of the currently filtered table.

### Allocation

- Comparison of two report quarters.
- Industry, board, market-cap, valuation, and entity-family breakdowns.
- Concentration statistics and top-position contributors.

### History and Backfill

- Refresh latest eight quarters.
- Backfill selected quarter range from 2015 onward.
- Refresh selected ETF date range.
- Preview workload before confirmation.
- Run history, row counts, failure details, and retry controls.

### Data Status

- Latest successful observation per table and ETF.
- Missing quarters and stale datasets.
- Wind result codes and partial-field availability.
- Rejected entity matches and validation failures.

## Error Handling and Operational Safety

- Wind calls occur only after explicit user actions in the first release.
- Backfills show the number of pending quarters before execution.
- Each bounded ingestion unit uses an atomic SQL transaction.
- Timeout, entitlement, malformed-response, validation, and database errors are reported separately.
- Existing SQL data remains visible after refresh failure, accompanied by a stale-data warning.
- Unknown aliases enter the rejection queue; fuzzy matching cannot automatically create confirmed holdings.
- No synthetic fallback series are allowed.
- Credentials, connection strings, raw stack traces, and sensitive worker output are excluded from logs and database error messages.
- Concurrent duplicate refreshes for the same dataset and period are rejected or coalesced.

## Testing and Verification

### Unit Tests

- Exact Chinese and English entity alias normalization.
- False-positive and unknown-name rejection.
- `wset` and `wsd` response normalization across supported shapes.
- Missing fields, Wind error codes, timeouts, and malformed payloads.
- Holdings change, entry, exit, market-value, allocation, and concentration calculations.
- ETF flow, rolling z-score, coordinated activity, counter-cyclical context, and event-return calculations.
- Evidence classification and user-facing wording.

### Repository Tests

- Table creation in a disposable SQL-compatible test database where practical.
- Idempotent upserts using natural keys.
- Transaction rollback on partial failure.
- Ingestion-run transitions and row counts.
- Backfill resume and force-refresh behavior.

### Dashboard Tests

- Route from Wind EDB Analytics to the new monitor.
- Rendering with populated, empty, stale, and partially available data.
- Refresh controls dispatch the expected bounded operations.
- No synthetic data appears when sources are unavailable.
- Confirmed and inferred events remain visually and textually distinct.

### End-to-End Verification

- Mocked Wind payload through normalization, SQL persistence, analytics, and dashboard query.
- Focused tests run with `C:\Users\carso\anaconda3\envs\antig\python.exe`.
- Manual browser verification at the local Streamlit URL for all six tabs and refresh/error states.

## Delivery Sequence

1. Schema, entity seed data, and repository.
2. Generic isolated Wind `wset` and multi-field `wsd` support.
3. Holdings and ETF normalizers with ingestion audit records.
4. Holdings analytics and controlled quarterly backfill.
5. ETF flow analytics and anomaly engine.
6. Six-tab dashboard and Wind EDB Analytics routing.
7. Integrated tests and browser verification.

## Success Criteria

- A user can refresh the latest eight holdings quarters and a selected ETF date range from the dashboard.
- A user can backfill selected quarters from 2015 and resume after a failed quarter.
- Re-running the same range does not create duplicate holdings or ETF observations.
- The dashboard continues to work from the last valid SQL snapshot when Wind is unavailable.
- Confirmed disclosures and inferred ETF activity are never conflated.
- Every displayed signal exposes its source date, method, evidence class, and freshness.
- Automated tests and manual browser checks pass in the `antig` environment.
