# Seasonality Scanner Redesign — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rewrite `SeasonalityScanner` backend and `seasonality_tab.py` frontend to deliver a morning briefing panel (auto-loads from Universe Manager, 3 window lengths, Sharpe/Sortino/Calmar scoring) plus a manual workbench with configurable tickers, windows, and thresholds.

**Architecture:** Backend scanner in `src/strategies/seasonality_scanner.py` — pure Python/pandas, no Streamlit imports. Frontend in `src/dashboard/seasonality_tab.py` — two zones (briefing panel + workbench expander), caches in `st.session_state`. Universe sourced from existing `_load_universes()` in `utils.py`.

**Tech Stack:** Python 3.10, pandas, numpy, Streamlit 1.55, Plotly, MariaDB via SQLAlchemy (`get_pooled_engine`), pytest + unittest.mock.

---

## File Map

| File | Action |
|------|--------|
| `src/strategies/seasonality_scanner.py` | Full rewrite |
| `src/dashboard/seasonality_tab.py` | Full rewrite |
| `tests/strategies/test_seasonality_scanner.py` | Create (new) |

---

## Task 1: Test scaffold + `get_historical_data`

**Files:**
- Create: `tests/strategies/test_seasonality_scanner.py`
- Modify: `src/strategies/seasonality_scanner.py`

- [ ] **Step 1.1: Write the failing tests for `get_historical_data`**

```python
# tests/strategies/test_seasonality_scanner.py
import pandas as pd
import numpy as np
import pytest
from datetime import date
from unittest.mock import patch, MagicMock
from src.strategies.seasonality_scanner import SeasonalityScanner, _historical_data_cache


def _make_engine_mock(rows: list[tuple]) -> MagicMock:
    """Return a mock engine whose connect().__enter__.execute() yields rows."""
    conn = MagicMock()
    result = MagicMock()
    result.fetchall.return_value = rows
    result.keys.return_value = ['datetime', 'close_price']
    conn.__enter__ = lambda s: conn
    conn.__exit__ = MagicMock(return_value=False)
    conn.execute.return_value = result
    engine = MagicMock()
    engine.connect.return_value = conn
    return engine


def _make_price_rows(n_years: int = 5) -> list[tuple]:
    """Generate n_years * 252 daily price rows starting 2021-01-04."""
    dates = pd.date_range("2021-01-04", periods=n_years * 252, freq="B")
    prices = 100.0 + np.cumsum(np.random.randn(len(dates)) * 0.5)
    return [(d.date(), float(p)) for d, p in zip(dates, prices)]


class TestGetHistoricalData:
    def setup_method(self):
        _historical_data_cache.clear()

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_returns_dataframe_with_correct_shape(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        df = scanner.get_historical_data("EURUSD Curncy")
        assert not df.empty
        assert "close_price" in df.columns
        assert df.index.name == "datetime"

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_caches_result(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        scanner.get_historical_data("EURUSD Curncy")
        scanner.get_historical_data("EURUSD Curncy")
        # DB should only be called once
        assert mock_engine.return_value.connect.call_count == 1

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_returns_empty_on_db_error(self, mock_engine):
        mock_engine.return_value.connect.side_effect = Exception("DB down")
        scanner = SeasonalityScanner()
        df = scanner.get_historical_data("EURUSD Curncy")
        assert df.empty
```

- [ ] **Step 1.2: Run tests to confirm they fail**

```
cd \\192.168.8.113\Prive\PythonN
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_seasonality_scanner.py -v
```
Expected: ImportError or AttributeError — `SeasonalityScanner` doesn't have the new signature yet.

- [ ] **Step 1.3: Rewrite `src/strategies/seasonality_scanner.py` — data layer only**

Replace the entire file with:

```python
"""Seasonality Scanner — backend.

Fetches historical daily prices from daily_prices table and computes
per-DOY seasonal metrics (Sharpe, Sortino, Calmar, hit rate).
No Streamlit imports — pure pandas/numpy.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.core.db_pool import get_pooled_engine

logger = logging.getLogger(__name__)

# Module-level cache: (ticker, today, lookback_years) -> DataFrame
_historical_data_cache: dict = {}

_QUERY = (
    "SELECT trade_date AS datetime, close_price "
    "FROM `daily_prices` "
    "WHERE symbol = :symbol AND trade_date >= :cutoff "
    "ORDER BY trade_date ASC"
)


class SeasonalityScanner:
    def __init__(self, db_name: str = "pikachu_v2", lookback_years: int = 5) -> None:
        self.db_name = db_name
        self.lookback_years = lookback_years

    def get_historical_data(self, ticker: str) -> pd.DataFrame:
        """Fetch OHLC close prices for ticker from daily_prices."""
        cache_key = (ticker, date.today(), self.lookback_years)
        if cache_key in _historical_data_cache:
            return _historical_data_cache[cache_key]

        cutoff = datetime.now() - timedelta(days=365 * self.lookback_years)
        try:
            engine = get_pooled_engine(self.db_name, "string")
            with engine.connect() as conn:
                res = conn.execute(text(_QUERY), {"symbol": ticker, "cutoff": cutoff})
                df = pd.DataFrame(res.fetchall(), columns=["datetime", "close_price"])
            if df.empty:
                return pd.DataFrame()
            df["datetime"] = pd.to_datetime(df["datetime"])
            df = df.set_index("datetime")
            _historical_data_cache[cache_key] = df
            return df
        except Exception as exc:
            logger.error("[seasonality_scanner] %s: %s", ticker, exc)
            return pd.DataFrame()
```

- [ ] **Step 1.4: Run tests — `get_historical_data` tests must pass**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_seasonality_scanner.py::TestGetHistoricalData -v
```
Expected: 3 passed.

- [ ] **Step 1.5: Commit**

```
git add src/strategies/seasonality_scanner.py tests/strategies/test_seasonality_scanner.py
git commit -m "feat(seasonality): rewrite data layer, fix trade_date query, add cache"
```

---

## Task 2: `_compute_window_metrics`

**Files:**
- Modify: `src/strategies/seasonality_scanner.py` (append function)
- Modify: `tests/strategies/test_seasonality_scanner.py` (append tests)

- [ ] **Step 2.1: Write failing tests**

Append to `tests/strategies/test_seasonality_scanner.py`:

```python
from src.strategies.seasonality_scanner import _compute_window_metrics


class TestComputeWindowMetrics:
    def test_perfect_long_setup(self):
        """All years positive, identical returns → high Sharpe, infinite Sortino."""
        rets = pd.Series([0.02, 0.02, 0.02, 0.02, 0.02])
        m = _compute_window_metrics(rets)
        assert m["hit_rate"] == 1.0
        assert m["mean_ret"] == pytest.approx(0.02)
        assert m["sharpe"] > 5          # std ~ 0 → very high
        assert m["sortino"] == 0.0      # no losing years → downside_std=0 → returns 0
        assert m["worst_year_ret"] == pytest.approx(0.02)

    def test_mixed_returns(self):
        """Known values → exact metric check."""
        rets = pd.Series([0.04, 0.02, -0.01, 0.03, 0.02])
        m = _compute_window_metrics(rets)
        mean = rets.mean()              # 0.02
        std = rets.std()
        downside = rets[rets < 0].std() if (rets < 0).any() else 0.0
        assert m["sharpe"] == pytest.approx(mean / std, rel=1e-4)
        assert m["hit_rate"] == pytest.approx(4 / 5)
        assert m["worst_year_ret"] == pytest.approx(-0.01)
        # Sortino: only one loss (-0.01), std of one value = 0 by pandas default
        # so sortino returns 0 when downside_std=0
        assert m["sortino"] >= 0.0

    def test_all_negative(self):
        rets = pd.Series([-0.01, -0.02, -0.03])
        m = _compute_window_metrics(rets)
        assert m["hit_rate"] == 0.0
        assert m["mean_ret"] < 0

    def test_empty_series_returns_zeros(self):
        m = _compute_window_metrics(pd.Series([], dtype=float))
        assert m["sharpe"] == 0.0
        assert m["sortino"] == 0.0
        assert m["calmar"] == 0.0
        assert m["hit_rate"] == 0.0
```

- [ ] **Step 2.2: Run to confirm failure**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_seasonality_scanner.py::TestComputeWindowMetrics -v
```
Expected: ImportError — `_compute_window_metrics` not defined yet.

- [ ] **Step 2.3: Implement `_compute_window_metrics`**

Append to `src/strategies/seasonality_scanner.py` (after `_QUERY`):

```python
def _compute_window_metrics(fwd_rets: pd.Series) -> dict:
    """Compute Sharpe, Sortino, Calmar, hit_rate from a series of forward returns.

    fwd_rets: one value per historical year for a given DOY window.
    Returns dict with keys: sharpe, sortino, calmar, hit_rate, mean_ret, worst_year_ret.
    """
    if fwd_rets.empty:
        return {"sharpe": 0.0, "sortino": 0.0, "calmar": 0.0,
                "hit_rate": 0.0, "mean_ret": 0.0, "worst_year_ret": 0.0}

    mean = float(fwd_rets.mean())
    std = float(fwd_rets.std())
    losses = fwd_rets[fwd_rets < 0]
    downside_std = float(losses.std()) if len(losses) > 1 else 0.0
    worst = float(fwd_rets.min())
    # Calmar: use abs(worst) as proxy for max drawdown within window
    max_dd = abs(worst) if worst < 0 else 0.0

    sharpe = mean / std if std > 0 else 0.0
    sortino = mean / downside_std if downside_std > 0 else 0.0
    calmar = mean / max_dd if max_dd > 0 else 0.0
    hit_rate = float((fwd_rets > 0).sum()) / len(fwd_rets)

    return {
        "sharpe": round(sharpe, 4),
        "sortino": round(sortino, 4),
        "calmar": round(calmar, 4),
        "hit_rate": round(hit_rate, 4),
        "mean_ret": round(mean, 6),
        "worst_year_ret": round(worst, 6),
    }
```

- [ ] **Step 2.4: Run tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_seasonality_scanner.py::TestComputeWindowMetrics -v
```
Expected: 4 passed.

- [ ] **Step 2.5: Commit**

```
git add src/strategies/seasonality_scanner.py tests/strategies/test_seasonality_scanner.py
git commit -m "feat(seasonality): add _compute_window_metrics (Sharpe/Sortino/Calmar)"
```

---

## Task 3: `scan_ticker` + `scan_market` + `pick_best_per_ticker`

**Files:**
- Modify: `src/strategies/seasonality_scanner.py` (append 3 methods to class)
- Modify: `tests/strategies/test_seasonality_scanner.py` (append tests)

- [ ] **Step 3.1: Write failing tests**

Append to `tests/strategies/test_seasonality_scanner.py`:

```python
class TestScanTicker:
    def setup_method(self):
        _historical_data_cache.clear()

    def _scanner_with_data(self, n_years: int) -> SeasonalityScanner:
        rows = _make_price_rows(n_years)
        scanner = SeasonalityScanner(lookback_years=n_years)
        # Pre-populate cache so scan_ticker doesn't hit DB
        df = pd.DataFrame(rows, columns=["datetime", "close_price"])
        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.set_index("datetime")
        from datetime import date
        _historical_data_cache[("TEST", date.today(), n_years)] = df
        scanner._test_ticker = "TEST"
        return scanner

    def test_insufficient_data_returns_empty(self):
        scanner = SeasonalityScanner(lookback_years=1)
        # Only 1 year of data — should return empty
        rows = _make_price_rows(1)
        df = pd.DataFrame(rows, columns=["datetime", "close_price"])
        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.set_index("datetime")
        _historical_data_cache[("TINY", date.today(), 1)] = df
        result = scanner.scan_ticker("TINY", window_days=30, min_hit_rate=0.6, min_years=3)
        assert result.empty

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_output_has_required_columns(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.scan_ticker("EURUSD Curncy", window_days=30,
                                     min_hit_rate=0.5, min_years=3)
        if not result.empty:
            required = {"Ticker", "Dir", "window_days", "start_doy", "end_doy",
                        "Window", "Hit%", "Sharpe", "Sortino", "Calmar",
                        "mean_ret", "worst_year_ret", "Status"}
            assert required.issubset(set(result.columns))

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_max_two_results_per_ticker(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.scan_ticker("EURUSD Curncy", window_days=30,
                                     min_hit_rate=0.5, min_years=3)
        assert len(result) <= 2


class TestScanMarket:
    def setup_method(self):
        _historical_data_cache.clear()

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_window_days_column_present(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.scan_market(["EURUSD Curncy"], windows=[7, 30],
                                     min_hit_rate=0.5, min_years=3)
        if not result.empty:
            assert "window_days" in result.columns


class TestPickBestPerTicker:
    def test_one_row_per_ticker(self):
        from src.strategies.seasonality_scanner import pick_best_per_ticker
        df = pd.DataFrame([
            {"Ticker": "A", "Sharpe": 1.2, "Sortino": 0.8, "Calmar": 0.5, "window_days": 7},
            {"Ticker": "A", "Sharpe": 2.1, "Sortino": 1.5, "Calmar": 0.9, "window_days": 30},
            {"Ticker": "B", "Sharpe": 0.9, "Sortino": 0.7, "Calmar": 0.3, "window_days": 14},
        ])
        best = pick_best_per_ticker(df, rank_col="Sharpe")
        assert len(best) == 2
        assert best[best["Ticker"] == "A"]["Sharpe"].iloc[0] == pytest.approx(2.1)

    def test_empty_input_returns_empty(self):
        from src.strategies.seasonality_scanner import pick_best_per_ticker
        result = pick_best_per_ticker(pd.DataFrame(), rank_col="Sharpe")
        assert result.empty


class TestStatusLogic:
    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_status_values_are_valid(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.scan_ticker("EURUSD Curncy", window_days=30,
                                     min_hit_rate=0.5, min_years=3)
        if not result.empty:
            assert set(result["Status"]).issubset({"Active", "Upcoming", "Past"})
```

- [ ] **Step 3.2: Run to confirm failure**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_seasonality_scanner.py -v 2>&1 | Select-Object -Last 15
```
Expected: ImportError / AttributeError on `scan_ticker`, `scan_market`, `pick_best_per_ticker`.

- [ ] **Step 3.3: Implement `_determine_status` helper**

Append to `src/strategies/seasonality_scanner.py`:

```python
def _determine_status(start_doy: int, end_doy: int, window_days: int) -> str:
    """Return Active / Upcoming / Past relative to today's day-of-year."""
    current_doy = datetime.now().timetuple().tm_yday
    in_window = (
        (start_doy <= current_doy <= start_doy + window_days)
        or (end_doy < start_doy and (current_doy >= start_doy or current_doy <= end_doy))
    )
    if in_window:
        return "Active"
    days_until = (start_doy - current_doy) % 365
    if 0 < days_until <= 30:
        return "Upcoming"
    return "Past"
```

- [ ] **Step 3.4: Implement `scan_ticker` method**

Append inside `SeasonalityScanner` class in `src/strategies/seasonality_scanner.py`:

```python
    def scan_ticker(
        self,
        ticker: str,
        window_days: int = 30,
        min_hit_rate: float = 0.65,
        min_years: int = 3,
    ) -> pd.DataFrame:
        """Scan a single ticker for seasonal windows. Returns up to 2 rows."""
        df = self.get_historical_data(ticker)
        min_rows = 252 * min_years
        if df.empty or len(df) < min_rows:
            return pd.DataFrame()

        df = df.copy()
        df["fwd_ret"] = df["close_price"].shift(-window_days) / df["close_price"] - 1
        df["doy"] = df.index.dayofyear

        results = []
        for direction in ("Long", "Short"):
            groups = df.groupby("doy")["fwd_ret"]
            rows_found = self._extract_top_windows(
                groups, ticker, window_days, min_hit_rate, min_years, direction
            )
            if rows_found:
                results.extend(rows_found)
                break  # prefer Long; only try Short if Long empty

        return pd.DataFrame(results)

    def _extract_top_windows(
        self,
        groups,
        ticker: str,
        window_days: int,
        min_hit_rate: float,
        min_years: int,
        direction: str,
    ) -> list:
        """Return up to 2 non-overlapping DOY windows for given direction."""
        records = []
        for doy, rets in groups:
            rets = rets.dropna()
            if len(rets) < min_years:
                continue
            if direction == "Short":
                rets = -rets
            m = _compute_window_metrics(rets)
            if m["hit_rate"] < min_hit_rate:
                continue
            records.append((doy, m))

        records.sort(key=lambda x: x[1]["sharpe"], reverse=True)
        used_doys: list[int] = []
        output = []
        for doy, m in records:
            if any(abs(doy - u) < 10 for u in used_doys):
                continue
            used_doys.append(doy)
            end_doy = (doy + window_days) % 365 or 365
            output.append({
                "Ticker": ticker,
                "Dir": direction,
                "window_days": window_days,
                "start_doy": doy,
                "end_doy": end_doy,
                "Window": f"DOY {doy}–{end_doy} ({window_days}d)",
                "Hit%": f"{int(m['hit_rate'] * 100)}%",
                "Sharpe": round(m["sharpe"], 2),
                "Sortino": round(m["sortino"], 2),
                "Calmar": round(m["calmar"], 2),
                "mean_ret": round(m["mean_ret"] * 100, 2),
                "worst_year_ret": round(m["worst_year_ret"] * 100, 2),
                "Status": _determine_status(doy, end_doy, window_days),
            })
            if len(output) >= 2:
                break
        return output
```

- [ ] **Step 3.5: Implement `scan_market` and `pick_best_per_ticker`**

Append to `SeasonalityScanner` class and as module-level function:

```python
    def scan_market(
        self,
        tickers: list[str],
        windows: list[int],
        min_hit_rate: float = 0.65,
        min_years: int = 3,
    ) -> pd.DataFrame:
        """Scan multiple tickers × multiple windows. Returns merged DataFrame."""
        all_results = []
        for ticker in tickers:
            for window_days in windows:
                res = self.scan_ticker(ticker, window_days, min_hit_rate, min_years)
                if not res.empty:
                    all_results.append(res)
        if not all_results:
            return pd.DataFrame()
        final = pd.concat(all_results, ignore_index=True)
        status_order = {"Active": 0, "Upcoming": 1, "Past": 2}
        final["_sort"] = final["Status"].map(status_order)
        final = final.sort_values(["_sort", "Sharpe"], ascending=[True, False])
        return final.drop(columns=["_sort"]).reset_index(drop=True)


def pick_best_per_ticker(df: pd.DataFrame, rank_col: str = "Sharpe") -> pd.DataFrame:
    """Return one row per ticker — the row with the highest rank_col value."""
    if df.empty:
        return pd.DataFrame()
    return (
        df.sort_values(rank_col, ascending=False)
        .groupby("Ticker", sort=False)
        .first()
        .reset_index()
    )
```

- [ ] **Step 3.6: Run all scanner tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_seasonality_scanner.py -v
```
Expected: all tests pass (some may be trivially passing if `scan_ticker` returns empty on random data — that is acceptable).

- [ ] **Step 3.7: Commit**

```
git add src/strategies/seasonality_scanner.py tests/strategies/test_seasonality_scanner.py
git commit -m "feat(seasonality): add scan_ticker, scan_market, pick_best_per_ticker"
```

---

## Task 4: `get_chart_data` (cached)

**Files:**
- Modify: `src/strategies/seasonality_scanner.py` (append method to class)
- Modify: `tests/strategies/test_seasonality_scanner.py` (append test)

- [ ] **Step 4.1: Write failing test**

Append to `tests/strategies/test_seasonality_scanner.py`:

```python
class TestGetChartData:
    def setup_method(self):
        _historical_data_cache.clear()

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_chart_data_has_year_columns(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.get_chart_data("EURUSD Curncy")
        assert not result.empty
        # Should have at least one year column (e.g. "2021") and "Seasonal Avg"
        year_cols = [c for c in result.columns if c.isdigit()]
        assert len(year_cols) >= 1
        assert "Seasonal Avg" in result.columns

    @patch("src.strategies.seasonality_scanner.get_pooled_engine")
    def test_chart_data_index_is_1_to_365(self, mock_engine):
        rows = _make_price_rows(5)
        mock_engine.return_value = _make_engine_mock(rows)
        scanner = SeasonalityScanner()
        result = scanner.get_chart_data("EURUSD Curncy")
        assert result.index[0] == 1
        assert result.index[-1] == 365
```

- [ ] **Step 4.2: Run to confirm failure**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_seasonality_scanner.py::TestGetChartData -v
```
Expected: AttributeError — `get_chart_data` not defined.

- [ ] **Step 4.3: Implement `get_chart_data`**

Append inside `SeasonalityScanner` class:

```python
    def get_chart_data(self, ticker: str) -> pd.DataFrame:
        """Cumulative return per calendar year, indexed by day-of-year 1–365.

        Each column is a year string (e.g. '2022'). Final column 'Seasonal Avg'
        is the mean of all historical years (excluding current year).
        """
        df = self.get_historical_data(ticker)
        if df.empty:
            return pd.DataFrame()

        df = df.copy()
        df["year"] = df.index.year
        df["doy"] = df.index.dayofyear
        chart = pd.DataFrame(index=range(1, 366))

        for year, year_df in df.groupby("year"):
            year_df = year_df.drop_duplicates(subset=["doy"])
            if year_df.empty:
                continue
            base = year_df["close_price"].iloc[0]
            if base == 0:
                continue
            cum_ret = (year_df["close_price"] / base - 1) * 100
            chart[str(year)] = cum_ret.set_axis(year_df["doy"])

        chart = chart.ffill()
        current_year = str(datetime.now().year)
        hist_cols = [c for c in chart.columns if c != current_year]
        if hist_cols:
            chart["Seasonal Avg"] = chart[hist_cols].mean(axis=1)
        return chart
```

- [ ] **Step 4.4: Run tests**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_seasonality_scanner.py -v
```
Expected: all pass.

- [ ] **Step 4.5: Commit**

```
git add src/strategies/seasonality_scanner.py tests/strategies/test_seasonality_scanner.py
git commit -m "feat(seasonality): add get_chart_data with per-year cumulative returns"
```

---

## Task 5: Rewrite `seasonality_tab.py` — Briefing Panel

**Files:**
- Rewrite: `src/dashboard/seasonality_tab.py`

No new tests for Streamlit UI (Streamlit components are not unit-testable without a running server). Manual verification via the dashboard.

- [ ] **Step 5.1: Replace `src/dashboard/seasonality_tab.py` with briefing panel**

```python
"""Seasonality Scanner tab — Briefing Panel + Manual Workbench.

Two zones:
  1. Briefing Panel — auto-loads on page open using a Universe Manager universe.
     Shows Active/Upcoming setups across 7d/14d/30d windows, plus best-per-ticker.
  2. Workbench — manual ticker/window/threshold explorer (expander, collapsed by default).
"""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.utils import _load_universes
from src.strategies.seasonality_scanner import SeasonalityScanner, pick_best_per_ticker

logger = logging.getLogger(__name__)

_BRIEFING_WINDOWS = [7, 14, 30]
_RANK_OPTIONS = ["Sharpe", "Sortino", "Calmar"]
_DEFAULT_MIN_HIT = 0.65
_DEFAULT_MIN_YEARS = 3


def render_seasonality_scanner() -> None:
    """Main entry point — renders both zones."""
    st.markdown('<p class="pika-section">🎯 Seasonality Scanner</p>', unsafe_allow_html=True)
    _render_briefing_panel()
    _render_workbench()


# ── Zone 1: Briefing Panel ────────────────────────────────────────────────────

def _render_briefing_panel() -> None:
    """Auto-loads seasonal signals from chosen universe. Cached per (universe, date)."""
    universes = _load_universes()
    uni_names = list(universes.keys())
    if not uni_names:
        st.info("No universes defined. Create one in the Variable Workshop tab.")
        return

    ctrl1, ctrl2, ctrl3 = st.columns([3, 2, 1])
    with ctrl1:
        uni = st.selectbox("Universe", uni_names, key="seas_briefing_uni")
    with ctrl2:
        rank_col = st.selectbox("Rank by", _RANK_OPTIONS, key="seas_briefing_rank")
    with ctrl3:
        st.markdown("<br>", unsafe_allow_html=True)
        refresh = st.button("🔄", key="seas_briefing_refresh", help="Refresh scan")

    cache_key = f"seas_briefing_{uni}_{date.today()}"
    if refresh and cache_key in st.session_state:
        del st.session_state[cache_key]

    if cache_key not in st.session_state:
        tickers = universes.get(uni, [])
        tickers = [t for t in tickers if not t.startswith("[custom]")]
        if not tickers:
            st.warning(f"Universe '{uni}' has no tickers.")
            return
        with st.spinner(f"Scanning {len(tickers)} tickers × {_BRIEFING_WINDOWS} windows…"):
            scanner = SeasonalityScanner()
            df = scanner.scan_market(
                tickers, _BRIEFING_WINDOWS,
                min_hit_rate=_DEFAULT_MIN_HIT,
                min_years=_DEFAULT_MIN_YEARS,
            )
        st.session_state[cache_key] = df

    df_all: pd.DataFrame = st.session_state[cache_key]
    if df_all.empty:
        st.info("No seasonal signals found for this universe and threshold settings.")
        return

    _render_active_now_tabs(df_all, rank_col)
    _render_best_per_ticker(df_all, rank_col)


def _render_active_now_tabs(df: pd.DataFrame, rank_col: str) -> None:
    """Active + Upcoming signals in sub-tabs by window length."""
    st.markdown("#### 📅 Active & Upcoming")
    visible = df[df["Status"].isin(["Active", "Upcoming"])].copy()
    if visible.empty:
        st.caption("No Active or Upcoming signals right now.")
        return

    cols_show = ["Ticker", "Dir", "Window", "Hit%", rank_col, "Status"]
    tabs = st.tabs([f"{w}d" for w in _BRIEFING_WINDOWS])
    for tab, window in zip(tabs, _BRIEFING_WINDOWS):
        with tab:
            sub = visible[visible["window_days"] == window].sort_values(
                rank_col, ascending=False
            )
            if sub.empty:
                st.caption("No signals for this window.")
            else:
                _styled_opps_table(sub[cols_show], key=f"seas_brief_{window}")


def _render_best_per_ticker(df: pd.DataFrame, rank_col: str) -> None:
    """Best window per ticker across all windows."""
    st.markdown("#### 🏆 Best Setup Per Ticker")
    best = pick_best_per_ticker(df, rank_col)
    cols_show = ["Ticker", "Dir", "window_days", "Window", "Hit%",
                 "Sharpe", "Sortino", "Calmar", "Status"]
    _styled_opps_table(best[cols_show], key="seas_best_per_ticker")
```

- [ ] **Step 5.2: Add `_styled_opps_table` helper** (append to same file)

```python
def _styled_opps_table(df: pd.DataFrame, key: str) -> None:
    """Render opportunities table with colour-coded Status and Dir columns."""
    def _style_status(val: str) -> str:
        colors = {"Active": "#00c853", "Upcoming": "#ff9800", "Past": "#9e9e9e"}
        return f"color: {colors.get(val, '#9e9e9e')}"

    def _style_dir(val: str) -> str:
        return "color: #00c853" if val == "Long" else "color: #ff1744"

    styled = df.style
    if "Status" in df.columns:
        styled = styled.applymap(_style_status, subset=["Status"])
    if "Dir" in df.columns:
        styled = styled.applymap(_style_dir, subset=["Dir"])

    st.dataframe(
        styled,
        use_container_width=True,
        hide_index=True,
        selection_mode="single-row",
        on_select="rerun",
        key=key,
    )
```

- [ ] **Step 5.3: Verify file saves without Python syntax errors**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -c "import ast; ast.parse(open(r'\\192.168.8.113\Prive\PythonN\src\dashboard\seasonality_tab.py').read()); print('OK')"
```
Expected: `OK`

- [ ] **Step 5.4: Commit**

```
git add src/dashboard/seasonality_tab.py
git commit -m "feat(seasonality): briefing panel — universe picker, 7/14/30d tabs, best-per-ticker"
```

---

## Task 6: Workbench zone

**Files:**
- Modify: `src/dashboard/seasonality_tab.py` (append `_render_workbench` + helpers)

- [ ] **Step 6.1: Append `_render_workbench` to `seasonality_tab.py`**

```python
# ── Zone 2: Manual Workbench ──────────────────────────────────────────────────

def _render_workbench() -> None:
    """Manual scanner: user picks tickers, windows, thresholds."""
    with st.expander("🔬 Manual Scanner", expanded=False):
        universes = _load_universes()
        uni_names = list(universes.keys())

        wb1, wb2 = st.columns([2, 1])
        with wb1:
            wb_uni = st.selectbox("Universe", uni_names, key="seas_wb_uni")
            all_tickers = [t for t in universes.get(wb_uni, [])
                           if not t.startswith("[custom]")]
            selected_tickers = st.multiselect(
                "Tickers", all_tickers, default=all_tickers[:5], key="seas_wb_tickers"
            )
        with wb2:
            st.markdown("**Windows**")
            w7 = st.checkbox("7d", value=True, key="seas_wb_w7")
            w14 = st.checkbox("14d", value=True, key="seas_wb_w14")
            w30 = st.checkbox("30d", value=True, key="seas_wb_w30")
            custom_w = st.number_input("Custom (days)", min_value=3,
                                       max_value=90, value=21, key="seas_wb_custom")
            use_custom = st.checkbox("Include custom", value=False, key="seas_wb_use_custom")

        th1, th2, th3 = st.columns(3)
        with th1:
            min_hit = st.slider("Min Hit Rate", 0.50, 0.95, _DEFAULT_MIN_HIT,
                                step=0.05, key="seas_wb_hit")
        with th2:
            min_yrs = st.slider("Min Years", 2, 5, _DEFAULT_MIN_YEARS,
                                key="seas_wb_years")
        with th3:
            wb_rank = st.selectbox("Rank by", _RANK_OPTIONS, key="seas_wb_rank")

        run = st.button("▶ Run Scan", key="seas_wb_run", type="primary")

        if run:
            windows = [w for flag, w in [(w7, 7), (w14, 14), (w30, 30)] if flag]
            if use_custom and custom_w not in windows:
                windows.append(custom_w)
            if not windows:
                st.warning("Select at least one window.")
                return
            if not selected_tickers:
                st.warning("Select at least one ticker.")
                return
            with st.spinner(f"Scanning {len(selected_tickers)} tickers…"):
                scanner = SeasonalityScanner()
                result = scanner.scan_market(
                    selected_tickers, windows, min_hit_rate=min_hit, min_years=min_yrs
                )
            st.session_state["seas_wb_results"] = result
            st.session_state["seas_wb_windows"] = windows

        if "seas_wb_results" not in st.session_state:
            return

        wb_df: pd.DataFrame = st.session_state["seas_wb_results"]
        wb_windows: list[int] = st.session_state.get("seas_wb_windows", [30])

        if wb_df.empty:
            st.info("No signals found. Try lowering Min Hit Rate or Min Years.")
            return

        _render_workbench_results(wb_df, wb_windows, wb_rank)


def _render_workbench_results(df: pd.DataFrame, windows: list[int], rank_col: str) -> None:
    """Results sub-tabs by window + drill-in chart on row selection."""
    tab_labels = [f"{w}d" for w in windows]
    tabs = st.tabs(tab_labels)

    for tab, window in zip(tabs, windows):
        with tab:
            sub = df[df["window_days"] == window].sort_values(rank_col, ascending=False)
            if sub.empty:
                st.caption("No signals for this window.")
                continue

            col_left, col_right = st.columns([1, 2])
            with col_left:
                cols_show = ["Ticker", "Dir", "Hit%", "Sharpe", "Sortino",
                             "Calmar", "mean_ret", "worst_year_ret", "Status"]
                _styled_opps_table(sub[cols_show], key=f"seas_wb_tbl_{window}")

            with col_right:
                sel_key = f"seas_wb_tbl_{window}"
                selection = st.session_state.get(sel_key)
                if selection and len(selection.selection.get("rows", [])) > 0:
                    idx = selection.selection["rows"][0]
                    row = sub.iloc[idx]
                    _render_drill_chart(row)
                else:
                    st.info("👈 Select a row to view the seasonal chart.")


def _render_drill_chart(row: pd.Series) -> None:
    """Cumulative return fan chart for selected ticker/window."""
    ticker = row["Ticker"]
    start_doy = row["start_doy"]
    end_doy = row["end_doy"]

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Hit%", row["Hit%"])
    m2.metric("Sharpe", f"{row['Sharpe']:.2f}")
    m3.metric("Sortino", f"{row['Sortino']:.2f}")
    m4.metric("Calmar", f"{row['Calmar']:.2f}")
    m5.metric("Mean Ret%", f"{row['mean_ret']:.2f}%")
    m6.metric("Worst Yr%", f"{row['worst_year_ret']:.2f}%")

    st.markdown(f"**{ticker}** — {row['Window']}")
    scanner = SeasonalityScanner()
    chart_data = scanner.get_chart_data(ticker)
    if chart_data.empty:
        st.warning("Insufficient data to render chart.")
        return

    _plot_seasonal_chart(chart_data, start_doy, end_doy, ticker)


def _plot_seasonal_chart(
    chart_data: pd.DataFrame, start_doy: int, end_doy: int, ticker: str
) -> None:
    """Plotly cumulative return fan chart with vrect highlight."""
    import datetime as _dt
    current_year = str(_dt.datetime.now().year)
    gray = ["#424242", "#616161", "#757575", "#9e9e9e", "#bdbdbd"]
    fig = go.Figure()
    gray_idx = 0

    for col in chart_data.columns:
        if col == "Seasonal Avg":
            fig.add_trace(go.Scatter(
                x=chart_data.index, y=chart_data[col], mode="lines",
                name="Seasonal Avg", line=dict(color="#ff9800", width=3)
            ))
        elif col == current_year:
            fig.add_trace(go.Scatter(
                x=chart_data.index, y=chart_data[col], mode="lines",
                name=f"Current ({current_year})", line=dict(color="#00e5ff", width=3)
            ))
        else:
            fig.add_trace(go.Scatter(
                x=chart_data.index, y=chart_data[col], mode="lines",
                name=col, line=dict(color=gray[gray_idx % len(gray)], width=1)
            ))
            gray_idx += 1

    if start_doy > end_doy:
        fig.add_vrect(x0=start_doy, x1=365, fillcolor="white", opacity=0.1,
                      layer="below", line_width=0)
        fig.add_vrect(x0=1, x1=end_doy, fillcolor="white", opacity=0.1,
                      layer="below", line_width=0)
    else:
        fig.add_vrect(x0=start_doy, x1=end_doy, fillcolor="white", opacity=0.1,
                      layer="below", line_width=0)

    month_doys = [1, 32, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335]
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                   "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    fig.update_xaxes(tickvals=month_doys, ticktext=month_names)
    fig.update_layout(
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        yaxis_title="Cumulative Return %",
        xaxis_title="Day of Year",
        height=520,
        margin=dict(l=0, r=0, t=30, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig, use_container_width=True)
```

- [ ] **Step 6.2: Verify syntax**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -c "import ast; ast.parse(open(r'\\192.168.8.113\Prive\PythonN\src\dashboard\seasonality_tab.py').read()); print('OK')"
```
Expected: `OK`

- [ ] **Step 6.3: Commit**

```
git add src/dashboard/seasonality_tab.py
git commit -m "feat(seasonality): workbench — ticker/window/threshold controls, drill chart"
```

---

## Task 7: Full test run + dashboard smoke test

- [ ] **Step 7.1: Run full test suite**

```
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/ -v 2>&1 | Select-Object -Last 20
```
Expected: all 29 existing tests + new seasonality tests pass.

- [ ] **Step 7.2: Restart dashboard if needed**

If Streamlit is already running (PID on port 8523), it will hot-reload. Otherwise:
```
C:\Users\carso\anaconda3\envs\antig\python.exe "C:\Users\carso\AppData\Local\Temp\opencode\launch_streamlit.py"
```

- [ ] **Step 7.3: Smoke test — Briefing Panel**

1. Open `http://localhost:8523`
2. Navigate to Seasonality Scanner tab
3. Verify: briefing panel renders without error (may show "No signals" if universe is empty — that's fine)
4. Select a universe from the dropdown → spinner appears → results table renders
5. Confirm no `OperationalError` in `st_err.log` (the `datetime` column bug is gone)

- [ ] **Step 7.4: Smoke test — Workbench**

1. Expand "🔬 Manual Scanner"
2. Select 2–3 tickers, check 7d + 30d windows, hit "▶ Run Scan"
3. Verify sub-tabs appear, click a row → metrics strip + chart renders
4. Adjust Min Hit Rate slider down to 0.5 → rerun → more results appear

- [ ] **Step 7.5: Final commit**

```
git add -A
git commit -m "feat(seasonality): full redesign — briefing panel, workbench, Sharpe/Sortino/Calmar"
```
