# FX Volatility Tab Redesign (Sectioned Layout Pilot)

**Date:** 2026-06-21  
**Status:** Approved  

---

## Goal

Pilot the "sectioned layout" UI standard on 3 sub-tabs of `src/dashboard/fxvol_tab.py` (Vol Monitor, Vol-Carry, Correlation) and extract 3 shared helpers. The pattern is intended to be reusable when migrating the other 6 sub-tabs in follow-up work.

---

## Scope

### In scope
- `src/dashboard/fxvol_tab.py` — rewrite the 3 pilot sub-tabs; leave the other 6 unchanged
- `src/dashboard/fxvol_helpers.py` (new) — 3 shared utilities
- `src/risk/vol_analyzer.py` (or new file) — add `compute_corr_matrix(series_dict)` helper for the rewritten Correlation tab
- `tests/dashboard/test_fxvol_helpers.py` (new) — unit tests for the 3 helpers
- `tests/dashboard/test_fxvol_correlation.py` (new) — unit tests for the 4 correlation modes

### Out of scope
- Rewrite of Curve Structure, Vanilla Scanner, Macro Carry, Vol Cone, Microstructure, Crowded Trade (left for follow-up)
- Tab rename or migration to multipage
- Theme config.toml changes
- Caching TTL changes
- The other 36+ tabs in the dashboard

---

## Constraints

- Python 3.10, Streamlit 1.55, Plotly 5.x, pandas
- All `width='stretch'` deprecations fixed in the rewritten code paths
- No CSS injection (use Streamlit native `st.status`, `st.popover`, `st.segmented_control`, `st.metric`, `st.dataframe column_config`)
- Max function length 50 lines (project standard)
- No new dependencies

---

## New File: `src/dashboard/fxvol_helpers.py`

### `render_panel(title, compute_fn, render_fn, controls=None, panel_key="")`

Replaces the (refresh button + spinner + empty check) pattern. Wraps the compute step in a collapsed `st.status` that updates to `complete` on success or `error` on failure.

**Signature:**
```python
def render_panel(
    title: str,
    compute_fn: Callable[[], tuple[pd.DataFrame | None, str | None]],
    render_fn: Callable[[pd.DataFrame], None],
    controls: dict | None = None,
    panel_key: str = "",
) -> None:
```

**Behaviour:**
- If `controls` dict provided, render them inside an `st.popover("⚙️ Settings")` at the top of the panel
- Wrap `compute_fn()` in a `with st.status(f"Loading {title}…", expanded=False, state="running") as status:` block
- On exception: `status.update(state="error")`, call `st.error(f"{title} failed.")` and render `st.exception(e)` inside an `st.expander("Traceback", expanded=False)`
- On `(df, "no data message")`: `status.update(state="error")`, `st.warning(message)`, return
- On `(df, None)`: `status.update(state="complete")`, call `render_fn(df)`

### `styled_metric_row(metrics, columns=4)`

Renders a row of `st.metric` tiles with optional sparkline `chart_data`.

**Signature:**
```python
def styled_metric_row(
    metrics: list[tuple[str, str, str | None, list | None]],
    columns: int = 4,
) -> None:
```

`metrics` is a list of `(label, value, delta, series)` tuples. `series=None` means no sparkline.

**Behaviour:** Lay out `columns` tiles per row using `st.columns(columns)`, call `st.metric(label=..., value=..., delta=..., chart_data=series, chart_type="line")` in each.

### `format_dataframe(df, column_specs)`

Returns a `Styler` (or plain DataFrame if no specs match) with `column_config` applied.

**Signature:**
```python
def format_dataframe(
    df: pd.DataFrame,
    column_specs: dict[str, dict],
) -> "Styler | DataFrame":
```

**`column_specs` keys → column_config types:**
- `{"type": "number", "format": "%.2f"}` → `st.column_config.NumberColumn(format=...)`
- `{"type": "percent", "format": "%.1f%%"}` → `st.column_config.NumberColumn(format=...)` (Streamlit has no separate percent type; format string handles it)
- `{"type": "progress", "min": -3, "max": 3, "format": "%.2f"}` → `st.column_config.ProgressColumn(min_value=..., max_value=..., format=...)`
- `{"type": "sparkline", "width": "small"}` → `st.column_config.LineChartColumn(width=..., y_min=..., y_max=...)`
- `{"type": "text", "label": "New Label", "help": "..."}` → `st.column_config.TextColumn(label=..., help=...)`
- `{"type": "color", "format": "%.2f", "color_scale": "RdYlGn"}` → `st.column_config.NumberColumn` with future extension point (not implemented in v1; logged warning if encountered)

Unknown column names in `column_specs` are silently ignored (Pandas Styler accepts extra columns). Unknown `type` values raise `ValueError` during development.

**Returns:** `df.style` if any spec matched, else `df` (so callers can use either).

---

## New file: `src/dashboard/fxvol_correlation.py`

One generic correlation helper plus four thin series-builder functions, one per mode.

### `compute_corr_matrix(series_dict, lookback=252) -> (df_long, df_pivot)`

The single math function. Takes any dict of `{name: pd.Series}` and returns the standard correlation result.

**Signature:**
```python
@st.cache_data(ttl=1800, show_spinner=False)
def compute_corr_matrix(
    series_dict: dict[str, pd.Series],
    lookback: int = 252,
) -> tuple[pd.DataFrame, pd.DataFrame]:
```

**Returns:** `(df_long, df_pivot)` where:
- `df_long` has columns: `Pair 1, Pair 2, Hist Corr, Corr 30d, Corr 60d, Corr 90d, 90d Z-score`
- `df_pivot` is the N×N matrix indexed by name (pair or "pair_tenor" for FwdVol mode)

**Math:**
1. Convert all series to a single DataFrame aligned on the date index (inner join on dates with valid data for all series)
2. Compute `pct_change().dropna()` once — we correlate **vol changes**, not vol levels (correlating levels is contaminated by co-movement within the same vol regime)
3. Full-period correlation → `Hist Corr`
4. Rolling correlations at 30d / 60d / 90d windows
5. Z-score: `(Corr_90d − rolling_mean(252d)) / rolling_std(252d)` per pair
6. Pivot to N×N for the heatmap

**Raises:** `ValueError("Need at least 2 series for correlation.")` if `len(series_dict) < 2`.

### Series builders (one per mode)

These are 5-10 line functions that shape data into a `dict[str, pd.Series]` and hand off to `compute_corr_matrix`. They contain zero math — just data plumbing.

```python
def _rv_series(pairs: list[str], lookback: int) -> dict[str, pd.Series]:
    """1-month realized vol series per pair, from cached_fetch_realized_vol."""
    rv = cached_fetch_realized_vol(pairs, [1], lookback)
    return {p: rv[1][p] for p in pairs if p in rv[1].columns}

def _iv_series(pairs: list[str], tenor: int, lookback: int) -> dict[str, pd.Series]:
    """Implied vol series per pair at the chosen tenor."""
    iv = cached_fetch_implied_vol(pairs, [tenor], lookback)
    return {p: iv[tenor][p] for p in pairs if p in iv[tenor].columns}

def _fwdvol_series(pairs: list[str], tenors: list[int], lookback: int) -> dict[str, pd.Series]:
    """One series per (pair, tenor) tuple. Keys are e.g. "EURUSD_3M".
    Term structure co-movement is preserved by treating each tenor as its own series.
    """
    cv = cached_fetch_curve_structure(pairs, tenors, lookback)
    return {
        f"{p}_{t}M": cv.loc[(cv.pair == p) & (cv.tenor == t), "implied_vol"]
        for p in pairs for t in tenors
    }

def _cross_uni_series(pairs_a: list[str], pairs_b: list[str], lookback: int) -> dict[str, pd.Series]:
    """One big series_dict spanning both universe pair lists. Uses RV as the canonical series."""
    s = _rv_series(pairs_a, lookback)
    s.update(_rv_series(pairs_b, lookback))
    return s
```

### Tab dispatch

The Correlation tab's `_compute` becomes:

```python
def _compute():
    if mode == "Realized Vol":
        s = _rv_series(sel_pairs, corr_lookback)
    elif mode == "Implied Vol":
        s = _iv_series(sel_pairs, iv_tenor, corr_lookback)
    elif mode == "Forward Vol":
        s = _fwdvol_series(sel_pairs, fv_tenors, corr_lookback)
    else:  # Cross-Universe
        s = _cross_uni_series(sel_pairs, pairs_b, corr_lookback)
    if len(s) < 2:
        return None, f"Need at least 2 series for correlation, got {len(s)}."
    return compute_corr_matrix(s, corr_lookback)
```

Adding a 5th mode later (e.g. "Carry correlation", "Basis correlation") is now: one new `_xxx_series` builder + one branch in the dispatch. No new math.

---

## Rewritten sub-tabs

### Vol Monitor

**New UI structure:**

```python
with vol_tabs[0]:
    controls = {
        "tenor": st.selectbox("Tenor", [1,2,3,6,9,12,18,24], index=0, format_func=lambda x: f"{x}M", key="fxvol_mon_tenor"),
    }
    
    def _compute():
        imp = cached_fetch_implied_vol(sel_pairs, [controls["tenor"]], lookback)
        hist = cached_fetch_realized_vol(sel_pairs, [controls["tenor"]], lookback)
        if imp.get(controls["tenor"], pd.DataFrame()).empty:
            return None, f"No {controls['tenor']}M data for selected pairs."
        df = _build_mon_dataframe(imp, hist, sel_pairs, controls["tenor"])
        if df.empty:
            return None, "Insufficient data for monitor table."
        return df, None
    
    def _render(df):
        # styled_metric_row for the most-extreme Z-score pair
        if "252d Z-score" in df.columns:
            extreme = df.dropna(subset=["252d Z-score"]).sort_values("252d Z-score", key=abs, ascending=False).iloc[0]
            styled_metric_row([
                (f"Most Extreme: {extreme['Pair']}", 
                 f"Z={extreme['252d Z-score']:.2f}", 
                 f"IV-HV={extreme['Diff (IV-HV)']:.2f}", 
                 None),
                ("Mean IV", f"{df['Implied V'].mean():.2f}", None, None),
                ("Mean HV", f"{df['Hist V'].mean():.2f}", None, None),
                ("Pairs Above |Z|>2", f"{(df['252d Z-score'].abs() > 2).sum()}", None, None),
            ], columns=4)
        
        # Two-column: table + Z-score bar
        left, right = st.columns([1.2, 1])
        with left:
            st.dataframe(
                format_dataframe(df, {
                    "Pair": {"type": "text"},
                    "Implied V": {"type": "number", "format": "%.2f"},
                    "Hist V":    {"type": "number", "format": "%.2f"},
                    "Diff (IV-HV)": {"type": "number", "format": "%+.2f"},
                    "70d Z-score":  {"type": "progress", "min": -3, "max": 3, "format": "%+.2f"},
                    "252d Z-score": {"type": "progress", "min": -3, "max": 3, "format": "%+.2f"},
                }),
                hide_index=True, width="stretch",
            )
        with right:
            _plot_z_bars(df, controls["tenor"])
        
        # Per-pair chart (unchanged)
        pair_chart = st.selectbox("Chart pair", sel_pairs, key="fxvol_mon_pair")
        _plot_iv_hv_chart(imp, hist, pair_chart, controls["tenor"])
    
    render_panel("Vol Monitor", _compute, _render, controls=controls, panel_key="vol_mon")
```

### Vol-Carry

**New UI structure:**

```python
with vol_tabs[2]:
    controls = {
        "tenor": st.selectbox("Tenor", [1,2,3,6,9], index=2, key="fxvol_carry_tenor"),
    }
    
    def _compute():
        df = analyzer.compute_vol_carry(sel_pairs, tenor=controls["tenor"], lookback=lookback)
        if df.empty:
            return None, "No carry data for selected pairs/tenor."
        return df, None
    
    def _render(df):
        # styled_metric_row at the top
        styled_metric_row([
            ("Highest Carry", f"{df['Static Carry (bps)'].max():.1f} bps",
             df.loc[df['Static Carry (bps)'].idxmax(), 'Pair'], None),
            ("Lowest Carry", f"{df['Static Carry (bps)'].min():.1f} bps",
             df.loc[df['Static Carry (bps)'].idxmin(), 'Pair'], None),
            ("Mean Vol-Carry", f"{df['Vol-Carry Ratio'].mean():.2f}", None, None),
            ("Pairs |Z|>1.5", f"{(df['Z-Score Static Carry'].abs() > 1.5).sum()}", None, None),
        ], columns=4)
        
        st.dataframe(
            format_dataframe(df, {
                "Static Carry (bps)":   {"type": "number", "format": "%+.1f"},
                "Vol-Carry Ratio":      {"type": "number", "format": "%.2f"},
                "Z-Score Static Carry": {"type": "progress", "min": -3, "max": 3, "format": "%+.2f"},
                "Z-Score Vol-Carry":    {"type": "progress", "min": -3, "max": 3, "format": "%+.2f"},
            }),
            hide_index=True, width="stretch",
        )
        
        # Existing vol-carry scatter (unchanged)
        _plot_vol_carry_scatter(df, controls["tenor"])
    
    render_panel("Vol-Carry", _compute, _render, controls=controls, panel_key="vol_carry")
    
    # Vol-Carry Correlation sub-section (unchanged but uses format_dataframe)
    st.divider()
    st.subheader("Vol-Carry Correlation")
    # ... existing code, but with format_dataframe for the table
```

### Correlation (rewritten, 4 modes)

**New UI structure:**

```python
with vol_tabs[3]:
    # Mode selector at the top
    mode = st.segmented_control(
        "Correlation Mode",
        options=["Realized Vol", "Implied Vol", "Forward Vol", "Cross-Universe"],
        default="Realized Vol",
        key="fxvol_corr_mode",
    )
    
    # Cross-universe picker (only shown for Cross-Universe mode)
    if mode == "Cross-Universe":
        with st.popover("⚙️ Cross-Universe Settings", expanded=True):
            other_unis = [u for u in get_available_fx_universes() if u not in sel_unis]
            other_uni = st.selectbox("Second universe", other_unis, key="fxvol_corr_uni2")
            pairs_b = load_fx_pairs_from_universes([other_uni]) if other_uni else []
    
    # Lookback in a popover
    with st.popover("⚙️ Settings", expanded=False):
        corr_lookback = st.slider("Lookback (days)", 60, 500, 252, key="fxvol_corr_lb")
        if mode == "Implied Vol":
            iv_tenor = st.selectbox("IV tenor", [1,2,3,6,9,12], index=0, format_func=lambda x: f"{x}M", key="fxvol_corr_iv_t")
        elif mode == "Forward Vol":
            fv_tenors = st.multiselect("Tenors (months)", [1,2,3,6,9,12,18,24], default=[1,3,6,12], key="fxvol_corr_fv_t")
    
    def _compute():
        if mode == "Realized Vol":
            return corr_matrix_rv(sel_pairs, corr_lookback)
        elif mode == "Implied Vol":
            return corr_matrix_iv(sel_pairs, iv_tenor, corr_lookback)
        elif mode == "Forward Vol":
            return corr_matrix_fwdvol(sel_pairs, fv_tenors, corr_lookback)
        else:  # Cross-Universe
            return corr_matrix_cross_universe(sel_pairs, pairs_b, corr_lookback)
    
    def _render(result):
        df_corr, corr_pivot = result
        # Existing heatmap
        _plot_corr_heatmap(corr_pivot)
        # Existing Z-score table, now with format_dataframe
        st.dataframe(
            format_dataframe(df_corr, {
                "90d Z-score": {"type": "progress", "min": -3, "max": 3, "format": "%+.2f"},
            }),
            hide_index=True, width="stretch",
        )
        # Existing Z-score bar chart
        _plot_corr_z_bars(df_corr)
    
    render_panel(f"Correlation — {mode}", _compute, _render, panel_key="corr")
```

---

## File map

| File | Action |
|------|--------|
| `src/dashboard/fxvol_tab.py` | Rewrite 3 sub-tabs (Vol Monitor, Vol-Carry, Correlation); keep other 6 untouched |
| `src/dashboard/fxvol_helpers.py` | Create (3 helper functions) |
| `src/dashboard/fxvol_correlation.py` | Create (1 generic `compute_corr_matrix` + 4 series-builder functions) |
| `src/risk/vol_analyzer.py` | No change — `compute_corr_matrix` lives in `fxvol_correlation.py` |
| `tests/dashboard/test_fxvol_helpers.py` | Create (8 tests) |
| `tests/dashboard/test_fxvol_correlation.py` | Create (4 tests) |

---

## Caching

- `cached_fetch_implied_vol` and `cached_fetch_realized_vol` already exist (1h TTL) — reuse
- New: `cached_fetch_curve_structure(pairs, tenors, lookback)` (1h TTL) for Forward Vol mode
- New: `cached_corr_matrix(pairs, mode, params_hash, lookback)` (30 min TTL) — wraps all 4 modes with a stable hash of mode-specific params

---

## Error handling

- `render_panel` collapses `st.status` to show only the running → complete (or running → error) transition
- On compute exception: `status.update(state="error")` + `st.error("...")` + `st.exception(e)` inside an `st.expander("Traceback", expanded=False)`
- On empty result: `status.update(state="error")` + `st.warning("No data for ...")`, no `st.exception`
- All exceptions are logged via `logger.exception("panel %s failed", panel_key)` for the dashboard log

---

## Testing requirements

**`tests/dashboard/test_fxvol_helpers.py`:**
- 3 tests for `format_dataframe` (number column, progress column, sparkline)
- 1 test for `format_dataframe` ignoring unknown column names
- 3 tests for `render_panel` (success path, exception path, empty-result path)
- 1 test for `styled_metric_row` (correct number of `st.metric` calls for given inputs)

**`tests/dashboard/test_fxvol_correlation.py`:**
- 4 tests for `compute_corr_matrix`:
  - 2 perfectly correlated series → corr = 1.0
  - 2 perfectly anti-correlated series → corr = -1.0
  - 2 uncorrelated random series → corr ≈ 0
  - fewer than 2 series → raises `ValueError`
- 4 tests for the series builders (`_rv_series`, `_iv_series`, `_fwdvol_series`, `_cross_uni_series`) — each test feeds a mocked `cached_fetch_*` return and asserts the shape of the resulting `dict[str, pd.Series]`
- Use `pd.DataFrame` mocks, not real DB

**Manual smoke tests (no unit):**
- Open FX Vol tab in dashboard
- Verify `st.status` shows running → complete, no expansion
- Verify Z-scores render as progress bars
- Verify sparklines (where applicable) appear in table cells
- Trigger empty-data condition → status goes to error, warning shown, no exception expander
- Trigger exception (mock by selecting invalid pair) → status goes to error, `st.exception` available behind expander
- Verify all `width='stretch'` deprecation warnings for FX Vol tab are gone

---

## Rollout

1. Build helpers first (TDD)
2. Build correlation modes second (TDD)
3. Refactor each of the 3 pilot tabs in order: Vol Monitor → Vol-Carry → Correlation
4. Each tab refactor is one commit, no combined "rewrite all 3" commit
5. After all 3 are done, run full test suite + dashboard smoke test
6. Document the sectioned layout pattern in `docs/patterns/sectioned-layout.md` so other tabs can be migrated to it later (out of scope for the implementation, but the doc structure is referenced here)
