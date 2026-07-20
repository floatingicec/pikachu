# QDII Fund AUM & Premium Tracking — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a QDII fund AUM/premium tracking view as the 5th radio option in the existing Wind EDB Analytics tab under Equities.

**Architecture:** The QDII fund universe (20 funds) and a fetch function live in `equity_tab.py`. On view selection, a `_fetch_all_qdii()` function calls `windpy_wrapper.fetch_wsd_df()` for each fund in a loop, computes metrics (AUM, premium, changes), and stores results in `st.session_state.qdii_cache`. Three sections render: summary KPIs, sortable table, and time-series charts for a selected fund.

**Tech Stack:** Streamlit, Plotly, pandas, numpy, Wind WSD (via existing subprocess wrapper `windpy_wrapper.py`)

## Global Constraints

- Must reuse existing `_wind_edb_indicator` / `windpy_wrapper.fetch_wsd_df` patterns
- No new dependencies
- Session-state cache to avoid re-fetch on every Streamlit rerun
- All logic contained in `src/dashboard/equity_tab.py` (no new files)
- Premium = `(close - nav) / nav`. AUM = `fund_scale` field from Wind

---

## Task 1: Add QDII fund universe + fetch function to `equity_tab.py`

**Files:** `src/dashboard/equity_tab.py`

**Changes:**
Add the following after the existing `_safe_strip` function (line ~71):

```python
# ── QDII Fund Universe ──────────────────────────────────────────────
_QDII_FUNDS = [
    ("513050", "中概互联ETF",  "513050.SH", "China Internet"),
    ("513100", "纳斯达克100ETF", "513100.SH", "NASDAQ-100"),
    ("159941", "纳斯达克100ETF", "159941.SZ", "NASDAQ-100"),
    ("513500", "标普500ETF",   "513500.SH", "S&P 500"),
    ("159920", "恒生ETF",      "159920.SZ", "HSI"),
    ("513300", "纳斯达克100ETF", "513300.SH", "NASDAQ-100"),
    ("513650", "标普500ETF",   "513650.SH", "S&P 500"),
    ("513060", "港股创新药ETF", "513060.SH", "HK Innovation Pharma"),
    ("513120", "港股创新药ETF", "513120.SH", "HK Innovation Pharma"),
    ("513010", "恒生科技ETF",  "513010.SH", "HSTECH"),
    ("513130", "恒生科技ETF",  "513130.SH", "HSTECH"),
    ("513180", "恒生科技ETF",  "513180.SH", "HSTECH"),
    ("159605", "中概互联ETF",  "159605.SZ", "China Internet"),
    ("513030", "KOSPI200ETF",  "513030.SH", "KOSPI 200"),
    ("513520", "日经ETF",      "513520.SH", "Nikkei 225"),
    ("513000", "日经225ETF",   "513000.SH", "Nikkei 225"),
    ("160719", "黄金LOF",      "160719.SZ", "Gold"),
    ("161116", "黄金主题",     "161116.SZ", "Gold"),
    ("513090", "港股通红利ETF","513090.SH", "HK Dividend"),
    ("159509", "纳斯达克科技ETF","159509.SZ", "NASDAQ Tech"),
]

def _fetch_all_qdii(start_date, end_date) -> pd.DataFrame:
    """Fetch WSD data (close,pre_close,nav,fund_scale) for all 20 QDII funds.
    
    Returns a DataFrame with columns:
        code, name, track, close, pre_close, nav, fund_scale,
        aum_cny_b, premium_pct, ret_1d_pct, aum_chg_1d_pct, aum_chg_1w_pct
    """
    results = []
    progress_bar = None
    try:
        progress_bar = st.progress(0, text="Fetching QDII fund data from Wind...")
        from src.data.windpy_wrapper import fetch_wsd_df

        for i, (code, name, wind_ticker, track) in enumerate(_QDII_FUNDS):
            df = fetch_wsd_df(wind_ticker, "close,pre_close,nav,fund_scale", start_date, end_date)
            if df is None or df.empty:
                results.append({
                    "code": code, "name": name, "track": track,
                    "close": None, "pre_close": None, "nav": None,
                    "fund_scale": 0, "aum_cny_b": 0,
                    "premium_pct": None, "ret_1d_pct": None,
                    "aum_chg_1d_pct": None, "aum_chg_1w_pct": None,
                    "_history": pd.DataFrame(),
                })
                continue

            latest = df.iloc[-1]
            close_v = latest.get("close", 0) or 0
            pre_close_v = latest.get("pre_close", 0) or 0
            nav_v = latest.get("nav", 0) or 0
            fund_scale = latest.get("fund_scale", 0) or 0

            aum_cny_b = fund_scale / 1e8
            premium_pct = ((close_v - nav_v) / nav_v * 100) if nav_v and nav_v > 0 else None
            ret_1d_pct = ((close_v - pre_close_v) / pre_close_v * 100) if pre_close_v and pre_close_v > 0 else None

            aum_chg_1d_pct = None
            aum_chg_1w_pct = None
            if len(df) >= 2 and "fund_scale" in df.columns:
                prev_scale = df["fund_scale"].iloc[-2] or 0
                if prev_scale > 0:
                    aum_chg_1d_pct = ((fund_scale - prev_scale) / prev_scale) * 100
            if len(df) >= 7 and "fund_scale" in df.columns:
                week_scale = df["fund_scale"].iloc[-7] or 0
                if week_scale > 0:
                    aum_chg_1w_pct = ((fund_scale - week_scale) / week_scale) * 100

            results.append({
                "code": code, "name": name, "track": track,
                "close": close_v, "pre_close": pre_close_v, "nav": nav_v,
                "fund_scale": fund_scale, "aum_cny_b": round(aum_cny_b, 2),
                "premium_pct": round(premium_pct, 2) if premium_pct is not None else None,
                "ret_1d_pct": round(ret_1d_pct, 2) if ret_1d_pct is not None else None,
                "aum_chg_1d_pct": round(aum_chg_1d_pct, 2) if aum_chg_1d_pct is not None else None,
                "aum_chg_1w_pct": round(aum_chg_1w_pct, 2) if aum_chg_1w_pct is not None else None,
                "_history": df,
            })
            progress_bar.progress((i + 1) / len(_QDII_FUNDS))

        return pd.DataFrame(results)

    finally:
        if progress_bar:
            progress_bar.empty()
```

**Steps:**
1. Open `src/dashboard/equity_tab.py`
2. After the `_safe_strip` function (ends ~line 71), insert the `_QDII_FUNDS` list and `_fetch_all_qdii` function
3. Run `python -c "import ast; ast.parse(open('src/dashboard/equity_tab.py').read()); print('OK')"` to verify syntax

---

## Task 2: Add the QDII view renderer

**Files:** `src/dashboard/equity_tab.py`

**Changes:**
Add a `render_qdii_funds_tab()` function after the existing `render_china_edb_tab()` (after ~line 224):

```python
def render_qdii_funds_tab():
    st.markdown("#### 🇨🇳 China QDII Fund AUM & Premium Monitor")
    st.caption("Top 20 QDII ETFs/LOFs by AUM and turnover. Data sourced from Wind WSD (fund_scale, nav, close).")

    # ── Session cache ─────────────────────────────────────────────
    cache_key = "qdii_cache"
    now = _dt.datetime.now()
    cache_ttl = 300  # 5 minutes

    if cache_key not in st.session_state:
        st.session_state[cache_key] = {"df": None, "fetched_at": None}

    cached = st.session_state[cache_key]
    needs_fetch = (
        cached["df"] is None
        or cached["fetched_at"] is None
        or (now - cached["fetched_at"]).total_seconds() > cache_ttl
    )

    if needs_fetch:
        end_d = now
        start_d = end_d - _dt.timedelta(days=30)
        df = _fetch_all_qdii(start_d, end_d)
        st.session_state[cache_key] = {"df": df, "fetched_at": now}
    else:
        df = cached["df"]

    if df is None or df.empty:
        st.error("Could not fetch QDII fund data. Is Wind running?")
        return

    # ── Section 1: Summary KPIs ───────────────────────────────────
    total_aum = df["aum_cny_b"].sum()
    valid_premium = df["premium_pct"].dropna()
    avg_premium = valid_premium.mean()
    in_premium = (valid_premium > 0).sum()
    in_discount = (valid_premium < 0).sum()
    aum_chg_col = df["aum_chg_1d_pct"].dropna()
    max_chg = aum_chg_col.max() if not aum_chg_col.empty else 0

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total AUM Tracked", f"¥{total_aum:.1f}B")
    k2.metric("Avg Premium", f"{avg_premium:.2f}%" if not pd.isna(avg_premium) else "N/A",
              delta=f"{in_premium}P / {in_discount}D" if in_premium or in_discount else None)
    k3.metric("Funds in Premium", f"{in_premium}")
    k4.metric("Largest 1D AUM Δ", f"{max_chg:.2f}%")

    # ── Section 2: Fund Table ─────────────────────────────────────
    st.markdown("**Fund Overview**")
    display_cols = {
        "code": "Code", "name": "Name", "track": "Tracks",
        "aum_cny_b": "AUM (¥B)", "aum_chg_1d_pct": "AUM Δ1D%",
        "aum_chg_1w_pct": "AUM Δ1W%", "premium_pct": "Premium%",
        "close": "Price", "nav": "NAV", "ret_1d_pct": "1D Return%"
    }
    display_df = df[list(display_cols.keys())].copy()
    display_df.rename(columns=display_cols, inplace=True)

    def _color_premium(val):
        if pd.isna(val):
            return ""
        if val > 2:
            return "background-color: #d4edda; color: #155724"  # green for high premium
        if val < -2:
            return "background-color: #f8d7da; color: #721c24"  # red for deep discount
        return ""

    styled = display_df.style.format({
        "AUM (¥B)": "{:.2f}",
        "AUM Δ1D%": "{:+.2f}%",
        "AUM Δ1W%": "{:+.2f}%",
        "Premium%": "{:+.2f}%",
        "Price": "{:.4f}",
        "NAV": "{:.4f}",
        "1D Return%": "{:+.2f}%",
    }, na_rep="-").applymap(_color_premium, subset=["Premium%"])

    st.dataframe(styled, width="stretch", height=480)

    # ── Section 3: Time-Series Charts ─────────────────────────────
    st.markdown("**Fund History Explorer**")
    fund_codes = df["code"].tolist()
    selected = st.selectbox("Select Fund", fund_codes,
                            format_func=lambda c: f"{c} - {df[df['code']==c]['name'].values[0]}")

    row = df[df["code"] == selected].iloc[0]
    hist = row.get("_history", pd.DataFrame())
    if hist is not None and not hist.empty:
        tab1, tab2, tab3 = st.tabs(["AUM History", "Premium History", "Price vs NAV"])

        with tab1:
            if "fund_scale" in hist.columns:
                fig1 = go.Figure()
                fig1.add_trace(go.Scatter(
                    x=hist.index, y=hist["fund_scale"] / 1e8,
                    mode="lines", name="AUM (¥B)", line=dict(color="royalblue")
                ))
                fig1.update_layout(title=f"AUM History — {selected}", height=360,
                                   yaxis_title="AUM (¥B)", template="plotly_white")
                st.plotly_chart(fig1, width="stretch")

        with tab2:
            if "close" in hist.columns and "nav" in hist.columns:
                premium_hist = (hist["close"] - hist["nav"]) / hist["nav"] * 100
                mean_p = premium_hist.mean()
                std_p = premium_hist.std()
                fig2 = go.Figure()
                fig2.add_trace(go.Scatter(
                    x=premium_hist.index, y=premium_hist.values,
                    mode="lines", name="Premium%", line=dict(color="darkorange")
                ))
                fig2.add_hline(y=mean_p + 2 * std_p, line_dash="dash", line_color="red",
                               annotation_text="+2σ")
                fig2.add_hline(y=mean_p, line_dash="dot", line_color="gray",
                               annotation_text="Mean")
                fig2.add_hline(y=mean_p - 2 * std_p, line_dash="dash", line_color="green",
                               annotation_text="-2σ")
                fig2.update_layout(title=f"Premium/Discount History — {selected}", height=360,
                                   yaxis_title="Premium %", template="plotly_white")
                st.plotly_chart(fig2, width="stretch")

        with tab3:
            if "close" in hist.columns and "nav" in hist.columns:
                fig3 = go.Figure()
                fig3.add_trace(go.Scatter(
                    x=hist.index, y=hist["close"], mode="lines",
                    name="Price", line=dict(color="forestgreen")
                ))
                fig3.add_trace(go.Scatter(
                    x=hist.index, y=hist["nav"], mode="lines",
                    name="NAV", line=dict(color="crimson", dash="dot")
                ))
                fig3.update_layout(title=f"Price vs NAV — {selected}", height=360,
                                   yaxis_title="Value", template="plotly_white")
                st.plotly_chart(fig3, width="stretch")
    else:
        st.info("No historical data available for this fund.")
```

**Steps:**
1. Open `src/dashboard/equity_tab.py`
2. After `render_china_edb_tab()` (ends ~line 224), insert the `render_qdii_funds_tab()` function

---

## Task 3: Wire the new view into the EDB tab's radio + tab selector

**Files:** `src/dashboard/equity_tab.py`

**Changes:**
In `render_china_edb_tab()`, change the radio options line:

```python
# Line ~85, change from:
edb_tabs = st.radio(
    "Analytics View",
    ["Stock Connect Flows", "Credit Impulse & Macro", "High-Frequency Industry", "A-H Premium"],
    horizontal=True,
)

# To:
edb_tabs = st.radio(
    "Analytics View",
    ["Stock Connect Flows", "Credit Impulse & Macro", "High-Frequency Industry", "A-H Premium", "🇨🇳 QDII Funds"],
    horizontal=True,
)
```

Then add the routing at the end of `render_china_edb_tab()` (before the function ends ~line 224):

```python
# Add this after the existing A-H Premium elif block (line 222-223):
    elif edb_tabs == "🇨🇳 QDII Funds":
        render_qdii_funds_tab()
```

**Steps:**
1. Open `src/dashboard/equity_tab.py`
2. Modify the `st.radio` line to add the 5th option
3. Add the `elif` branch before the function ends

---

## Task 4: Add imports (if missing)

**Files:** `src/dashboard/equity_tab.py`

**Check:** The file already imports `plotly.graph_objects as go`, `st`, `pd`, `np`, `_dt`. No additional imports needed.

---

## Verification

No automated tests possible (requires Wind terminal). Manual verification:

1. Start Streamlit: `streamlit run src/dashboard/pikachu.py`
2. Navigate to **Equities Monitor → Wind EDB Analytics → 🇨🇳 QDII Funds**
3. Verify:
   - 4 KPI columns render at top with non-zero values
   - 20-row table renders with all columns sortable
   - Premium% column shows green/red conditional formatting
   - Fund selector works and shows history charts
   - AUM History, Premium History, Price vs NAV tabs each render
   - Premium History shows ±2σ bands
4. Refresh page — should load from cache (no refetch)
5. Wait 5+ min and refresh — should refetch from Wind
