# Default Curve Ticker Mapping Design

## Purpose
Currently, the system uses guessed/hardcoded dummy prefixes (e.g., `SDYS2`, `CCNYS2`, `HDYS2`) for Asian interest rate swap tickers. Since a single country can have multiple curves (e.g., TONA vs TIBOR, HIBOR vs HONIA), these guesses are often incorrect, causing the datahub and underlying Bloomberg queries to fail or display incorrect tickers.

This design resolves the issue by establishing the designated "default" curve per country as the sole source of truth and dynamically extracting the correct canonical swap tickers from Bloomberg based on that curve's constituents.

## Architecture & Components

### 1. Source of Truth (`config/data/asia_curves.json`)
The existing JSON file `asia_curves.json` contains a mapping of each country to an official Bloomberg Yield Curve index (e.g., Singapore -> `YCSW0527 Index`). This file remains the primary anchor. Whichever curve is specified here represents the **default curve** for that country.

### 2. Discovery Utility (`scripts/sync_swap_tickers.py`)
A new Python utility will be created to dynamically discover the accurate swap tickers:
* **Input:** Parses `config/data/asia_curves.json` to get the list of default `YCSW` indices.
* **Extraction:** Connects to the Bloomberg API (via BQL) and executes a member query: `get(ID_BB_GLOBAL, NAME, TENOR) for(members('<YCSW Index>'))`.
* **Filtering:** Identifies the specific canonical tickers corresponding exactly to the `2Y`, `5Y`, and `10Y` tenors for each default curve.

### 3. Automated Configuration Updates
Once the canonical tickers are identified (e.g., mapping `YCSW0527 Index`'s 2Y point to `SDSOA2 Curncy`), the utility will automatically overwrite and update the previously hardcoded dummy tickers in the following files:
* `json/universes.json`: Updates the "Asia 2 year rates", "Asia 5 year rates", etc. universes so the Dashboard UI and Datahub display the correct labels.
* `src/strategies/signal_base.py`: Replaces the `BBG_TICKERS` map and the embedded universe lists.
* `scripts/extract_swap_rates.py`: Updates the `curve_mappings` mapping so that when database ingestion occurs, the real ticker symbols are used as the database primary keys in the `daily_prices` table.

## Data Flow
1. User or schedule triggers `sync_swap_tickers.py`.
2. Script reads default curves -> queries Bloomberg -> parses member tickers.
3. Script rewrites configuration files with the exact Bloomberg tickers.
4. Downstream systems (data fetchers, dashboards, strategy engines) load the updated `universes.json` and use valid Bloomberg tickers transparently.

## Error Handling & Fallbacks
* If Bloomberg is unreachable, the utility will fail gracefully without overwriting any existing configurations.
* If a curve's constituents are malformed or missing the required tenors, the script will log an error for that specific currency and preserve its current state.

## Testing & Validation
* Verification against Bloomberg API to ensure the generated tickers are valid active instruments.
* Syntax and schema checks on modified JSON files (`universes.json`).
* Validating that the `signal_base.py` lists match the JSON universes post-update.
