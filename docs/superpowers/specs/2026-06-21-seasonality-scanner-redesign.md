# Seasonality Scanner Redesign — Design Spec

**Date:** 2026-06-21  
**Status:** Approved  

---

## Goal

Redesign the Seasonality Scanner tab from a broken, single-window, manual-only tool into a two-zone page: a morning briefing panel that auto-loads using a selected Universe Manager universe, and a full manual workbench for interactive exploration across multiple window lengths with vol-adjusted scoring (Sharpe, Sortino, Calmar).

---

## Context & Constraints

- **Data available:** `daily_prices` in `pikachu_v2` MariaDB. 186 symbols, Jun 2021–Jun 2026 (~5 years). Column is `trade_date DATE`, not `datetime`.
- **Universe source:** Reuse `_load_universes()` from `src/dashboard/utils.py` — same JSON file used by the Variable Workshop tab. No new config infrastructure.
- **No new DB tables.** Cache in `st.session_state` keyed to `(universe_name, frozenset(windows), date.today())` — auto-expires daily.
- **Stack:** Python 3.10, Streamlit 1.55, Plotly, pandas, numpy. No QuantLib involvement.
- **Max function length:** 50 lines (project standard). Split helpers accordingly.

---

## Known Bugs Fixed In This Redesign

| # | Bug | Fix |
|---|-----|-----|
| 1 | `lookback_years=10`, `min_years=8` but only 5y of data → zero results | Default `lookback_years=5`, `min_years=3` |
| 2 | First-path query uses ticker as table name → always throws, floods logs | Remove first-path entirely; always use `daily_prices` |
| 3 | Parquet cache survives restarts with stale data | Replace with `st.session_state` keyed to today's date |
| 4 | `get_chart_data()` recomputes on every row click | Wrap with `@st.cache_data(ttl=3600)` |
| 5 | `width='stretch'` deprecation warnings everywhere | Replace with `use_container_width=True` |

---

## Backend: `SeasonalityScanner` (rewrite)

### `get_historical_data(ticker, lookback_years) -> pd.DataFrame`
- Always queries `daily_prices` with `trade_date AS datetime` alias
- Returns DataFrame indexed on `datetime` with column `close_price`
- Module-level `_historical_data_cache` dict, keyed `(ticker, date.today(), lookback_years)`
- Returns empty DataFrame on any error (no exception propagation)

### `_compute_window_metrics(fwd_rets: pd.Series) -> dict`
Computes all three scoring metrics from a series of per-year forward returns for one DOY:

| Metric | Formula |
|--------|---------|
| `sharpe` | `mean / std` (zero if std=0) |
| `sortino` | `mean / downside_std` where `downside_std = std(rets[rets < 0])` (zero if no losses) |
| `calmar` | `mean / max_drawdown` where `max_drawdown` = worst peak-to-trough across all historical instances of that DOY window (zero if no drawdown) |
| `hit_rate` | `(rets > 0).sum() / count` |
| `mean_ret` | `mean(rets)` |
| `worst_year_ret` | `min(rets)` |

### `scan_ticker(ticker, window_days, min_hit_rate, min_years, lookback_years) -> pd.DataFrame`
- All thresholds passed in — nothing hardcoded
- Computes `fwd_ret = close.shift(-window_days) / close - 1` for every day
- Groups by `doy`, calls `_compute_window_metrics()` per group
- Filters: `years >= min_years AND hit_rate >= min_hit_rate`
- If no long setups, flips to short (inverts returns)
- De-duplicates overlapping DOY windows (10-day gap minimum)
- Returns top 2 per ticker, with columns: `Ticker, Dir, window_days, start_doy, end_doy, Window, Hit%, Sharpe, Sortino, Calmar, mean_ret, worst_year_ret, Status`
- `Status` logic: `Active` if today in window, `Upcoming` if within 30 days, else `Past`

### `scan_market(tickers, windows, min_hit_rate, min_years, lookback_years) -> pd.DataFrame`
- Iterates tickers × windows
- Concatenates all results; adds `window_days` column
- Sorts: `[status_rank, rank_col desc]`

### `pick_best_per_ticker(df, rank_col) -> pd.DataFrame`
- Groups by `Ticker`, returns row with highest `rank_col` value per ticker
- Used by the briefing "Best Setup Per Ticker" table

---

## Frontend: `seasonality_tab.py` (full rewrite)

### Zone 1 — Briefing Panel (always visible on page load)

```
┌─ Controls row ──────────────────────────────────────────────────┐
│ Universe: [dropdown]   Rank by: [Sharpe|Sortino|Calmar]  [🔄]   │
└─────────────────────────────────────────────────────────────────┘

┌─ Active Now ────────────────────────────────────────────────────┐
│  Sub-tabs:  7d  |  14d  |  30d                                  │
│  Table: Ticker | Dir | Window | Hit% | Sharpe | Sortino |       │
│         Calmar | Status    (Active + Upcoming only)             │
└─────────────────────────────────────────────────────────────────┘

┌─ Best Setup Per Ticker ─────────────────────────────────────────┐
│  One row per ticker, best metric wins across all windows        │
│  Colour: green=Active, amber=Upcoming, grey=Past                │
└─────────────────────────────────────────────────────────────────┘
```

**Cache logic:** key = `(universe_name, (7,14,30), date.today())` in `st.session_state`. `🔄` button deletes key and reruns. On cache miss: spinner + `scan_market()`, then store result.

Default windows for briefing: `[7, 14, 30]` (fixed, not user-configurable in the briefing — workbench handles custom).

### Zone 2 — Workbench (`st.expander("🔬 Manual Scanner", expanded=False)`)

```
┌─ Inputs ────────────────────────────────────────────────────────┐
│ Tickers: [multiselect from selected universe]                   │
│ Windows: ☑ 7d  ☑ 14d  ☑ 30d  [Custom: ___d]                   │
│ Min Hit Rate: [slider 0.50–0.95, default 0.65]                  │
│ Min Years:    [slider 2–5, default 3]                           │
│ Rank by:      [Sharpe | Sortino | Calmar]                       │
│                                          [ ▶ Run Scan ]         │
└─────────────────────────────────────────────────────────────────┘

Results (after Run):
  Sub-tabs: one per window length
  Each sub-tab:
    ┌─ Ranked table (click row to drill) ─────────────────────┐
    │ Ticker | Dir | Hit% | Sharpe | Sortino | Calmar |        │
    │ mean_ret% | worst_year% | Status                         │
    └─────────────────────────────────────────────────────────┘
    ┌─ Drill-in chart (right panel on row select) ────────────┐
    │ Metrics strip: Hit% | Sharpe | Sortino | Calmar |        │
    │                mean_ret | worst_year                     │
    │ Cumulative-return chart: one line per year (grey),       │
    │   current year (cyan), Seasonal Avg (orange),            │
    │   vrect highlight for selected window                    │
    └─────────────────────────────────────────────────────────┘
```

Workbench results stored in `st.session_state["workbench_results"]` keyed by `(tickers_tuple, windows_tuple, min_hit_rate, min_years)`. Persists across reruns within the session; cleared on next Run click.

---

## File Map

| File | Action | Responsibility |
|------|--------|---------------|
| `src/strategies/seasonality_scanner.py` | **Rewrite** | Backend: data fetch, metrics, scan, pick_best |
| `src/dashboard/seasonality_tab.py` | **Rewrite** | Frontend: briefing panel + workbench |
| `tests/strategies/test_seasonality_scanner.py` | **Create** | Unit tests for all scanner functions |

No other files touched.

---

## Testing Requirements

- `get_historical_data` with mocked DB: returns correct shape, index name `datetime`, column `close_price`
- `_compute_window_metrics`: known returns series → exact Sharpe/Sortino/Calmar values
- `scan_ticker`: with <3 years of data → empty DataFrame; with sufficient data → expected columns present
- `scan_market`: multiple tickers × multiple windows → one row per (ticker, window, doy) max
- `pick_best_per_ticker`: one row per ticker, correct rank_col winner selected
- Status logic: DOY in window → Active; DOY 15 days before → Upcoming; DOY 60 days after → Past
