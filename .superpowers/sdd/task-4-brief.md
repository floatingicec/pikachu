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

Expected: ImportError - `build_rates_rv_idea_candidates` not defined.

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

    # Rates RV engine ideas - proactive scan for common curves
    try:
        engine = RatesRVEngine()
        for currency, curve_key in [("USD", "USD-IRS"), ("EUR", "EUR-IRS"), ("HKD", "HKD-OIS")]:
            ideas = engine.generate_trade_ideas(
                currency, curve_key, datetime.date.today(), lookback_days=65
            )
            frames.append(build_rates_rv_idea_candidates(ideas))
    except Exception:
        pass  # Rates RV engine unavailable - skip silently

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
