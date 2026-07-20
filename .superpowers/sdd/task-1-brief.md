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
