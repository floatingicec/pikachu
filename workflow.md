# Dashboard Testing Workflow

## Workflow 1: JPY Intervention Analysis

**Objective**: To identify times when JPY intervention probably happened.

**Criteria**:
- Surge in volume
- Sharp price moves
- Surge in short-term momentum
- Timeframe: Within the last 6 months

**Output Format**: Show results in a table.

### Steps
1. Navigate to the FX Volatility tab (`/fxvol`) and check if USDJPY volume and price data are available.
2. Navigate to the Macro Monitor tab (`/macro-monitor`) and review the Economics sub-tab for any JPY-relevant macro events.
3. Navigate to the Cross-Asset Correlation tab (`/cross-asset`) to check USDJPY momentum indicators.
4. If data is missing, go to Data Ingestion (`/data-ingestion`) and trigger a refresh for `daily_prices` covering USDJPY Curncy.
5. Once data is available, use the Event Study Analyzer (`/event-study`) to scan for days matching the three criteria: volume surge, sharp price move, and momentum spike.
6. Export results to a table view for review.

### Can the user currently run this analysis?
The dashboard has the necessary analysis tabs (FX Vol, Event Study, Cross-Asset), but the analysis depends on having recent USDJPY data in the canonical store. If Bloomberg/Wind ingestion is failing, the data will not be available and the tabs will show DEGRADED status.
