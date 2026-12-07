# Governed Free Data Sources — UnifiedDAO Design Spec

**Date:** 2026-12-07  
**Status:** Approved for implementation

## 1. Goal
Integrate 9 free public financial and macroeconomic data sources into `UnifiedDAO` with full governance: declarative contracts (`config/data_contracts/`), calendar/SLA policies (`freshness.py`), canonical MariaDB tables (`pikachu_v2` Primary + Secondary `nas-cy:3307` replication), immutable raw Parquet archives, `dataset_versions` lineage, unit normalization & pre-publish unit-shift quarantine (`units.py`), parameterized `SQLDatasetRepository` queries, `unified_dao.free` typed facade accessors, and fail-closed zero-mock behavior.

## 2. Package Architecture
All fetchers live under `src/data/access/free_sources/`:
- `_base.py`: Shared HTTP session with retries/timeouts/rate-limiting, raw Parquet archiving (`frame_content_hash`), `dataset_versions` publisher, batched MariaDB/SQLite upserts, and `notify_publish_listeners`.
- `fred.py` (`free.fred` → `fred_series_data`): `api.stlouisfed.org` JSON API (when `FRED_API_KEY` set) with `fredgraph.csv` / `alfredgraph.csv` zero-key fallback; ~30 curated US macro, rates, credit, liquidity, and FX series.
- `ken_french.py` (`free.ken_french` → `ken_french_factors`): Dartmouth Tuck FTP ZIP/CSV parser for Fama-French 3-Factor, 5-Factor, Momentum (daily & monthly), and 49 Industry Portfolios (monthly, value-weighted).
- `sec_edgar.py` (`free.sec_edgar` → `sec_edgar_filings`, `sec_edgar_facts`): Official SEC `company_tickers.json`, `submissions`, and XBRL `companyfacts` JSON APIs with compliant `SEC_USER_AGENT` and ≤ 7 req/s throttling; top ~25 US liquid companies by default + arbitrary tickers on demand.
- `shiller.py` (`free.shiller` → `shiller_market_data`): Yale / `shillerdata.com` `ie_data.xls` parser via `xlrd` back to 1871 (S&P 500 price, dividend, earnings, CPI, GS10, real series, CAPE, excess CAPE yield).
- `us_treasury.py` (`free.us_treasury` → `us_treasury_yield_curve`): `home.treasury.gov` daily par yield curve CSV across all 14 tenors (`1M`–`30Y`) from 2010 to present.
- `kaggle_source.py` (`free.kaggle` → `kaggle_dataset_registry` + Parquet store): Kaggle REST API v1 downloader (`KAGGLE_USERNAME`+`KAGGLE_KEY`, `KAGGLE_API_TOKEN`, or `~/.kaggle/kaggle.json`); strictly fail-closed (`UNAVAILABLE`) with clear setup instructions when credentials are absent.
- `crypto.py` (`free.crypto` → `crypto_ohlcv`): Binance public `/api/v3/klines` with automatic Coinbase Exchange `/candles` fallback; top 10 spot USD/USDT pairs daily OHLCV from 2020 to present.
- `finra.py` (`free.finra` → `finra_short_interest`, `finra_regsho_daily`): FINRA `equityShortInterest` JSON API + RegSHO daily short volume CDN (`cdn.finra.org/equity/regsho/daily/`); top ~25 US tickers + SPY/QQQ/IWM.
- `cftc_cot.py` (`free.cftc_cot` → `cftc_cot_reports`): CFTC Socrata Open Data API across `TFF` (`gpe5-46if`), `DISAGGREGATED` (`72hh-3qpy`), and `LEGACY` (`6dca-aqww`) for major FX, equity indices, US rates, and commodities from 2018 to present.

## 3. Governance & Safety
- **Zero-Mock / Fail-Closed:** Unavailable hosts or missing credentials (`KAGGLE_*`, `FRED_API_KEY` when `fredgraph.csv` returns 5xx) return `RefreshJobResult(status="UNAVAILABLE", records_updated=0)` and never synthesize rows.
- **Unit & Shift Protection:** Continuous numeric feeds apply `detect_unit_shift` before canonical upsert and preserve `(raw_value, raw_unit, scale_factor)` provenance.
- **Dual-DB & Dual-Workspace Sync:** All new tables and `dataset_versions` rows are mirrored atomically to `nas-cy:3307` in batches ≤ 400 rows; all code/config/test files are synced identically between `U:\PythonN` and `C:\PythonN`.
