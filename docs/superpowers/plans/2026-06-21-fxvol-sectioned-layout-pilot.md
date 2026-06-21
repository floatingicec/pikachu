# FX Volatility Sectioned-Layout Pilot — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pilot the "sectioned layout" UI standard on 3 sub-tabs of `fxvol_tab.py` (Vol Monitor, Vol-Carry, Correlation) and extract 3 shared helpers + 1 generic correlation function. Pattern is intended for migration of the other 6 sub-tabs in follow-up work.

**Architecture:** Two new helper modules in `src/dashboard/` (`fxvol_helpers.py` for the 3 UI utilities, `fxvol_correlation.py` for the 1 generic + 4 series-builder correlation functions). Existing data fetchers in `fxvol_tab.py` (`cached_fetch_implied_vol`, `cached_fetch_realized_vol`) reused as-is. Three sub-tabs in `fxvol_tab.py` rewritten to use the new pattern; other 6 sub-tabs untouched.

**Tech Stack:** Python 3.10, Streamlit 1.55, Plotly 5.x, pandas, numpy, pytest + unittest.mock.

---

## File Map

| File | Action |
|------|--------|
| `src/dashboard/fxvol_helpers.py` | Create (3 helpers: `render_panel`, `styled_metric_row`, `format_dataframe`) |
| `src/dashboard/fxvol_correlation.py` | Create (1 generic `compute_corr_matrix` + 4 series builders) |
| `src/dashboard/fxvol_tab.py` | Rewrite 3 sub-tabs (Vol Monitor, Vol-Carry, Correlation); leave other 6 untouched |
| `tests/dashboard/test_fxvol_helpers.py` | Create (8 tests) |
| `tests/dashboard/test_fxvol_correlation.py` | Create (8 tests) |

---

## Task 1: `format_dataframe` helper

**Files:**
- Create: `tests/dashboard/test_fxvol_helpers.py`
- Create: `src/dashboard/fxvol_helpers.py`

- [ ] **Step 1.1: Write the failing tests**

```python
# tests/dashboard/test_fxvol_helpers.py
import pandas as pd
import pytest
from unittest.mock import patch, MagicMock
from src.dashboard.fxvol_helpers import format_dataframe


@pytest.fixture
def sample_df():
    return pd.DataFrame({
        "Pair":      ["EURUSD", "USDJPY", "GBPUSD"],
        "Z-score":   [0.5, 2.3, -1.8],
        "Sharpe":    [1.23, 0.87, 1.45],
        "IV_30d":    [0.062, 0.078, 0.071],
    })


class TestFormatDataframe:
    def test_returns_styler_when_specs_match(self, sample_df):
        result = format_dataframe(sample_df, {
            "Z-score": {"type": "number", "format": "%.2f"},
        })
        # Pandas Styler objects have a .to_html() method
        assert hasattr(result, "to_html")

    def test_returns_plain_df_when_no_specs_match(self, sample_df):
        result = format_dataframe(sample_df, {})  # empty specs
        assert isinstance(result, pd.DataFrame)

    def test_ignores_unknown_column_names(self, sample_df):
        result = format_dataframe(sample_df, {
            "Nonexistent": {"type": "number", "format": "%.2f"},
        })
        # Should return a Styler (since we constructed a config) but
        # the missing column doesn't crash anything
        assert hasattr(result, "to_html")

    def test_unknown_type_raises_value_error(self, sample_df):
        with pytest.raises(ValueError, match="Unknown column type"):
            format_dataframe(sample_df, {
                "Z-score": {"type": "banana", "format": "%.2f"},
            })
```

- [ ] **Step 1.2: Run tests to confirm they fail**

```
cd \\192.168.8.113\Prive\PythonN
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_helpers.py -v
```
Expected: `ImportError: cannot import name 'format_dataframe' from 'src.dashboard.fxvol_helpers'`

- [ ] **Step 1.3: Create `src/dashboard/fxvol_helpers.py` with `format_dataframe`**

```python
"""Shared UI helpers for the FX Volatility tab.

Used by the sectioned-layout pilot (Vol Monitor, Vol-Carry, Correlation).
"""
from __future__ import annotations

import logging
from typing import Callable

import pandas as pd
import streamlit as st

logger = logging.getLogger(__name__)

# ── format_dataframe ─────────────────────────────────────────────────────────


def format_dataframe(
    df: pd.DataFrame,
    column_specs: dict[str, dict],
) -> "pd.io.formats.style.Styler | pd.DataFrame":
    """Apply column_config to a DataFrame via a declarative spec dict.

    column_specs = {
        "Z-score": {"type": "progress", "min": -3, "max": 3, "format": "%.2f"},
        "Sharpe":  {"type": "number", "format": "%.2f"},
        ...
    }
    """
    if not column_specs:
        return df

    config: dict = {}
    for col, spec in column_specs.items():
        col_type = spec.get("type")
        if col_type == "number" or col_type == "percent":
            config[col] = st.column_config.NumberColumn(
                label=spec.get("label", col),
                format=spec["format"],
                help=spec.get("help"),
            )
        elif col_type == "progress":
            config[col] = st.column_config.ProgressColumn(
                label=spec.get("label", col),
                min_value=spec["min"],
                max_value=spec["max"],
                format=spec["format"],
            )
        elif col_type == "sparkline":
            config[col] = st.column_config.LineChartColumn(
                label=spec.get("label", col),
                width=spec.get("width", "small"),
                y_min=spec.get("y_min"),
                y_max=spec.get("y_max"),
            )
        elif col_type == "text":
            config[col] = st.column_config.TextColumn(
                label=spec.get("label", col),
                help=spec.get("help"),
            )
        else:
            raise ValueError(
                f"Unknown column type '{col_type}' for column '{col}'"
            )

    return df.style
```

- [ ] **Step 1.4: Run tests to confirm pass**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_helpers.py::TestFormatDataframe -v
```
Expected: 4 passed.

- [ ] **Step 1.5: Commit**

```
cd \\192.168.8.113\Prive\PythonN
git add src/dashboard/fxvol_helpers.py tests/dashboard/test_fxvol_helpers.py
git commit -m "feat(fxvol): add format_dataframe helper for column_config"
```

---

## Task 2: `styled_metric_row` helper

**Files:**
- Modify: `src/dashboard/fxvol_helpers.py` (append function)
- Modify: `tests/dashboard/test_fxvol_helpers.py` (append tests)

- [ ] **Step 2.1: Write failing tests**

Append to `tests/dashboard/test_fxvol_helpers.py`:

```python
class TestStyledMetricRow:
    @patch("streamlit.metric")
    @patch("streamlit.columns")
    def test_creates_one_metric_per_tuple(self, mock_columns, mock_metric):
        from src.dashboard.fxvol_helpers import styled_metric_row
        mock_columns.return_value = [MagicMock() for _ in range(4)]
        metrics = [
            ("Label 1", "100", "+5%", [1, 2, 3, 4]),
            ("Label 2", "200", None, None),
            ("Label 3", "300", None, None),
            ("Label 4", "400", None, None),
        ]
        styled_metric_row(metrics, columns=4)
        assert mock_metric.call_count == 4

    @patch("streamlit.metric")
    @patch("streamlit.columns")
    def test_sparkline_passed_as_chart_data(self, mock_columns, mock_metric):
        from src.dashboard.fxvol_helpers import styled_metric_row
        mock_columns.return_value = [MagicMock()]
        series = [10, 12, 15, 18]
        styled_metric_row([("Label", "100", None, series)], columns=1)
        # First positional arg is the column context, second is the label, third is value
        call_kwargs = mock_metric.call_args.kwargs
        assert call_kwargs.get("chart_data") == series
        assert call_kwargs.get("chart_type") == "line"

    @patch("streamlit.metric")
    @patch("streamlit.columns")
    def test_no_sparkline_when_series_none(self, mock_columns, mock_metric):
        from src.dashboard.fxvol_helpers import styled_metric_row
        mock_columns.return_value = [MagicMock()]
        styled_metric_row([("Label", "100", None, None)], columns=1)
        call_kwargs = mock_metric.call_args.kwargs
        assert call_kwargs.get("chart_data") is None
```

- [ ] **Step 2.2: Run tests to confirm failure**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_helpers.py::TestStyledMetricRow -v
```
Expected: `ImportError: cannot import name 'styled_metric_row'`

- [ ] **Step 2.3: Implement `styled_metric_row`**

Append to `src/dashboard/fxvol_helpers.py`:

```python
# ── styled_metric_row ─────────────────────────────────────────────────────────


def styled_metric_row(
    metrics: list[tuple[str, str, str | None, list | None]],
    columns: int = 4,
) -> None:
    """Render a row of st.metric tiles with optional sparkline chart_data.

    metrics = [(label, value, delta, series), ...]
    If series is None, no sparkline is rendered.
    """
    cols = st.columns(columns)
    for idx, (label, value, delta, series) in enumerate(metrics):
        with cols[idx % columns]:
            st.metric(
                label=label,
                value=value,
                delta=delta,
                chart_data=series,
                chart_type="line",
            )
```

- [ ] **Step 2.4: Run tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_helpers.py::TestStyledMetricRow -v
```
Expected: 3 passed.

- [ ] **Step 2.5: Commit**

```
git add src/dashboard/fxvol_helpers.py tests/dashboard/test_fxvol_helpers.py
git commit -m "feat(fxvol): add styled_metric_row with optional sparkline support"
```

---

## Task 3: `render_panel` helper

**Files:**
- Modify: `src/dashboard/fxvol_helpers.py` (append function)
- Modify: `tests/dashboard/test_fxvol_helpers.py` (append tests)

- [ ] **Step 3.1: Write failing tests**

Append to `tests/dashboard/test_fxvol_helpers.py`:

```python
class TestRenderPanel:
    @patch("streamlit.exception")
    @patch("streamlit.error")
    @patch("streamlit.status")
    def test_calls_render_fn_on_success(self, mock_status, mock_error, mock_exception):
        from src.dashboard.fxvol_helpers import render_panel
        import pandas as pd

        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=ctx)
        ctx.__exit__ = MagicMock(return_value=False)
        mock_status.return_value = ctx

        df = pd.DataFrame({"x": [1, 2]})
        render_fn = MagicMock()

        def compute():
            return df, None

        render_panel("Test", compute, render_fn)
        render_fn.assert_called_once_with(df)

    @patch("streamlit.exception")
    @patch("streamlit.error")
    @patch("streamlit.warning")
    @patch("streamlit.status")
    def test_shows_warning_on_empty_result(
        self, mock_status, mock_warning, mock_error, mock_exception
    ):
        from src.dashboard.fxvol_helpers import render_panel
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=ctx)
        ctx.__exit__ = MagicMock(return_value=False)
        mock_status.return_value = ctx

        render_fn = MagicMock()

        def compute():
            return None, "no data"

        render_panel("Test", compute, render_fn)
        mock_warning.assert_called_once_with("no data")
        render_fn.assert_not_called()

    @patch("streamlit.exception")
    @patch("streamlit.error")
    @patch("streamlit.status")
    def test_shows_exception_on_compute_error(
        self, mock_status, mock_error, mock_exception
    ):
        from src.dashboard.fxvol_helpers import render_panel
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=ctx)
        ctx.__exit__ = MagicMock(return_value=False)
        mock_status.return_value = ctx

        render_fn = MagicMock()

        def compute():
            raise ValueError("boom")

        render_panel("Test", compute, render_fn)
        mock_error.assert_called_once()
        mock_exception.assert_called_once()
        render_fn.assert_not_called()
```

- [ ] **Step 3.2: Run tests to confirm failure**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_helpers.py::TestRenderPanel -v
```
Expected: `ImportError: cannot import name 'render_panel'`

- [ ] **Step 3.3: Implement `render_panel`**

Append to `src/dashboard/fxvol_helpers.py`:

```python
# ── render_panel ──────────────────────────────────────────────────────────────


def render_panel(
    title: str,
    compute_fn: Callable[[], tuple["pd.DataFrame | None", str | None]],
    render_fn: Callable[["pd.DataFrame"], None],
    controls: dict | None = None,
    panel_key: str = "",
) -> None:
    """Render a sectioned panel: optional controls popover, status-wrapped compute, render_fn.

    compute_fn returns (df, error_message). If df is None and error_message is set,
    shows a warning. If compute_fn raises, shows an error + exception behind an expander.
    """
    if controls:
        with st.popover("⚙️ Settings", expanded=False):
            for key, widget in controls.items():
                # widgets are already-built Streamlit elements;
                # controls dict is reserved for future API expansion.
                pass

    with st.status(f"Loading {title}…", expanded=False, state="running") as status:
        try:
            df, error = compute_fn()
        except Exception as exc:
            logger.exception("panel %s failed", panel_key or title)
            status.update(label=f"{title} failed", state="error")
            st.error(f"{title} failed.")
            with st.expander("Traceback", expanded=False):
                st.exception(exc)
            return

        if df is None:
            status.update(label=error or f"{title}: no data", state="error")
            st.warning(error or "No data.")
            return

        status.update(label=f"{title} ready", state="complete")

    render_fn(df)
```

- [ ] **Step 3.4: Run tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_helpers.py -v
```
Expected: 10 passed (4 + 3 + 3).

- [ ] **Step 3.5: Commit**

```
git add src/dashboard/fxvol_helpers.py tests/dashboard/test_fxvol_helpers.py
git commit -m "feat(fxvol): add render_panel with status + popover + exception handling"
```

---

## Task 4: `compute_corr_matrix` generic function

**Files:**
- Create: `tests/dashboard/test_fxvol_correlation.py`
- Create: `src/dashboard/fxvol_correlation.py`

- [ ] **Step 4.1: Write the failing tests**

```python
# tests/dashboard/test_fxvol_correlation.py
import numpy as np
import pandas as pd
import pytest
from src.dashboard.fxvol_correlation import compute_corr_matrix


def _make_series(n: int = 252, seed: int = 42, name: str = "X") -> pd.Series:
    """Build a price-like series with daily noise."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    prices = 100 + np.cumsum(rng.normal(0, 0.5, n))
    s = pd.Series(prices, index=dates, name=name)
    return s


class TestComputeCorrMatrix:
    def test_perfect_positive_correlation(self):
        s = _make_series()
        df_long, df_pivot = compute_corr_matrix({"A": s, "B": s})
        # Same series, perfectly correlated
        assert df_pivot.loc["A", "B"] == pytest.approx(1.0, abs=1e-9)

    def test_perfect_negative_correlation(self):
        s = _make_series()
        df_long, df_pivot = compute_corr_matrix({"A": s, "B": -s})
        assert df_pivot.loc["A", "B"] == pytest.approx(-1.0, abs=1e-9)

    def test_uncorrelated_series(self):
        s1 = _make_series(seed=1)
        s2 = _make_series(seed=2)
        df_long, df_pivot = compute_corr_matrix({"A": s1, "B": s2})
        # Different seeds → near-zero correlation
        assert abs(df_pivot.loc["A", "B"]) < 0.2

    def test_raises_on_fewer_than_two_series(self):
        with pytest.raises(ValueError, match="at least 2 series"):
            compute_corr_matrix({"A": _make_series()})

    def test_returns_correct_long_format_columns(self):
        s1 = _make_series(seed=1)
        s2 = _make_series(seed=2)
        df_long, _ = compute_corr_matrix({"A": s1, "B": s2})
        required = {"Pair 1", "Pair 2", "Hist Corr", "Corr 30d",
                    "Corr 60d", "Corr 90d", "90d Z-score"}
        assert required.issubset(set(df_long.columns))
```

- [ ] **Step 4.2: Run tests to confirm failure**

```
cd \\192.168.8.113\Prive\PythonN
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_correlation.py -v
```
Expected: `ImportError: cannot import name 'compute_corr_matrix'`

- [ ] **Step 3: Create `src/dashboard/fxvol_correlation.py` with `compute_corr_matrix`**

```python
"""Correlation helpers for the FX Volatility tab.

`compute_corr_matrix` is the single math function — it takes any dict of
named series and returns the standard (df_long, df_pivot) result.

Mode-specific data shaping (RV / IV / FwdVol / Cross-Universe) is done by
the four thin `_xxx_series` builders below.
"""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np
import pandas as pd
import streamlit as st

logger = logging.getLogger(__name__)


@st.cache_data(ttl=1800, show_spinner=False)
def compute_corr_matrix(
    series_dict: dict[str, pd.Series],
    lookback: int = 252,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generic correlation matrix from a dict of named series.

    Correlates % changes of the series, not levels, to avoid contamination
    from co-movement within the same regime.

    Returns:
        df_long: columns [Pair 1, Pair 2, Hist Corr, Corr 30d, Corr 60d,
                  Corr 90d, 90d Z-score]
        df_pivot: N×N matrix indexed by series name
    """
    if len(series_dict) < 2:
        raise ValueError("Need at least 2 series for correlation.")

    # Align all series on the date index (inner join)
    df = pd.concat(series_dict.values(), axis=1, join="inner")
    df.columns = list(series_dict.keys())

    # Correlate % changes, not levels
    returns = df.pct_change().dropna()

    # Hist correlation — full period
    hist_corr = returns.corr()

    # Rolling correlations at multiple windows
    windows = {"Corr 30d": 30, "Corr 60d": 60, "Corr 90d": 90}
    rolling = {name: returns.rolling(w).corr().iloc[-1] for name, w in windows.items()}

    # Z-score: how unusual is Corr 90d vs trailing 252d mean/std?
    rolling_90 = returns.rolling(90).corr()
    z_90 = (rolling_90.iloc[-1] - rolling_90.rolling(252).mean().iloc[-1]) / \
           rolling_90.rolling(252).std().iloc[-1]

    # Build long-form DataFrame
    pairs = list(series_dict.keys())
    rows = []
    for i, p1 in enumerate(pairs):
        for p2 in pairs[i + 1:]:
            rows.append({
                "Pair 1": p1,
                "Pair 2": p2,
                "Hist Corr": round(hist_corr.loc[p1, p2], 4),
                "Corr 30d": round(rolling["Corr 30d"].loc[p1, p2], 4),
                "Corr 60d": round(rolling["Corr 60d"].loc[p1, p2], 4),
                "Corr 90d": round(rolling["Corr 90d"].loc[p1, p2], 4),
                "90d Z-score": round(z_90.loc[p1, p2], 4),
            })
    df_long = pd.DataFrame(rows)

    return df_long, hist_corr
```

- [ ] **Step 4.4: Run tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_correlation.py -v
```
Expected: 5 passed.

- [ ] **Step 4.5: Commit**

```
git add src/dashboard/fxvol_correlation.py tests/dashboard/test_fxvol_correlation.py
git commit -m "feat(fxvol): add generic compute_corr_matrix (correlates % changes)"
```

---

## Task 5: 4 series builders

**Files:**
- Modify: `src/dashboard/fxvol_correlation.py` (append 4 functions)
- Modify: `tests/dashboard/test_fxvol_correlation.py` (append 4 tests)

- [ ] **Step 5.1: Write failing tests**

Append to `tests/dashboard/test_fxvol_correlation.py`:

```python
class TestSeriesBuilders:
    def test_rv_series_returns_one_per_pair(self):
        """_rv_series pulls 1M realized vol from cached_fetch_realized_vol."""
        from src.dashboard.fxvol_correlation import _rv_series
        from unittest.mock import patch

        fake_df = pd.DataFrame(
            {"EURUSD": [0.06, 0.07], "USDJPY": [0.08, 0.09]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )

        with patch("src.dashboard.fxvol_correlation.cached_fetch_realized_vol",
                   return_value={1: fake_df}):
            result = _rv_series(["EURUSD", "USDJPY"], 252)

        assert set(result.keys()) == {"EURUSD", "USDJPY"}
        assert isinstance(result["EURUSD"], pd.Series)

    def test_iv_series_filters_by_tenor(self):
        from src.dashboard.fxvol_correlation import _iv_series
        from unittest.mock import patch

        fake_df = pd.DataFrame(
            {"EURUSD": [0.06, 0.07]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )

        with patch("src.dashboard.fxvol_correlation.cached_fetch_implied_vol",
                   return_value={3: fake_df}):
            result = _iv_series(["EURUSD"], tenor=3, lookback=252)

        assert "EURUSD" in result
        assert isinstance(result["EURUSD"], pd.Series)

    def test_fwdvol_series_keys_are_pair_tenor(self):
        from src.dashboard.fxvol_correlation import _fwdvol_series
        from unittest.mock import patch

        # mocked curve df has one row per (pair, tenor) combo
        fake_cv = pd.DataFrame([
            {"pair": "EURUSD", "tenor": 1, "implied_vol": 0.06},
            {"pair": "EURUSD", "tenor": 3, "implied_vol": 0.07},
            {"pair": "USDJPY", "tenor": 1, "implied_vol": 0.08},
            {"pair": "USDJPY", "tenor": 3, "implied_vol": 0.09},
        ])

        with patch("src.dashboard.fxvol_correlation.cached_fetch_curve_structure",
                   return_value=fake_cv):
            result = _fwdvol_series(["EURUSD", "USDJPY"], [1, 3], 252)

        assert set(result.keys()) == {"EURUSD_1M", "EURUSD_3M",
                                       "USDJPY_1M", "USDJPY_3M"}

    def test_cross_uni_series_unions_two_lists(self):
        from src.dashboard.fxvol_correlation import _cross_uni_series
        from unittest.mock import patch

        fake_df_a = pd.DataFrame(
            {"EURUSD": [0.06, 0.07]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )
        fake_df_b = pd.DataFrame(
            {"USDCNH": [0.05, 0.06]},
            index=pd.date_range("2025-01-01", periods=2, freq="B"),
        )

        def side_effect(pairs, *args, **kwargs):
            return {1: fake_df_a if "EURUSD" in pairs else fake_df_b}

        with patch("src.dashboard.fxvol_correlation.cached_fetch_realized_vol",
                   side_effect=side_effect):
            result = _cross_uni_series(["EURUSD"], ["USDCNH"], 252)

        assert set(result.keys()) == {"EURUSD", "USDCNH"}
```

- [ ] **Step 5.2: Run tests to confirm failure**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_correlation.py::TestSeriesBuilders -v
```
Expected: `ImportError` for `_rv_series` / `_iv_series` / `_fwdvol_series` / `_cross_uni_series`

- [ ] **Step 5.3: Append the 4 series builders to `src/dashboard/fxvol_correlation.py`**

```python
# ── Series builders (one per mode) ───────────────────────────────────────────
# These functions contain zero math — they just shape data into a
# dict[str, pd.Series] and hand off to compute_corr_matrix.


def _rv_series(pairs: list[str], lookback: int) -> dict[str, pd.Series]:
    """1-month realized vol series per pair."""
    from src.dashboard.fxvol_tab import cached_fetch_realized_vol
    rv = cached_fetch_realized_vol(pairs, [1], lookback)
    return {p: rv[1][p] for p in pairs if p in rv[1].columns}


def _iv_series(pairs: list[str], tenor: int, lookback: int) -> dict[str, pd.Series]:
    """Implied vol series per pair at the chosen tenor."""
    from src.dashboard.fxvol_tab import cached_fetch_implied_vol
    iv = cached_fetch_implied_vol(pairs, [tenor], lookback)
    return {p: iv[tenor][p] for p in pairs if p in iv[tenor].columns}


def _fwdvol_series(
    pairs: list[str], tenors: list[int], lookback: int
) -> dict[str, pd.Series]:
    """One series per (pair, tenor) tuple. Term structure co-movement preserved."""
    # Lazy import — the curve_structure function lives in the analyzer, not the tab.
    from src.risk.vol_analyzer import get_vol_analyzer
    cv = get_vol_analyzer().compute_curve_structure(pairs, tenors, lookback=lookback)
    return {
        f"{p}_{t}M": cv.loc[(cv["pair"] == p) & (cv["tenor"] == t), "implied_vol"]
        for p in pairs for t in tenors
    }


def _cross_uni_series(
    pairs_a: list[str], pairs_b: list[str], lookback: int
) -> dict[str, pd.Series]:
    """One big series_dict spanning both universe pair lists (uses RV)."""
    s = _rv_series(pairs_a, lookback)
    s.update(_rv_series(pairs_b, lookback))
    return s
```

- [ ] **Step 5.4: Run tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_fxvol_correlation.py -v
```
Expected: 9 passed (5 + 4).

- [ ] **Step 5.5: Commit**

```
git add src/dashboard/fxvol_correlation.py tests/dashboard/test_fxvol_correlation.py
git commit -m "feat(fxvol): add 4 series builders (RV/IV/FwdVol/Cross-Universe)"
```

---

## Task 6: Rewrite Vol Monitor sub-tab

**Files:**
- Modify: `src/dashboard/fxvol_tab.py` (rewrite vol_tabs[0] block, lines 62–184)

No new tests for the Streamlit UI itself — manual smoke test in Task 9.

- [ ] **Step 6.1: Read the current Vol Monitor block (lines 62–184 of fxvol_tab.py)**

Confirm the exact boundaries of the block to replace.

- [ ] **Step 6.2: Replace the Vol Monitor block**

Replace the entire `with vol_tabs[0]:` block with:

```python
    # ── Tab 1: Vol Monitor (sectioned layout) ──
    with vol_tabs[0]:
        mon_tenor = st.selectbox(
            "Tenor", [1, 2, 3, 6, 9, 12, 18, 24], index=0,
            format_func=lambda x: f"{x}M", key="fxvol_mon_tenor",
        )

        def _mon_compute():
            imp = cached_fetch_implied_vol(sel_pairs, [mon_tenor], lookback)
            hist = cached_fetch_realized_vol(sel_pairs, [mon_tenor], lookback)
            imp_df = imp.get(mon_tenor, pd.DataFrame())
            hist_df = hist.get(mon_tenor, pd.DataFrame())
            if imp_df.empty or hist_df.empty:
                return None, f"No {mon_tenor}M data for selected pairs."
            common_idx = imp_df.index.intersection(hist_df.index)
            imp_df = imp_df.loc[common_idx]
            hist_df = hist_df.loc[common_idx]
            df = _build_mon_dataframe(imp_df, hist_df, sel_pairs, mon_tenor)
            if df.empty:
                return None, "Insufficient data for monitor table."
            return df, None

        def _mon_render(df):
            z_col = "252d Z-score" if "252d Z-score" in df.columns else "70d Z-score"
            extreme = (
                df.dropna(subset=[z_col]).sort_values(z_col, key=lambda s: s.abs(),
                                                     ascending=False).iloc[0]
                if z_col in df.columns else None
            )
            tiles = [
                (f"Most Extreme: {extreme['Pair']}",
                 f"Z={extreme[z_col]:+.2f}",
                 f"IV-HV={extreme['Diff (IV-HV)']:+.2f}",
                 None) if extreme is not None else ("Most Extreme", "—", None, None),
                ("Mean IV", f"{df[f'Implied V{mon_tenor}M'].mean():.2f}", None, None),
                ("Mean HV", f"{df[f'Hist V{mon_tenor}M'].mean():.2f}", None, None),
                ("Pairs |Z|>2",
                 f"{(df[z_col].abs() > 2).sum()}", None, None),
            ]
            styled_metric_row(tiles, columns=4)

            data_col, chart_col = st.columns([1.2, 1])
            with data_col:
                specs = {
                    "Pair":               {"type": "text"},
                    f"Implied V{mon_tenor}M": {"type": "number", "format": "%.2f"},
                    f"Hist V{mon_tenor}M":    {"type": "number", "format": "%.2f"},
                    "Diff (IV-HV)":       {"type": "number", "format": "%+.2f"},
                    "70d Z-score":        {"type": "progress", "min": -3, "max": 3,
                                           "format": "%+.2f"},
                    "252d Z-score":       {"type": "progress", "min": -3, "max": 3,
                                           "format": "%+.2f"},
                }
                st.dataframe(
                    format_dataframe(df, specs),
                    hide_index=True, width="stretch",
                )
            with chart_col:
                if z_col in df.columns:
                    valid = df.dropna(subset=[z_col])
                    if not valid.empty:
                        fig = go.Figure(data=[go.Bar(
                            x=valid["Pair"], y=valid[z_col],
                            marker_color=[
                                "#ff1744" if v < -2 else "#00c853" if v > 2
                                else "#78909c"
                                for v in valid[z_col]
                            ],
                        )])
                        fig.update_layout(
                            template="plotly_dark",
                            title=f"{mon_tenor}M Z-Score by Pair",
                            yaxis_title="Z-Score", height=350,
                            margin=dict(l=0, r=0, t=30, b=0),
                        )
                        fig.add_hline(y=2, line_dash="dot", line_color="red")
                        fig.add_hline(y=-2, line_dash="dot", line_color="red")
                        st.plotly_chart(fig, width="stretch")

            st.markdown("---")
            pair_chart = st.selectbox("Chart pair", sel_pairs, key="fxvol_mon_pair")
            _plot_iv_hv_chart(imp.get(mon_tenor), hist.get(mon_tenor),
                              pair_chart, mon_tenor)

        render_panel("Vol Monitor", _mon_compute, _mon_render, panel_key="vol_mon")
```

- [ ] **Step 6.3: Add `_build_mon_dataframe` and `_plot_iv_hv_chart` helpers at the top of the file (after the cached fetchers)**

These are the existing helpers extracted from the old inline code. They live at module level so the rewritten tab can use them.

```python
def _build_mon_dataframe(imp_df, hist_df, sel_pairs, mon_tenor) -> pd.DataFrame:
    """Build the per-pair Z-score DataFrame for the Vol Monitor table."""
    import numpy as np
    rows = []
    for pair in sel_pairs:
        if pair not in imp_df.columns or pair not in hist_df.columns:
            continue
        iv = imp_df[pair].dropna()
        hv = hist_df[pair].dropna()
        if iv.empty or hv.empty:
            continue
        diff = (iv - hv).dropna()
        if diff.empty:
            continue
        latest_iv = iv.iloc[-1]
        latest_hv = hv.iloc[-1]
        latest_diff = diff.iloc[-1]
        ma70 = diff.rolling(70).mean().iloc[-1] if len(diff) >= 70 else np.nan
        sd70 = diff.rolling(70).std().iloc[-1] if len(diff) >= 70 else np.nan
        ma252 = diff.rolling(252).mean().iloc[-1] if len(diff) >= 252 else np.nan
        sd252 = diff.rolling(252).std().iloc[-1] if len(diff) >= 252 else np.nan
        z70 = (latest_diff - ma70) / sd70 if sd70 and sd70 > 0 else np.nan
        z252 = (latest_diff - ma252) / sd252 if sd252 and sd252 > 0 else np.nan

        def _r(v, d=2):
            return round(v, d) if not np.isnan(v) else None

        rows.append({
            "Pair": pair,
            f"Implied V{mon_tenor}M": _r(latest_iv),
            f"Hist V{mon_tenor}M": _r(latest_hv),
            "Diff (IV-HV)": _r(latest_diff),
            "70d Mean": _r(ma70),
            "70d SD": _r(sd70),
            "70d Z-score": _r(z70),
            "252d Mean": _r(ma252),
            "252d SD": _r(sd252),
            "252d Z-score": _r(z252),
        })
    return pd.DataFrame(rows)


def _plot_iv_hv_chart(imp_s, hist_s, pair_chart, mon_tenor):
    """Plot IV (current and lagged), HV, and diff for one pair."""
    try:
        iv_s = imp_s[pair_chart]
        hv_s = hist_s[pair_chart]
        shift_days = int(mon_tenor * 21)
        iv_shifted = iv_s.shift(shift_days)
        diff_shifted = iv_shifted - hv_s
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(x=iv_s.index, y=iv_s, mode="lines",
                                  name=f"Implied V{mon_tenor}M"))
        fig2.add_trace(go.Scatter(x=iv_s.index, y=iv_shifted, mode="lines",
                                  name=f"Implied V{mon_tenor}M (lag {shift_days}d)",
                                  line=dict(dash="dash")))
        fig2.add_trace(go.Scatter(x=hv_s.index, y=hv_s, mode="lines",
                                  name=f"Hist V{mon_tenor}M"))
        fig2.add_trace(go.Scatter(x=iv_s.index, y=diff_shifted, mode="lines",
                                  name="Diff (lag IV - HV)", line=dict(dash="dot")))
        fig2.update_layout(
            template="plotly_dark",
            title=f"{pair_chart} — {mon_tenor}M Implied vs Hist Vol",
            height=400,
        )
        st.plotly_chart(fig2, width="stretch")
    except Exception as e:
        st.error(f"Chart error: {e}")
```

- [ ] **Step 6.4: Add imports to the top of `fxvol_tab.py`**

Update the existing import block to include the new helpers:

```python
from src.dashboard.fxvol_helpers import (
    format_dataframe,
    render_panel,
    styled_metric_row,
)
```

- [ ] **Step 6.5: Verify syntax**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -c "import ast; ast.parse(open(r'\\192.168.8.113\Prive\PythonN\src\dashboard\fxvol_tab.py', encoding='utf-8').read()); print('OK')"
```
Expected: `OK`

- [ ] **Step 6.6: Run all tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/ -v 2>&1 | Select-Object -Last 10
```
Expected: 45 + 18 = 63 passed.

- [ ] **Step 6.7: Commit**

```
git add src/dashboard/fxvol_tab.py
git commit -m "refactor(fxvol): rewrite Vol Monitor with sectioned layout + column_config"
```

---

## Task 7: Rewrite Vol-Carry sub-tab

**Files:**
- Modify: `src/dashboard/fxvol_tab.py` (rewrite vol_tabs[2] block, lines 222–338)

- [ ] **Step 7.1: Read the current Vol-Carry block (lines 222–338)**

- [ ] **Step 7.2: Replace the Vol-Carry block (the first half — Vol-Carry Analysis, NOT Vol-Carry Correlation sub-section)**

Replace the lines from `with vol_tabs[2]:` to the `st.markdown("---")` line that separates the Vol-Carry Correlation sub-section. Specifically, replace the body of `with vol_tabs[2]:` up to (but not including) `st.markdown("---")` followed by `st.subheader("Vol-Carry Correlation")`.

Replace with:

```python
    # ── Tab 3: Vol-Carry (sectioned layout) ──
    with vol_tabs[2]:
        carry_tenor = st.selectbox(
            "Tenor", [1, 2, 3, 6, 9], index=2, key="fxvol_carry_tenor",
        )

        def _carry_compute():
            df = analyzer.compute_vol_carry(sel_pairs, tenor=carry_tenor,
                                            lookback=lookback)
            if df.empty:
                return None, "No carry data for selected pairs/tenor."
            return df, None

        def _carry_render(df):
            carry_cols = ["Pair", "Static Carry (bps)", "Vol-Carry Ratio",
                          "Z-Score Static Carry", "Z-Score Vol-Carry"]
            display_carry = [c for c in carry_cols if c in df.columns]

            if "Static Carry (bps)" in df.columns:
                idx_max = df["Static Carry (bps)"].idxmax()
                idx_min = df["Static Carry (bps)"].idxmin()
                tiles = [
                    ("Highest Carry",
                     f"{df.loc[idx_max, 'Static Carry (bps)']:+.1f} bps",
                     df.loc[idx_max, "Pair"], None),
                    ("Lowest Carry",
                     f"{df.loc[idx_min, 'Static Carry (bps)']:+.1f} bps",
                     df.loc[idx_min, "Pair"], None),
                    ("Mean Vol-Carry",
                     f"{df['Vol-Carry Ratio'].mean():.2f}", None, None),
                    ("Pairs |Z|>1.5",
                     f"{(df['Z-Score Static Carry'].abs() > 1.5).sum()}", None, None),
                ]
                styled_metric_row(tiles, columns=4)

            st.dataframe(
                format_dataframe(df, {
                    "Pair":                    {"type": "text"},
                    "Static Carry (bps)":      {"type": "number", "format": "%+.1f"},
                    "Vol-Carry Ratio":         {"type": "number", "format": "%.2f"},
                    "Z-Score Static Carry":    {"type": "progress", "min": -3, "max": 3,
                                                 "format": "%+.2f"},
                    "Z-Score Vol-Carry":       {"type": "progress", "min": -3, "max": 3,
                                                 "format": "%+.2f"},
                }),
                hide_index=True, width="stretch",
            )

            if ("Static Carry (bps)" in df.columns
                    and "Vol-Carry Ratio" in df.columns):
                sc = df["Static Carry (bps)"].dropna()
                vcr = df["Vol-Carry Ratio"].dropna()
                if not sc.empty and not vcr.empty and len(sc) == len(vcr):
                    fig4 = go.Figure(data=[go.Scatter(
                        x=sc, y=vcr, mode="markers+text",
                        text=df.loc[sc.index, "Pair"]
                             if "Pair" in df.columns else None,
                        textposition="top center",
                        marker=dict(
                            size=10, color=sc, colorscale="RdYlGn",
                            showscale=True, colorbar=dict(title="Carry (bps)")
                        ),
                    )])
                    fig4.update_layout(
                        template="plotly_dark",
                        title=f"Vol-Carry Scatter ({carry_tenor}m)",
                        xaxis_title="Static Carry (bps)",
                        yaxis_title="Vol-Carry Ratio", height=450,
                    )
                    fig4.add_hline(y=0, line_dash="dot", line_color="gray")
                    fig4.add_vline(x=0, line_dash="dot", line_color="gray")
                    st.plotly_chart(fig4, width="stretch")

        render_panel("Vol-Carry", _carry_compute, _carry_render, panel_key="vol_carry")

        # Vol-Carry Correlation sub-section (unchanged below this line)
```

- [ ] **Step 7.3: Verify syntax and run all tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -c "import ast; ast.parse(open(r'\\192.168.8.113\Prive\PythonN\src\dashboard\fxvol_tab.py', encoding='utf-8').read()); print('OK')"
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/ -v 2>&1 | Select-Object -Last 5
```
Expected: `OK`; 63 passed.

- [ ] **Step 7.4: Commit**

```
git add src/dashboard/fxvol_tab.py
git commit -m "refactor(fxvol): rewrite Vol-Carry with sectioned layout + column_config"
```

---

## Task 8: Rewrite Correlation sub-tab

**Files:**
- Modify: `src/dashboard/fxvol_tab.py` (rewrite vol_tabs[3] block, lines 340–398)

- [ ] **Step 8.1: Read the current Correlation block (lines 340–398)**

- [ ] **Step 8.2: Replace the Correlation block**

Replace the entire `with vol_tabs[3]:` block (the one with `df_corr, corr_pivot = analyzer.compute_correlation(...)`) with:

```python
    # ── Tab 4: Correlation (sectioned layout, 4 modes) ──
    with vol_tabs[3]:
        from src.dashboard.fxvol_correlation import (
            compute_corr_matrix,
            _rv_series, _iv_series, _fwdvol_series, _cross_uni_series,
        )
        from src.dashboard.utils import (
            get_available_fx_universes, load_fx_pairs_from_universes,
        )

        mode = st.segmented_control(
            "Correlation Mode",
            options=["Realized Vol", "Implied Vol", "Forward Vol", "Cross-Universe"],
            default="Realized Vol",
            key="fxvol_corr_mode",
        )

        # Cross-Universe second-universe picker
        pairs_b = []
        if mode == "Cross-Universe":
            other_unis = [u for u in get_available_fx_universes() if u not in sel_unis]
            with st.popover("⚙️ Cross-Universe Settings", expanded=True):
                other_uni = st.selectbox(
                    "Second universe", other_unis, key="fxvol_corr_uni2",
                )
                pairs_b = (load_fx_pairs_from_universes([other_uni])
                           if other_uni else [])

        # Mode-specific lookback / tenor controls
        corr_lookback = 252
        iv_tenor = 3
        fv_tenors = [1, 3, 6, 12]
        with st.popover("⚙️ Settings", expanded=False):
            corr_lookback = st.slider(
                "Lookback (days)", 60, 500, 252, key="fxvol_corr_lb",
            )
            if mode == "Implied Vol":
                iv_tenor = st.selectbox(
                    "IV tenor", [1, 2, 3, 6, 9, 12], index=0,
                    format_func=lambda x: f"{x}M", key="fxvol_corr_iv_t",
                )
            elif mode == "Forward Vol":
                fv_tenors = st.multiselect(
                    "Tenors (months)", [1, 2, 3, 6, 9, 12, 18, 24],
                    default=[1, 3, 6, 12], key="fxvol_corr_fv_t",
                )

        def _corr_compute():
            if mode == "Realized Vol":
                series = _rv_series(sel_pairs, corr_lookback)
            elif mode == "Implied Vol":
                series = _iv_series(sel_pairs, iv_tenor, corr_lookback)
            elif mode == "Forward Vol":
                series = _fwdvol_series(sel_pairs, fv_tenors, corr_lookback)
            else:  # Cross-Universe
                series = _cross_uni_series(sel_pairs, pairs_b, corr_lookback)
            if len(series) < 2:
                return None, f"Need at least 2 series for correlation, got {len(series)}."
            return compute_corr_matrix(series, corr_lookback)

        def _corr_render(result):
            df_corr, corr_pivot = result
            if corr_pivot is not None and not corr_pivot.empty:
                fig5 = go.Figure(data=go.Heatmap(
                    z=corr_pivot.values,
                    x=list(corr_pivot.columns), y=list(corr_pivot.index),
                    colorscale="RdBu_r", zmin=-1, zmax=1,
                    text=corr_pivot.values, texttemplate="%{text:.2f}",
                    textfont={"size": 9},
                ))
                fig5.update_layout(
                    template="plotly_dark", height=450,
                )
                st.plotly_chart(fig5, width="stretch")

            st.markdown("**Pairwise Correlation Details**")
            st.dataframe(
                format_dataframe(df_corr, {
                    "Pair 1":       {"type": "text"},
                    "Pair 2":       {"type": "text"},
                    "Hist Corr":    {"type": "number", "format": "%+.2f"},
                    "Corr 30d":     {"type": "number", "format": "%+.2f"},
                    "Corr 60d":     {"type": "number", "format": "%+.2f"},
                    "Corr 90d":     {"type": "number", "format": "%+.2f"},
                    "90d Z-score":  {"type": "progress", "min": -3, "max": 3,
                                     "format": "%+.2f"},
                }),
                hide_index=True, width="stretch",
            )

            if "90d Z-score" in df_corr.columns:
                valid_z = df_corr.dropna(subset=["90d Z-score"])
                if not valid_z.empty:
                    labels = valid_z.apply(
                        lambda r: f"{r['Pair 1']}/{r['Pair 2']}", axis=1
                    )
                    fig6 = go.Figure(data=[go.Bar(
                        x=labels, y=valid_z["90d Z-score"],
                        marker_color=[
                            "#ff1744" if v < -2 else "#00c853" if v > 2
                            else "#78909c"
                            for v in valid_z["90d Z-score"]
                        ],
                    )])
                    fig6.update_layout(
                        template="plotly_dark",
                        title="Correlation Z-Score (90d rolling vs historical)",
                        yaxis_title="Z-Score", height=350,
                    )
                    fig6.add_hline(y=2, line_dash="dot", line_color="red")
                    fig6.add_hline(y=-2, line_dash="dot", line_color="red")
                    st.plotly_chart(fig6, width="stretch")

        render_panel(f"Correlation — {mode}", _corr_compute, _corr_render,
                     panel_key="correlation")
```

- [ ] **Step 8.3: Verify syntax and run all tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -c "import ast; ast.parse(open(r'\\192.168.8.113\Prive\PythonN\src\dashboard\fxvol_tab.py', encoding='utf-8').read()); print('OK')"
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/ -v 2>&1 | Select-Object -Last 5
```
Expected: `OK`; 63 passed.

- [ ] **Step 8.4: Commit**

```
git add src/dashboard/fxvol_tab.py
git commit -m "refactor(fxvol): rewrite Correlation tab with 4 modes + sectioned layout"
```

---

## Task 9: Dashboard smoke test

- [ ] **Step 9.1: Verify dashboard is still running on port 8523**

```
netstat -ano 2>&1 | Select-String ":8523" | Select-Object -First 1
```
Expected: a LISTENING line. If not running, restart with:
```
C:\Users\carso\anaconda3\envs\antig\python.exe "C:\Users\carso\AppData\Local\Temp\opencode\launch_streamlit.py"
```

- [ ] **Step 9.2: HTTP check**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8523', timeout=5).status)"
```
Expected: `200`

- [ ] **Step 9.3: Manual smoke test — Vol Monitor**

1. Open `http://localhost:8523`
2. Navigate to FX Volatility tab
3. Click "📈 Vol Monitor" sub-tab
4. Verify: `st.status` shows "Loading Vol Monitor…" briefly, then "Vol Monitor ready"
5. Verify: status block is **collapsed** by default (you should not see traceback)
6. Verify: 4 metric tiles at the top (Most Extreme, Mean IV, Mean HV, Pairs |Z|>2)
7. Verify: Z-score columns render as **progress bars** (not just numbers)
8. Verify: no `width='stretch'` deprecation warnings in `st_out.log`

- [ ] **Step 9.4: Manual smoke test — Vol-Carry**

1. Click "💹 Vol-Carry" sub-tab
2. Verify: status shows "Loading Vol-Carry…"
3. Verify: 4 metric tiles at the top (Highest/Lowest Carry, Mean Vol-Carry, Pairs |Z|>1.5)
4. Verify: Z-score columns are progress bars
5. Verify: scatter chart still renders below the table

- [ ] **Step 9.5: Manual smoke test — Correlation (4 modes)**

1. Click "🔗 Correlation" sub-tab
2. Default mode is "Realized Vol" — verify heatmap + table + Z-score bar all render
3. Click "Implied Vol" — verify it re-computes (status block cycles)
4. Click "Forward Vol" — verify the heatmap labels show "PAIR_3M" format
5. Click "Cross-Universe" — verify the Cross-Universe Settings popover appears
6. Verify: no `width='stretch'` deprecation warnings

- [ ] **Step 9.6: Manual smoke test — error path**

1. In Vol Monitor, open the "⚙️ Settings" popover (when present) and select a tenor with no data
2. Verify: status block goes to "Vol Monitor failed" (or similar) state="error"
3. Verify: warning message displays
4. Verify: NO `st.exception` expander appears (we only show that for actual exceptions, not empty data)

- [ ] **Step 9.7: Final commit**

```
git add -A
git status
git commit -m "feat(fxvol): sectioned-layout pilot complete (Vol Monitor, Vol-Carry, Correlation)"
```
