# QDII Fund AUM & Premium Tracking Design

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Track AUM, NAV premium/discount, and daily changes for the top 20 China QDII funds in the existing Wind EDB Analytics tab.

**Architecture:** A new "China QDII Funds" view inside `render_china_edb_tab()` (the Wind EDB tab under Equities). Data fetched via `windpy_wrapper.fetch_wsd_df()` with fund-specific Wind fields. Metrics computed client-side and displayed in a sortable table + charts. No new database tables — results cached in `st.session_state` per session.

**Tech Stack:** Wind WSD (subprocess), Streamlit, Plotly, pandas, numpy

---

## Global Constraints

- Must reuse existing `windpy_wrapper` subprocess isolation pattern — no direct WindPy calls in the dashboard
- No new dependencies beyond what's already installed
- Wind terminal must be running for data; session-state cache prevents re-fetch on every rerun
- All 20 funds fetched in a single loop with one subprocess call per fund (Wind limitation)
- Premium calc: `(close - nav) / nav`. AUM calc: `fund_scale` field from Wind

---

## Fund Universe

20 QDII ETFs/LOFs tracked (covers Nasdaq, S&P 500, Hang Seng, China Internet, KOSPI, Nikkei, Gold, HK Innovation Pharma, HK Tech, HK Dividend):

| # | Name | Code | BBG Ticker | Wind Ticker | Tracks |
|---|------|------|-----------|-------------|--------|
| 1 | 易方达中概互联ETF | 513050 | `513050 CH Equity` | `513050.SH` | China Internet |
| 2 | 国泰纳斯达克100ETF | 513100 | `513100 CH Equity` | `513100.SH` | NASDAQ-100 |
| 3 | 广发纳斯达克100ETF | 159941 | `159941 CH Equity` | `159941.SZ` | NASDAQ-100 |
| 4 | 博时标普500ETF | 513500 | `513500 CH Equity` | `513500.SH` | S&P 500 |
| 5 | 华夏恒生ETF | 159920 | `159920 CH Equity` | `159920.SZ` | HSI |
| 6 | 华夏纳斯达克100ETF | 513300 | `513300 CH Equity` | `513300.SH` | NASDAQ-100 |
| 7 | 南方标普500ETF | 513650 | `513650 CH Equity` | `513650.SH` | S&P 500 |
| 8 | 华宝港股创新药ETF | 513060 | `513060 CH Equity` | `513060.SH` | HK Innovation Pharma |
| 9 | 港股创新药ETF | 513120 | `513120 CH Equity` | `513120.SH` | HK Innovation Pharma |
| 10 | 易方达恒生科技ETF | 513010 | `513010 CH Equity` | `513010.SH` | HSTECH |
| 11 | 恒生科技ETF | 513130 | `513130 CH Equity` | `513130.SH` | HSTECH |
| 12 | 华夏恒生科技ETF | 513180 | `513180 CH Equity` | `513180.SH` | HSTECH |
| 13 | 广发中概互联ETF | 159605 | `159605 CH Equity` | `159605.SZ` | China Internet |
| 14 | 华安韩国KOSPI200ETF | 513030 | `513030 CH Equity` | `513030.SH` | KOSPI 200 |
| 15 | 日经ETF | 513520 | `513520 CH Equity` | `513520.SH` | Nikkei 225 |
| 16 | 易方达日经225ETF | 513000 | `513000 CH Equity` | `513000.SH` | Nikkei 225 |
| 17 | 嘉实黄金LOF | 160719 | `160719 CH Equity` | `160719.SZ` | Gold |
| 18 | 易方达黄金主题 | 161116 | `161116 CH Equity` | `161116.SZ` | Gold |
| 19 | 港股通红利ETF | 513090 | `513090 CH Equity` | `513090.SH` | HK Dividend |
| 20 | 纳斯达克科技ETF | 159509 | `159509 CH Equity` | `159509.SZ` | NASDAQ Tech |

## Wind Fields

Each fund fetched via `fetch_wsd_df(wind_ticker, fields="close,pre_close,nav,fund_scale", start, end)` where:
- `close` — latest market price
- `pre_close` — previous day close (for daily change)
- `nav` — latest NAV
- `fund_scale` — fund AUM in yuan (净值规模)

## UI Layout

Located as the 5th radio option "🇨🇳 QDII Funds" in `render_china_edb_tab()`.

### Section 1: Summary KPIs (4 columns)
- Total AUM tracked (¥B)
- Average premium/discount %
- # Funds in premium vs discount
- Largest daily AUM change (¥M)

### Section 2: Fund Table (sortable, with conditional formatting)
Columns: Code, Name, AUM (¥B), AUM Δ1D%, AUM Δ1W%, Premium %, Price, NAV, 1D Return %

- Green background for premium > 2%, red for discount < -2%
- AUM changes computed from historical series (7-day lookback from session cache)

### Section 3: Time-Series Charts
- **Fund selector** dropdown
- **Chart 1:** AUM history (line, ¥B)
- **Chart 2:** Premium history (line with z-score bands) — weekly rolling z-score, ±2 std bands
- **Chart 3:** Price vs NAV overlay (dual-axis line chart)

### Session Cache
Results stored in `st.session_state.qdii_cache = {fund_code: {history_df, fetched_at}}` to avoid refetching on every rerun. Cache TTL: 5 minutes.

## Data Computation

```python
def _compute_qdii_metrics(fund_data: dict) -> dict:
    # fund_data = {code, name, history_df (columns: close, pre_close, nav, fund_scale)}
    latest = history_df.iloc[-1]
    prev = history_df.iloc[-2] if len(history_df) > 1 else latest
    
    aum = latest.get('fund_scale', 0)
    aum_prev = prev.get('fund_scale', 0)
    aum_chg_1d = (aum - aum_prev) / aum_prev if aum_prev > 0 else 0
    aum_chg_1w = (aum - history_df['fund_scale'].iloc[-7]) / history_df['fund_scale'].iloc[-7] \
                 if len(history_df) >= 7 and history_df['fund_scale'].iloc[-7] > 0 else 0
    
    price = latest.get('close', 0)
    nav = latest.get('nav', 0)
    premium = (price - nav) / nav if nav > 0 else 0
    
    prev_close = latest.get('pre_close', 0)
    ret_1d = (price - prev_close) / prev_close if prev_close > 0 else 0
    
    return {code, name, aum, aum_chg_1d, aum_chg_1w, price, nav, premium, ret_1d}
```

## Files Changed

| File | Change |
|------|--------|
| `src/dashboard/equity_tab.py` | Add QDII fund universe table, fetch function, compute metrics, render in EDB tab's 5th view |
| `src/data/windpy_wrapper.py` | No changes needed (fetch_wsd_df already supports multi-field) |
| `jsons/universes.json` | (Optional) Add "QDII Funds" universe entry for future reuse |

## Error Handling

- If Wind returns empty DataFrame for a fund → show "No data" row, don't crash the tab
- If Wind terminal unavailable → show prominent error banner, hide table
- If some fields missing (e.g., nav or fund_scale) → compute what's available, show NaN for missing metrics
- Session cache miss on first load → fetch all 20 funds, show spinner (`st.spinner`)
- Individual fund fetch failure → log warning, continue with remaining funds

## Testing

No automated tests for this feature (requires live Wind terminal). Verify manually by:
1. Opening Equities → Wind EDB → QDII Funds view
2. Confirming all 20 funds render with data
3. Checking premium/discount calculations against known values
4. Verifying AUM history chart renders
5. Confirming sortable table columns work
6. Testing Wind offline scenario shows error banner gracefully
