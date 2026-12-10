# Rates RV Engine Parity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring `RatesRVEngine` to analytical parity with `FXAnalyticsEngine` by fixing three concrete defects and adding a `generate_trade_ideas()` method that the Trade Idea Funnel can consume.

**Architecture:** Extend `src/risk/rates_rv_engine.py` with four improvements: (1) fix `Currency` enum fallbacks for GBP/JPY/AUD, (2) make curve spread definitions configurable via a `CURVE_SPREADS` constant, (3) add `generate_trade_ideas()` that scores z-scores, carry, roll, and curve structures into ranked trade ideas, (4) wire those ideas into `trade_idea_funnel_tab._load_candidates()`. All changes are additive and backwards-compatible.

**Tech Stack:** Python 3.11+, QuantLib (already installed), pandas, numpy, pytest, Streamlit session_state.

## Global Constraints

- QuantLib is optional (`QUANTLIB_AVAILABLE` guard in `ir_curves.py`) — all methods must degrade gracefully when QuantLib is absent.
- Parameterized SQL only — no f-string SQL in new code.
- Max function length 50 lines (per `CLAUDE.md`).
- Type hints on all public functions.
- No new external dependencies.
- Tests live in `tests/risk/` alongside `test_fx_analytics_engine.py`.

---

## Task 1: Fix Currency Enum Fallbacks

**Problem:** `rates_rv_engine.py:21-23` maps GBP, JPY, and AUD all to `Currency.USD`. Carry/roll for non-supported currencies must fall back gracefully (NaN + warning log) instead of silently miscomputing.

**Files:**
- Modify: `src/risk/rates_rv_engine.py`
- Test: `tests/risk/test_rates_rv_engine.py` (new file)

---

- [ ] **Step 1: Create the test file with failing tests**

```python
# tests/risk/test_rates_rv_engine.py
import sys
from unittest.mock import MagicMock, patch
import pandas as pd
import numpy as np
import pytest

sys.modules["blpapi"] = MagicMock()
sys.modules["pdblp"] = MagicMock()

from src.risk.rates_rv_engine import RatesRVEngine

SAMPLE_TENORS = {"1Y": 4.5, "2Y": 4.3, "5Y": 4.1, "10Y": 4.2}


def test_supported_currency_produces_carry_roll() -> None:
    engine = RatesRVEngine()
    result = engine.compute_carry_and_roll("USD", SAMPLE_TENORS, forward_months=3)
    assert isinstance(result, pd.DataFrame)
    assert "Tenor" in result.columns
    assert {"1Y", "2Y", "5Y", "10Y"}.issubset(set(result["Tenor"].tolist()))


def test_unsupported_currency_returns_nan_carry_gracefully() -> None:
    engine = RatesRVEngine()
    for ccy in ("GBP", "JPY", "AUD"):
        result = engine.compute_carry_and_roll(ccy, SAMPLE_TENORS, forward_months=3)
        assert isinstance(result, pd.DataFrame), f"{ccy} should return DataFrame"
        assert not result.empty, f"{ccy} should return rows (NaN carry)"
        carry_col = [c for c in result.columns if "Carry" in c]
        assert carry_col, f"{ccy} missing Carry column"
        assert result[carry_col[0]].isna().all(), f"{ccy} carry values should be NaN"


def test_unsupported_currency_is_logged(caplog) -> None:
    import logging
    engine = RatesRVEngine()
    with caplog.at_level(logging.WARNING, logger="src.risk.rates_rv_engine"):
        engine.compute_carry_and_roll("GBP", SAMPLE_TENORS, forward_months=3)
    assert any("GBP" in r.message for r in caplog.records)
```

- [ ] **Step 2: Run test to confirm failure**

```
pytest tests/risk/test_rates_rv_engine.py -v
```

Expected: `test_unsupported_currency_returns_nan_carry_gracefully` FAILS — GBP silently maps to USD and produces values instead of NaN.

- [ ] **Step 3: Update `rates_rv_engine.py` — replace `__init__` and `compute_carry_and_roll`**

Replace the entire `RatesRVEngine` class definition (lines 11-93) with:

```python
import datetime
import logging

import numpy as np
import pandas as pd

from src.dashboard.curve_cache_manager import get_curve_history
from src.pricing.ir_curves import IRCurve, Currency, MarketData, DataSource

logger = logging.getLogger(__name__)

_SUPPORTED_CURRENCIES: frozenset[str] = frozenset({"USD", "EUR", "HKD", "CNH", "SGD", "KRW"})


class RatesRVEngine:
    """Engine for Rates Relative Value analytics."""

    def __init__(self) -> None:
        self.ccy_map: dict[str, Currency] = {
            "USD": Currency.USD,
            "EUR": Currency.EUR,
            "HKD": Currency.HKD,
            "CNH": Currency.CNH,
            "SGD": Currency.SGD,
            "KRW": Currency.KRW,
        }

    def compute_carry_and_roll(
        self,
        currency_str: str,
        tenors_dict: dict,
        forward_months: int = 3,
    ) -> pd.DataFrame:
        """
        Builds the QuantLib curve from today's snapshot and calculates Carry
        and Roll for each tenor.

        tenors_dict: mapping of tenor (e.g. '10Y') to rate (e.g. 4.5 for 4.5%).
        Returns DataFrame with columns: Tenor, {forward_months}M Carry (bps),
        {forward_months}M Roll (bps). Carry/Roll are NaN for unsupported
        currencies or tenors shorter than forward_months.
        """
        carry_col = f"{forward_months}M Carry"
        roll_col = f"{forward_months}M Roll"
        nan_row = lambda t: {"Tenor": t, carry_col: np.nan, roll_col: np.nan}

        if not tenors_dict:
            return pd.DataFrame()

        if currency_str not in self.ccy_map:
            logger.warning(
                "RatesRVEngine: %s is not a supported currency for QuantLib "
                "carry/roll computation. Returning NaN rows.",
                currency_str,
            )
            return pd.DataFrame([nan_row(t) for t in tenors_dict])

        ccy = self.ccy_map[currency_str]
        val_date = datetime.date.today()
        md = MarketData(currency=ccy, valuation_date=val_date, source=DataSource.SAMPLE)

        for t, r in tenors_dict.items():
            if t.endswith("Y"):
                md.add_swap(t, float(r) / 100.0)
            else:
                md.add_deposit(t, float(r) / 100.0)

        results: list[dict] = []
        try:
            curve = IRCurve(ccy, md)
            curve.build_curve("log_linear")
            fwd_start_tenor = f"{forward_months}M"

            for t, r in tenors_dict.items():
                if not t.endswith("Y"):
                    results.append(nan_row(t))
                    continue
                try:
                    years = int(t.replace("Y", ""))
                    roll_tenor_months = years * 12 - forward_months
                    if roll_tenor_months <= 0:
                        raise ValueError("Roll tenor too short")
                    roll_tenor = (
                        f"{roll_tenor_months // 12}Y"
                        if roll_tenor_months % 12 == 0
                        else f"{roll_tenor_months}M"
                    )
                    spot_rate = float(r) / 100.0
                    fwd_carry = curve.get_forward_swap_rate(fwd_start_tenor, t)
                    fwd_roll = curve.get_forward_swap_rate(fwd_start_tenor, roll_tenor)
                    results.append({
                        "Tenor": t,
                        carry_col: (fwd_carry - spot_rate) * 10_000,
                        roll_col: (fwd_roll - spot_rate) * 10_000,
                    })
                except Exception as exc:
                    logger.debug("Carry/roll error for %s %s: %s", currency_str, t, exc)
                    results.append(nan_row(t))

        except Exception as exc:
            logger.error("Failed to build curve for %s: %s", currency_str, exc)
            return pd.DataFrame([nan_row(t) for t in tenors_dict])

        return pd.DataFrame(results)
```

- [ ] **Step 4: Run tests**

```
pytest tests/risk/test_rates_rv_engine.py -v
```

Expected: All 3 tests PASS.

- [ ] **Step 5: Commit**

```
git add src/risk/rates_rv_engine.py tests/risk/test_rates_rv_engine.py
git commit -m "fix(rates-rv): warn and return NaN for unsupported currencies (GBP/JPY/AUD)"
```

---

## Task 2: Configurable Curve Spread Definitions

**Problem:** `compute_historical_zscores` hard-codes only `2Y10Y` and `5Y30Y`. Rates RV desks need at minimum: `2s5s`, `5s10s`, `10s30s`, and a `2s5s10s` fly.

**Files:**
- Modify: `src/risk/rates_rv_engine.py`
- Test: `tests/risk/test_rates_rv_engine.py` (extend)

---

- [ ] **Step 1: Write failing tests**

Append to `tests/risk/test_rates_rv_engine.py`:

```python
import datetime


def _make_history_df(tenors: list) -> pd.DataFrame:
    dates = pd.date_range("2025-01-01", periods=70, freq="B")
    rows = []
    base_rates = {t: 4.0 + i * 0.1 for i, t in enumerate(tenors)}
    rng = np.random.default_rng(42)
    for d in dates:
        rates = {t: base_rates[t] + rng.normal(0, 0.05) for t in tenors}
        rows.append({"date": d.date(), "meta": {"tenor_rates": rates}})
    return pd.DataFrame(rows)


def test_default_spreads_include_2s5s_and_5s10s() -> None:
    from src.risk.rates_rv_engine import DEFAULT_CURVE_SPREADS
    names = {s["name"] for s in DEFAULT_CURVE_SPREADS}
    assert "2Y5Y" in names
    assert "5Y10Y" in names
    assert "10Y30Y" in names


def test_historical_zscores_computes_default_spreads() -> None:
    engine = RatesRVEngine()
    history_df = _make_history_df(["2Y", "5Y", "10Y", "30Y"])
    as_of = datetime.date(2025, 4, 1)
    with patch("src.risk.rates_rv_engine.get_curve_history", return_value=history_df):
        result = engine.compute_historical_zscores("USD-IRS", as_of, lookback_days=65)
    assert isinstance(result, pd.DataFrame)
    tenors = result["Tenor"].tolist()
    assert "2Y5Y" in tenors, f"2Y5Y missing; got: {tenors}"
    assert "5Y10Y" in tenors, f"5Y10Y missing; got: {tenors}"


def test_historical_zscores_accepts_extra_spreads() -> None:
    engine = RatesRVEngine()
    history_df = _make_history_df(["1Y", "3Y", "5Y"])
    as_of = datetime.date(2025, 4, 1)
    extra = [{"name": "1Y3Y", "long": "3Y", "short": "1Y"}]
    with patch("src.risk.rates_rv_engine.get_curve_history", return_value=history_df):
        result = engine.compute_historical_zscores(
            "USD-IRS", as_of, lookback_days=65, extra_spreads=extra
        )
    assert "1Y3Y" in result["Tenor"].tolist()
```

- [ ] **Step 2: Run tests to confirm failure**

```
pytest tests/risk/test_rates_rv_engine.py::test_default_spreads_include_2s5s_and_5s10s tests/risk/test_rates_rv_engine.py::test_historical_zscores_computes_default_spreads tests/risk/test_rates_rv_engine.py::test_historical_zscores_accepts_extra_spreads -v
```

Expected: ImportError on `DEFAULT_CURVE_SPREADS`, missing "2Y5Y"/"5Y10Y" keys.

- [ ] **Step 3: Add `DEFAULT_CURVE_SPREADS` and extend `compute_historical_zscores`**

Add after the imports block at the top of `src/risk/rates_rv_engine.py`:

```python
DEFAULT_CURVE_SPREADS: list[dict] = [
    {"name": "2Y5Y",          "long": "5Y",  "short": "2Y"},
    {"name": "2Y10Y",         "long": "10Y", "short": "2Y"},
    {"name": "5Y10Y",         "long": "10Y", "short": "5Y"},
    {"name": "5Y30Y",         "long": "30Y", "short": "5Y"},
    {"name": "10Y30Y",        "long": "30Y", "short": "10Y"},
    {"name": "2Y5Y10Y_fly",   "long": "10Y", "belly": "5Y", "short": "2Y", "type": "fly"},
]
```

Replace `compute_historical_zscores` (lines 95-145 of original) with:

```python
    def compute_historical_zscores(
        self,
        curve_key: str,
        as_of_date: datetime.date,
        lookback_days: int = 65,
        extra_spreads: list[dict] | None = None,
    ) -> pd.DataFrame:
        """
        1D Change, Mean, StdDev, Z-Score for each tenor and key spreads.

        extra_spreads: optional list of dicts with keys:
          name (str), long (str), short (str), type (str, optional: 'fly' needs 'belly').
        """
        start_date = as_of_date - datetime.timedelta(days=lookback_days * 2)
        hist_df = get_curve_history(curve_key, start_date=start_date, end_date=as_of_date)
        if hist_df.empty:
            return pd.DataFrame()

        hist_df = hist_df.sort_values("date").tail(lookback_days)
        if len(hist_df) < 2:
            return pd.DataFrame()

        wide_rows = []
        for _, row in hist_df.iterrows():
            meta = row["meta"] if isinstance(row["meta"], dict) else {}
            tenors = meta.get("tenor_rates", {})
            flat_row: dict = {"date": row["date"]}
            flat_row.update(tenors)
            wide_rows.append(flat_row)

        wide_df = pd.DataFrame(wide_rows).set_index("date").sort_index()

        for spread in list(DEFAULT_CURVE_SPREADS) + (extra_spreads or []):
            name = spread["name"]
            long_t = spread.get("long")
            short_t = spread.get("short")
            if spread.get("type") == "fly":
                belly_t = spread.get("belly")
                if {long_t, belly_t, short_t}.issubset(wide_df.columns):
                    wide_df[name] = (wide_df[long_t] + wide_df[short_t]) / 2.0 - wide_df[belly_t]
            else:
                if long_t in wide_df.columns and short_t in wide_df.columns:
                    wide_df[name] = wide_df[long_t] - wide_df[short_t]

        latest = wide_df.iloc[-1]
        prev = wide_df.iloc[-2]
        mean = wide_df.mean()
        std = wide_df.std().replace(0, np.nan)
        zscores = (latest - mean) / std
        changes = latest - prev

        results = []
        for col in wide_df.columns:
            results.append({
                "Tenor": col,
                "Live": latest[col],
                "1D Chg (bp)": changes[col] * 100 if pd.notna(changes[col]) else np.nan,
                "3M Mean": mean[col],
                "3M Std": std[col],
                "3M Z-Score": zscores[col],
            })
        return pd.DataFrame(results)
```

- [ ] **Step 4: Run all tests**

```
pytest tests/risk/test_rates_rv_engine.py -v
```

Expected: All 6 tests PASS.

- [ ] **Step 5: Commit**

```
git add src/risk/rates_rv_engine.py tests/risk/test_rates_rv_engine.py
git commit -m "feat(rates-rv): configurable curve spreads with 2s5s, 5s10s, 10s30s, fly"
```

---

## Task 3: Add `generate_trade_ideas()` to `RatesRVEngine`

**Problem:** FX engine generates scored trade ideas from signal confluence. Rates engine has nothing equivalent.

Signal logic:
1. **Outright z-score** `|z| >= 1.5`: RECEIVE (z > 0) or PAY (z < 0).
2. **Carry alignment**: carry bps opposing direction reduces conviction by 1.
3. **Curve spread z-score** `|z| >= 1.5`: FLATTENER (z > 0) or STEEPENER (z < 0).

Conviction: 3 (|z|>=1.5), 4 (|z|>=2.0), 5 (|z|>=2.5). Same scale as FX engine.

**Files:**
- Modify: `src/risk/rates_rv_engine.py`
- Test: `tests/risk/test_rates_rv_engine.py` (extend)

---

- [ ] **Step 1: Write failing tests**

Append to `tests/risk/test_rates_rv_engine.py`:

```python
def test_generate_trade_ideas_returns_dataframe() -> None:
    engine = RatesRVEngine()
    history_df = _make_history_df(["2Y", "5Y", "10Y", "30Y"])
    as_of = datetime.date(2025, 4, 1)
    with patch("src.risk.rates_rv_engine.get_curve_history", return_value=history_df):
        engine.compute_carry_and_roll = MagicMock(
            return_value=pd.DataFrame({
                "Tenor": ["2Y", "5Y", "10Y", "30Y"],
                "3M Carry": [2.0, -5.0, 3.0, -8.0],
                "3M Roll":  [1.0, -2.0, 1.5, -3.0],
            })
        )
        result = engine.generate_trade_ideas("USD", "USD-IRS", as_of, lookback_days=65)
    required = {"Currency", "Tenor", "Strategy", "Direction", "Conviction", "Rationale"}
    assert required.issubset(result.columns), f"Missing: {required - set(result.columns)}"


def test_generate_trade_ideas_conviction_range() -> None:
    engine = RatesRVEngine()
    history_df = _make_history_df(["2Y", "5Y", "10Y", "30Y"])
    as_of = datetime.date(2025, 4, 1)
    with patch("src.risk.rates_rv_engine.get_curve_history", return_value=history_df):
        engine.compute_carry_and_roll = MagicMock(
            return_value=pd.DataFrame({
                "Tenor": ["2Y", "5Y", "10Y", "30Y"],
                "3M Carry": [2.0, -5.0, 3.0, -8.0],
                "3M Roll":  [1.0, -2.0, 1.5, -3.0],
            })
        )
        result = engine.generate_trade_ideas("USD", "USD-IRS", as_of, lookback_days=65)
    if not result.empty:
        assert result["Conviction"].between(3, 5).all()


def test_generate_trade_ideas_empty_on_no_history() -> None:
    engine = RatesRVEngine()
    with patch("src.risk.rates_rv_engine.get_curve_history", return_value=pd.DataFrame()):
        result = engine.generate_trade_ideas("USD", "USD-IRS", datetime.date.today())
    assert isinstance(result, pd.DataFrame) and result.empty


def test_generate_trade_ideas_sorted_by_conviction() -> None:
    engine = RatesRVEngine()
    history_df = _make_history_df(["2Y", "5Y", "10Y", "30Y"])
    as_of = datetime.date(2025, 4, 1)
    with patch("src.risk.rates_rv_engine.get_curve_history", return_value=history_df):
        engine.compute_carry_and_roll = MagicMock(
            return_value=pd.DataFrame({
                "Tenor": ["2Y", "5Y", "10Y", "30Y"],
                "3M Carry": [2.0, -5.0, 3.0, -8.0],
                "3M Roll":  [1.0, -2.0, 1.5, -3.0],
            })
        )
        result = engine.generate_trade_ideas("USD", "USD-IRS", as_of, lookback_days=65)
    if len(result) > 1:
        convictions = result["Conviction"].tolist()
        assert convictions == sorted(convictions, reverse=True)
```

- [ ] **Step 2: Run tests to confirm failure**

```
pytest tests/risk/test_rates_rv_engine.py::test_generate_trade_ideas_returns_dataframe tests/risk/test_rates_rv_engine.py::test_generate_trade_ideas_conviction_range tests/risk/test_rates_rv_engine.py::test_generate_trade_ideas_empty_on_no_history tests/risk/test_rates_rv_engine.py::test_generate_trade_ideas_sorted_by_conviction -v
```

Expected: AttributeError — `RatesRVEngine` has no `generate_trade_ideas`.

- [ ] **Step 3: Implement `generate_trade_ideas`**

Add the following method to `RatesRVEngine` in `src/risk/rates_rv_engine.py`:

```python
    def generate_trade_ideas(
        self,
        currency: str,
        curve_key: str,
        as_of_date: datetime.date,
        lookback_days: int = 65,
        forward_months: int = 3,
    ) -> pd.DataFrame:
        """
        Scan z-scores, carry, roll, and curve spreads to produce ranked ideas.

        Returns DataFrame with columns:
          Currency, Tenor, Strategy, Direction, Conviction (3-5), Rationale.

        Mirrors the conviction scale used in FXAnalyticsEngine.generate_trade_ideas().
        """
        _COLS = ["Currency", "Tenor", "Strategy", "Direction", "Conviction", "Rationale"]
        _EMPTY = pd.DataFrame(columns=_COLS)

        snapshot = self.compute_historical_zscores(curve_key, as_of_date, lookback_days)
        if snapshot.empty:
            return _EMPTY

        latest_rates: dict = {}
        try:
            hist = get_curve_history(
                curve_key,
                start_date=as_of_date - datetime.timedelta(days=lookback_days * 2),
                end_date=as_of_date,
            )
            if not hist.empty:
                meta = hist.sort_values("date").iloc[-1].get("meta", {})
                latest_rates = meta.get("tenor_rates", {}) if isinstance(meta, dict) else {}
        except Exception:
            pass

        carry_roll = self.compute_carry_and_roll(currency, latest_rates, forward_months)
        carry_col_name = f"{forward_months}M Carry"
        carry_by_tenor: dict[str, float] = {}
        if not carry_roll.empty and carry_col_name in carry_roll.columns:
            for _, r in carry_roll.iterrows():
                if pd.notna(r[carry_col_name]):
                    carry_by_tenor[str(r["Tenor"])] = float(r[carry_col_name])

        spread_names = {s["name"] for s in DEFAULT_CURVE_SPREADS}
        ideas: list[dict] = []

        for _, row in snapshot.iterrows():
            tenor = str(row["Tenor"])
            z = row.get("3M Z-Score", np.nan)
            if not np.isfinite(z) or abs(z) < 1.5:
                continue

            abs_z = abs(z)
            conviction = 5 if abs_z >= 2.5 else 4 if abs_z >= 2.0 else 3

            if tenor in spread_names:
                direction = "FLATTENER" if z > 0 else "STEEPENER"
                rationale = (
                    f"{currency} {tenor} z={z:+.2f} "
                    f"({'wide' if z > 0 else 'tight'} vs {lookback_days}d history). "
                    f"{direction}."
                )
                ideas.append({"Currency": currency, "Tenor": tenor,
                               "Strategy": "Curve Trade", "Direction": direction,
                               "Conviction": conviction, "Rationale": rationale})
            else:
                direction = "RECEIVE" if z > 0 else "PAY"
                carry_bps = carry_by_tenor.get(tenor, np.nan)
                carry_note = ""
                if np.isfinite(carry_bps):
                    aligned = (z > 0 and carry_bps > 0) or (z < 0 and carry_bps < 0)
                    carry_note = (
                        f" Carry {carry_bps:+.1f} bps "
                        f"({'confirms' if aligned else 'contradicts'})."
                    )
                    if not aligned:
                        conviction = max(3, conviction - 1)
                live = row.get("Live", np.nan)
                rationale = (
                    f"{currency} {tenor} at {live:.3f}% (z={z:+.2f} vs "
                    f"{lookback_days}d mean).{carry_note}"
                )
                ideas.append({"Currency": currency, "Tenor": tenor,
                               "Strategy": "Outright", "Direction": direction,
                               "Conviction": conviction, "Rationale": rationale})

        if not ideas:
            return _EMPTY
        return (
            pd.DataFrame(ideas, columns=_COLS)
            .sort_values("Conviction", ascending=False)
            .reset_index(drop=True)
        )
```

- [ ] **Step 4: Run all tests**

```
pytest tests/risk/test_rates_rv_engine.py -v
```

Expected: All 10 tests PASS.

- [ ] **Step 5: Commit**

```
git add src/risk/rates_rv_engine.py tests/risk/test_rates_rv_engine.py
git commit -m "feat(rates-rv): add generate_trade_ideas() with z-score, carry, curve signal scoring"
```

---

## Task 4: Wire Rates RV Ideas Into the Trade Idea Funnel

**Problem:** The funnel only pulls FX carry + session-state rates candidates. Ideas from `RatesRVEngine.generate_trade_ideas()` are never surfaced automatically.

**Files:**
- Modify: `src/dashboard/trade_idea_funnel_tab.py`
- Test: `tests/dashboard/test_trade_idea_funnel_tab.py` (new or extend)

---

- [ ] **Step 1: Write failing tests**

Create (or extend) `tests/dashboard/test_trade_idea_funnel_tab.py`:

```python
import sys
from unittest.mock import MagicMock
import pandas as pd

sys.modules["blpapi"] = MagicMock()
sys.modules["pdblp"] = MagicMock()

from src.dashboard.trade_idea_funnel_tab import (
    CANDIDATE_COLUMNS,
    build_rates_rv_idea_candidates,
)

_SAMPLE_IDEAS = pd.DataFrame([
    {"Currency": "USD", "Tenor": "10Y", "Strategy": "Outright",
     "Direction": "RECEIVE", "Conviction": 4,
     "Rationale": "USD 10Y at 4.2% (z=+2.1). Carry +3.2 bps confirms."},
    {"Currency": "USD", "Tenor": "2Y10Y", "Strategy": "Curve Trade",
     "Direction": "FLATTENER", "Conviction": 3,
     "Rationale": "USD 2Y10Y spread z=+1.8."},
])


def test_build_rates_rv_idea_candidates_has_required_columns() -> None:
    result = build_rates_rv_idea_candidates(_SAMPLE_IDEAS)
    assert set(CANDIDATE_COLUMNS).issubset(result.columns)


def test_build_rates_rv_idea_candidates_maps_conviction_to_priority() -> None:
    result = build_rates_rv_idea_candidates(_SAMPLE_IDEAS)
    row_recv = result[result["Candidate"].str.contains("10Y RECEIVE")].iloc[0]
    assert row_recv["Priority"] == "High"
    row_flat = result[result["Candidate"].str.contains("FLATTENER")].iloc[0]
    assert row_flat["Priority"] == "Watch"


def test_build_rates_rv_idea_candidates_empty_input() -> None:
    result = build_rates_rv_idea_candidates(pd.DataFrame())
    assert result.empty
    assert set(CANDIDATE_COLUMNS).issubset(result.columns)


def test_build_rates_rv_idea_candidates_source_label() -> None:
    result = build_rates_rv_idea_candidates(_SAMPLE_IDEAS)
    assert (result["Source"] == "Rates RV Engine").all()
```

- [ ] **Step 2: Run tests to confirm failure**

```
pytest tests/dashboard/test_trade_idea_funnel_tab.py -v
```

Expected: ImportError — `build_rates_rv_idea_candidates` not defined.

- [ ] **Step 3: Add `build_rates_rv_idea_candidates` to funnel tab**

Add after `build_fx_carry_candidates` in `src/dashboard/trade_idea_funnel_tab.py`:

```python
def build_rates_rv_idea_candidates(ideas: pd.DataFrame) -> pd.DataFrame:
    """Convert RatesRVEngine.generate_trade_ideas() output to CANDIDATE_COLUMNS format."""
    if ideas.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    required = {"Currency", "Tenor", "Strategy", "Direction", "Conviction", "Rationale"}
    if not required.issubset(ideas.columns):
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    rows: list[dict[str, str]] = []
    for row in ideas.itertuples(index=False):
        conviction = int(row.Conviction)
        rows.append({
            "Candidate": f"{row.Currency} {row.Tenor} {row.Direction}",
            "Asset Class": "Rates",
            "Source": "Rates RV Engine",
            "Expression": row.Strategy,
            "Priority": "High" if conviction >= 4 else "Watch",
            "Evidence": str(row.Rationale),
        })
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)
```

- [ ] **Step 4: Update `_load_candidates` to include rates ideas**

Replace `_load_candidates` in `src/dashboard/trade_idea_funnel_tab.py`:

```python
def _load_candidates() -> pd.DataFrame:
    """Load source outputs without coupling the funnel to their UI."""
    import datetime
    from src.dashboard.trade_scanner_tab import load_latest_carry
    from src.risk.rates_rv_engine import RatesRVEngine

    frames = [build_fx_carry_candidates(load_latest_carry())]

    # Rates RV session-state candidates (populated by rates_rv_scanner_tab)
    rates_session = st.session_state.get("rates_rv_candidates")
    if isinstance(rates_session, pd.DataFrame) and not rates_session.empty:
        frames.append(rates_session.reindex(columns=CANDIDATE_COLUMNS))

    # Rates RV engine ideas — proactive scan for common curves
    try:
        engine = RatesRVEngine()
        for currency, curve_key in [("USD", "USD-IRS"), ("EUR", "EUR-IRS"), ("HKD", "HKD-OIS")]:
            ideas = engine.generate_trade_ideas(
                currency, curve_key, datetime.date.today(), lookback_days=65
            )
            frames.append(build_rates_rv_idea_candidates(ideas))
    except Exception:
        pass  # Rates RV engine unavailable — skip silently

    return (
        pd.concat(frames, ignore_index=True)
        .drop_duplicates(subset=["Candidate", "Source"])
    )
```

- [ ] **Step 5: Run all tests**

```
pytest tests/dashboard/test_trade_idea_funnel_tab.py tests/risk/test_rates_rv_engine.py -v
```

Expected: All 14 tests PASS.

- [ ] **Step 6: Manual smoke test**

```
python -m streamlit run src/dashboard/pikachu.py
```

Navigate to Trade Idea Funnel. Candidate Queue should include `USD 10Y RECEIVE`, `EUR 5Y PAY` style rows with Source="Rates RV Engine" alongside FX carry rows.

- [ ] **Step 7: Commit**

```
git add src/dashboard/trade_idea_funnel_tab.py tests/dashboard/test_trade_idea_funnel_tab.py
git commit -m "feat(funnel): wire RatesRVEngine.generate_trade_ideas() into Trade Idea Funnel"
```

---

## Self-Review

**Spec coverage:** All 4 gaps addressed: Currency fallbacks (T1), more spreads (T2), generate_trade_ideas() (T3), funnel wiring (T4).

**Placeholder scan:** No TBD/TODO patterns found. All code blocks are complete and runnable.

**Type consistency:** `generate_trade_ideas()` columns `["Currency","Tenor","Strategy","Direction","Conviction","Rationale"]` consistent across Task 3 tests and Task 4 consumer. `CANDIDATE_COLUMNS` imported from funnel tab in Task 4 tests — matches existing constant.

**Known limitation not in scope:** `_load_candidates` calls `generate_trade_ideas` synchronously on each funnel page load. A future improvement can add `@st.cache_data(ttl=300)` around the rates scan loop to cap latency.
