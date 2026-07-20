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

Expected: AttributeError - `RatesRVEngine` has no `generate_trade_ideas`.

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
