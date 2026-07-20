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
