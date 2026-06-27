# QuantLib Pricer & FX Forward Scanner Fixes — Design Spec

**Date:** 2026-06-27
**Status:** Draft, awaiting user review
**Author:** Lead Orchestrator (brainstorming session)

---

## 1. Summary

This design addresses three bugs/features in the QuantLib Pricer tab and the FX Forward Scanner:

1. **Bug 1** — `KeyError: 'Tenor'` in the IR Curves tab when pulling live Bloomberg curves
2. **Bug 2** — FX Forward Scanner hardcodes the implied leg (always quote), and SN/TN/ON annualized rates visually spike without explanation
3. **Bug 3** — FX Forward Scanner has no awareness of month-end, quarter-end, year-end, IMM, or holiday "turns" that distort forward points

All changes are localized to existing modules plus one new file (`src/strategies/turn_detector.py`).

---

## 2. Goals & Non-Goals

### Goals
- Make the IR Curves tab robust to Bloomberg bulkref schema variations and empty responses
- Let the trader pick which leg of an FX pair to imply (quote vs base), with the convention that **USD is the major** in USD-quoted pairs
- Add a calendar-based "turn" detection system (5 types) with both a forward-looking banner and a historical per-observation flag
- Add a defensive `*` marker on SN/TN/ON rows in the forward scanner table

### Non-Goals
- No new day-count conventions (the existing hardcoded `360.0` stays — see Section 4.2)
- No "both" mode for the imply_leg choice (binary toggle only)
- No holiday list beyond US/EU/UK/JP/CN/HK/SG
- No integration with the Roll Monitor tab in this spec (deferred)
- No multi-region / multi-holiday support beyond what's listed above

---

## 3. Architecture

### 3.1 New module

| File | Purpose | ~Lines |
|---|---|---|
| `src/strategies/turn_detector.py` | Detect month-end, quarter-end, year-end, IMM, holiday windows from a date | 200 |

### 3.2 Modified modules

| File | Change |
|---|---|
| `src/pricing/ql_rates.py` | Defensive `fetch_curve` with field alias maps + static fallback |
| `src/strategies/fwdscanner.py` | `imply_leg` + `turn_types` params; SN/TN/ON row markers; turn banner |
| `src/dashboard/engines/fx_points_engine.py` | Plumb `imply_leg` + `turn_types` through |
| `src/dashboard/engines/rates_curve_engine.py` | Friendly fallback banner when BBG curve empty |
| `src/dashboard/quantlib_tab.py` | New UI: 1 radio (`imply_leg`), 1 multi-select (`turn_types`) |

### 3.3 New static config

| File | Purpose |
|---|---|
| `config/curve_overrides.json` | Static fallback dict keyed by `YCSW*` ticker |

### 3.4 New tests

| File | Tests |
|---|---|
| `tests/pricing/test_ql_rates.py` | `fetch_curve` field-alias parsing, static fallback, friendly empty response |
| `tests/strategies/test_turn_detector.py` | All 5 turn types, priority ordering, window sizes, asymmetric holiday, `next_turn` |
| `tests/strategies/test_fwdscanner.py` | `imply_leg="quote"` vs `"base"` formulas; invalid value rejected; SN row marking |
| `tests/dashboard/test_fx_points_engine.py` | Engine passes `imply_leg` + `turn_types` through; SN caption surfaced |

---

## 4. Bug 1 — "tenor" KeyError in IR Curves

### 4.1 Root cause

`src/pricing/ql_rates.py:148` does `row['Tenor']` after pivoting `bw.bulkref(ct, "CURVE_TENOR_RATES")`. The Bloomberg `CURVE_TENOR_RATES` bulkref response uses sub-field names that vary by curve and by Bloomberg schema version (commonly `Tenor`, `Tenor Ticker`, `Ticker`, or `Tenor Code` for the tenor label; `Mid Yield`, `Yield`, `Par Rate`, or `Rate` for the rate). The hardcoded access raises `KeyError: 'Tenor'` whenever the schema doesn't match.

### 4.2 Fix

**Step 1 — Alias map (defensive parser)**

```python
# src/pricing/ql_rates.py
TENOR_FIELD_ALIASES = ["Tenor", "Tenor Ticker", "Ticker", "Tenor Code", "Period"]
YIELD_FIELD_ALIASES = ["Mid Yield", "Yield", "Par Rate", "Rate", "Mid", "PX_LAST"]

def _resolve_field(columns: pd.Index, aliases: list[str], fallback: str) -> str:
    for a in aliases:
        if a in columns:
            return a
    return fallback
```

**Step 2 — Static fallback**

When `bulkref` returns empty/None or the parsed dict is empty, fall back to `config/curve_overrides.json` keyed by `YCSW*` ticker. The file ships with sensible defaults (e.g. `YCSW0490` → SOFR curve points) and the trader can extend it without code changes.

**Step 3 — Friendly dashboard banner**

`src/dashboard/engines/rates_curve_engine.py:build_auto_curve` returns `{'success': True, 'fallback': True, 'fallback_msg': "Bloomberg curve {ct} returned no data — using sample data"}` when both live and static paths are empty. The Streamlit tab renders this as `st.info(...)` instead of a raw traceback.

### 4.3 Day count — explicitly NOT changed

The user decided that the existing hardcoded `360.0` in the forward premium formula stays as-is. The 360/365 currency-by-currency split proposed in earlier discussion is **out of scope** for this spec.

---

## 5. Bug 2 — FX Forward Scanner: `imply_leg` + SN display

### 5.1 New engine input: `imply_leg`

```python
# src/strategies/fwdscanner.py
class ForwardScanner:
    def __init__(self, ccy_pair: str = "USDCNH", imply_leg: str = "quote"):
        if imply_leg not in ("quote", "base"):
            raise ValueError(f"imply_leg must be 'quote' or 'base', got {imply_leg!r}")
        self.pair = ccy_pair.upper().strip()
        self.imply_leg = imply_leg
        ...
```

**Formula behavior:**

| `imply_leg` | What gets implied | Formula |
|---|---|---|
| `"quote"` (default) | Quote currency yield | `imp_yld = base_zero + fwd_prem` |
| `"base"` | Base currency yield | `imp_yld = quote_zero - fwd_prem` |

For non-USD pairs like `EURGBP`, `EURJPY` the trader can now pick which leg's rate to solve for. The default `"quote"` preserves current behavior.

### 5.2 Column naming

The implied-yield column is renamed dynamically:
- `"quote"` mode → `{ccy} Implied Yield (%)` *(unchanged from current)*
- `"base"` mode → `{ccy} Implied Yield (base leg) (%)`

### 5.3 SN/TN/ON row marker

In `FXPointsEngine.get_forward_scanner_analysis`, after building the result df, the index is rewritten:
```python
df_fwd.index = [f"{t}*" if t in ("SN", "TN", "ON") else t for t in df_fwd.index]
```

A `st.caption("⚠️ SN/TN/ON rates are annualized — multiply by days/360 for period rate")` is rendered under the table.

---

## 6. Bug 3 — Turn / seasonality detection

### 6.1 New module: `src/strategies/turn_detector.py`

```python
"""
Calendar-based "turn" detector for FX markets.

Detects 5 types of calendar windows where seasonal flows distort forward
points / implied yields, based on the FX market microstructure literature
(see Section 6.5 for citations).
"""
from __future__ import annotations
import datetime as dt
from typing import Literal

TurnType = Literal["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"]

# Priority order — most specific wins when dates overlap
# (e.g. the 3rd Wed of Dec is both "IMM" and "Year-End" → return "IMM")
TURN_PRIORITY: list[str] = ["IMM", "Year-End", "Quarter-End", "Month-End", "Holiday"]

# Per-type window sizes (in business days), per academic literature
WINDOW_DAYS: dict[str, int] = {
    "Month-End":   3,   # Aydoğan & Booth (2003)
    "Quarter-End": 3,   # Borio et al. (2018) — BIS
    "Year-End":    5,   # Fei (2023)
    "IMM":         1,   # 3rd Wednesday of Mar/Jun/Sep/Dec
}

# Asymmetric holiday window — pre-holiday dominates per Fabozzi et al. (1994)
HOLIDAY_WINDOW_PRE: int = 3
HOLIDAY_WINDOW_POST: int = 1
```

### 6.2 Detection functions

```python
def _business_days_back(d: dt.date, n: int, _cal: dt.Calendar | None = None) -> list[dt.date]:
    """Return the last `n` business days up to and including `d`."""
    ...

def is_month_end(d: dt.date, window_days: int = 3) -> bool:
    """True if `d` is in the last `window_days` business days of the month."""
    last_bday = _last_business_day_of_month(d.year, d.month)
    return d >= _add_business_days(last_bday, -(window_days - 1))

def is_quarter_end(d: dt.date, window_days: int = 3) -> bool:
    """True if `d` is in the last `window_days` business days of Mar/Jun/Sep/Dec."""
    if d.month not in (3, 6, 9, 12):
        return False
    last_bday = _last_business_day_of_month(d.year, d.month)
    return d >= _add_business_days(last_bday, -(window_days - 1))

def is_year_end(d: dt.date, window_days: int = 5) -> bool:
    """True if `d` is in the last `window_days` business days of December."""
    if d.month != 12:
        return False
    last_bday = _last_business_day_of_month(d.year, 12)
    return d >= _add_business_days(last_bday, -(window_days - 1))

def is_imm(d: dt.date) -> bool:
    """True if `d` is the 3rd Wednesday of Mar/Jun/Sep/Dec (IMM expiry)."""
    if d.month not in (3, 6, 9, 12):
        return False
    # 3rd Wednesday: between the 15th and 21st
    if not (15 <= d.day <= 21):
        return False
    return d.weekday() == 2  # Wednesday

def is_holiday_window(
    d: dt.date,
    pre_days: int = HOLIDAY_WINDOW_PRE,
    post_days: int = HOLIDAY_WINDOW_POST,
) -> bool:
    """True if `d` is within `[pre_days, +post_days]` business days of any tracked holiday."""
    for h in _ALL_HOLIDAYS_FLAT:
        if _add_business_days(h, -pre_days) <= d <= _add_business_days(h, post_days):
            return True
    return False

TURN_CHECKS = {
    "Month-End": is_month_end,
    "Quarter-End": is_quarter_end,
    "Year-End": is_year_end,
    "IMM": lambda d: is_imm(d),
    "Holiday": is_holiday_window,
}
```

### 6.3 Public API

```python
def detect_turn(d: dt.date, types: list[str] | None = None) -> str:
    """
    Return the highest-priority turn type matching `d`, or '' if none.

    Priority: IMM > Year-End > Quarter-End > Month-End > Holiday.
    When multiple types match, the most specific (highest-priority) wins.
    `types` filters the set of considered types; None means all five.
    """
    active = set(types) if types else set(TURN_PRIORITY)
    for ttype in TURN_PRIORITY:  # iterate by global priority
        if ttype in active and TURN_CHECKS[ttype](d):
            return ttype
    return ""


def next_turn(
    from_date: dt.date,
    types: list[str] | None = None,
    lookahead_days: int = 60,
) -> tuple[dt.date | None, str]:
    """Return (next_turn_date, turn_type) within `lookahead_days`, or (None, '')."""
    for i in range(1, lookahead_days + 1):
        d = from_date + dt.timedelta(days=i)
        t = detect_turn(d, types)
        if t:
            return d, t
    return None, ""
```

### 6.4 Holiday calendar

Hardcoded list of US, EU, UK, JP, CN, HK, SG holidays from **2024 through 2030**, with weekend → next-Monday observance logic. Stored as a `dict[str, list[dt.date]]` keyed by region code, plus a flat `_ALL_HOLIDAYS_FLAT: list[dt.date]` for fast membership checks.

The calendar is **hardcoded**, not pulled from Bloomberg. Reasons:
- Zero Bloomberg cost
- Holiday dates are well-known in advance
- Trader can extend by editing the constant

**Regions covered:** US, EU (Eurozone), UK, JP, CN (mainland), HK, SG.

### 6.5 Academic citations

The detector design is grounded in:

- **Month-end:** Aydoğan, K. & Booth, G.G. (2003) "Calendar anomalies in the Turkish foreign exchange markets", *Applied Financial Economics* — found turn-of-month and pre-holiday effects.
- **Quarter-end:** Borio, C., Iqbal, M., McCauley, R. & McGuire, P. (2018) "The failure of covered interest parity: FX hedging demand and costly balance sheets", BIS — documents quarter- and year-end FX swap spread widening from bank window dressing. Kloks, P., McGuire, P., Ranaldo, A. & Sushko, V. (2023) "Bank positions in FX swaps: insights from CLS", *BIS Quarterly Review* — CLS data evidence. Allen, L. & Saunders, A. (1992) "Bank window dressing: Theory and evidence", *Journal of Banking & Finance* — foundational theory.
- **Year-end:** Fei, Y. (2023) "The Year-End Effect in the Foreign Exchange Market", PhD dissertation — novel seasonality in FX currency futures around the turn of the year.
- **IMM:** Ranaldo, A. (2023) "Foreign exchange swaps and cross-currency swaps", *Research Handbook of Financial Markets* — "IMM dates are of particular importance for FX markets because many FX swaps and other FX derivative contracts expire". Kloks, Mattille & Ranaldo (2024) "Hunting for dollars" — dollar borrowing spike peaks at IMM.
- **Holiday:** Fabozzi, F.J., Ma, C.K. & Briley, J.E. (1994) "Holiday trading in futures markets", *Journal of Finance* — "Holiday returns are the largest among all seasonal variations". Thatcher, J.S. & Blenman, L.P. (2001) "Synthetic Trades and Calendar Day Patterns", *Financial Review* — pre/post-holiday effects in Dollar/Sterling. van Houtum, W., Schweizer, N. & Methorst, T. (2024) "Intraday Seasonality in the FX Swap Market" — "Holidays are characterized by significantly different FX forward points behavior".

### 6.6 Wiring into the FX Forward Scanner

```python
# src/strategies/fwdscanner.py
from src.strategies.turn_detector import detect_turn, next_turn

class ForwardScanner:
    def __init__(self, ccy_pair="USDCNH", imply_leg="quote", turn_types=None):
        ...
        self.turn_types = turn_types  # None = all 5

    def _build_turn_banner(self) -> str:
        nd, ttype = next_turn(dt.date.today(), self.turn_types)
        if not ttype:
            return ""
        delta = (nd - dt.date.today()).days
        day_word = "day" if delta == 1 else "days"
        return f"📅 Next turn: **{ttype}** in {delta} {day_word} ({nd})"

    def get_turn_flags(self, hist_index: pd.DatetimeIndex) -> pd.Series:
        """Return a Series mapping each historical date to its turn type ('' if none)."""
        return pd.Series(
            [detect_turn(d.date(), self.turn_types) for d in hist_index],
            index=hist_index,
            name="Turn Type",
        )
```

### 6.7 Engine and UI

```python
# src/dashboard/engines/fx_points_engine.py
def get_forward_scanner_analysis(
    self,
    pair: str,
    shock_spot_pct: float = 0.0,
    shock_rate_bps: int = 0,
    imply_leg: str = "quote",
    turn_types: list[str] | None = None,   # NEW
) -> dict:
    scanner = ForwardScanner(ccy_pair=pair, imply_leg=imply_leg, turn_types=turn_types)
    ...
    return {
        ...,
        'turn_banner': scanner._build_turn_banner(),
    }
```

```python
# src/dashboard/quantlib_tab.py
turn_types_choice = st.multiselect(
    "Show turn types",
    options=["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"],
    default=["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"],
    key="fwd_turn_types",
)
...
res = engine.get_forward_scanner_analysis(
    fwd_pair, shock_spot_pct, shock_rate_bps,
    imply_leg=imply_leg, turn_types=turn_types_choice,
)
if res.get('turn_banner'):
    st.info(res['turn_banner'])
```

---

## 7. Engine input changes (consolidated)

| Param | Type | Default | New? | Notes |
|---|---|---|---|---|
| `pair` | `str` | `"USDCNH"` | no | unchanged |
| `shock_spot_pct` | `float` | `0.0` | no | unchanged |
| `shock_rate_bps` | `int` | `0` | no | unchanged |
| `imply_leg` | `Literal["quote","base"]` | `"quote"` | **NEW** | binary toggle |
| `turn_types` | `list[str] \| None` | `None` (all) | **NEW** | multi-select |

---

## 8. Data Flow

```
quantlib_tab.py
  ├── multiselect("Show turn types", default=[all 5])
  ├── radio("Imply", ["quote", "base"], index=0)
  ├── slider("Spot Shock (%)")
  ├── slider("Base Rate Shock (bps)")
  └── engine.get_forward_scanner_analysis(
        pair=..., shock_spot_pct=..., shock_rate_bps=...,
        imply_leg=imply_leg, turn_types=turn_types_choice
      )
        ↓
fx_points_engine.py
  ├── ForwardScanner(ccy_pair, imply_leg, turn_types)
  │     ↓
  │   src/strategies/fwdscanner.py
  │     ├── _parse_pair → base_ccy, quote_ccy
  │     ├── fetch_curve_for_ccy(base_ccy)
  │     ├── fetch_curve_for_ccy(quote_ccy)
  │     ├── ql_rates.create_ois_curve(base_dict, ...)
  │     ├── ql_rates.create_ois_curve(quote_dict, ...)
  │     ├── For each tenor:
  │     │     ├── fetch DS132 (days), PX_LAST (points)
  │     │     ├── fwd_prem = (pts/scale/spot) * (360/days) * 100
  │     │     ├── base_zero = base_curve.zeroRate(T)
  │     │     ├── quote_zero = quote_curve.zeroRate(T)
  │     │     ├── imp_yld = base_zero + fwd_prem  (imply_leg="quote")
  │     │     │        OR quote_zero - fwd_prem (imply_leg="base")
  │     │     ├── ... basis, z-score, momentum, signal
  │     ├── _build_turn_banner() → next_turn(today, turn_types)
  │     └── (return df_res)
  ├── SN/TN/ON row markers added
  ├── return {success, spot, base_info, quote_info, best_carry,
              df_styled, turn_banner, sn_caption, curve_signal, ...}
  ↓
quantlib_tab.py
  ├── st.info(turn_banner) if turn_banner else nothing
  ├── st.dataframe(df_styled, ...)
  ├── st.caption("⚠️ SN/TN/ON rates are annualized ...")
  ├── st.plotly_chart(fig_comp, ...)
  └── st.plotly_chart(fig_yld, ...)
```

---

## 9. Error handling

| Failure | Behavior |
|---|---|
| `bulkref` returns None/empty | Fall back to `config/curve_overrides.json` → if also empty, use sample data with `st.info` banner |
| `bulkref` schema uses unknown field name | `detect_turn` returns ''; field-alias resolver picks first matching column, logs warning |
| Invalid `imply_leg` value | `ValueError` at `ForwardScanner.__init__` |
| All 5 turn types deselected | `turn_types=[]` → `detect_turn` always returns `''`, no banner shown |
| Holiday calendar doesn't cover a date | `_ALL_HOLIDAYS_FLAT` is the canonical list; if a year is missing, the holiday is silently ignored (the date just isn't flagged as Holiday) |
| Bloomberg session unavailable | Existing behavior — `bw.bdp`/`bw.bdh` return None, scanner raises `ValueError(f"No valid forward tickers ...")` |

---

## 10. Testing

| Test | File | Asserts |
|---|---|---|
| `test_fetch_curve_field_aliases_ticker` | `tests/pricing/test_ql_rates.py` | mock bulkref returns `'Ticker'` field → parser finds tenor |
| `test_fetch_curve_field_aliases_mid_yield` | `tests/pricing/test_ql_rates.py` | mock bulkref returns `'Par Rate'` field → parser finds yield |
| `test_fetch_curve_empty_falls_back_to_static` | `tests/pricing/test_ql_rates.py` | bulkref returns empty → JSON loaded |
| `test_fetch_curve_static_also_empty` | `tests/pricing/test_ql_rates.py` | both fail → returns None |
| `test_imply_leg_quote_formula` | `tests/strategies/test_fwdscanner.py` | `imply_leg="quote"` → `imp_yld = base + fwd_prem` |
| `test_imply_leg_base_formula` | `tests/strategies/test_fwdscanner.py` | `imply_leg="base"` → `imp_yld = quote - fwd_prem` |
| `test_imply_leg_invalid_raises` | `tests/strategies/test_fwdscanner.py` | `imply_leg="both"` → `ValueError` |
| `test_imply_leg_default_unchanged` | `tests/strategies/test_fwdscanner.py` | default is `"quote"` |
| `test_sn_row_marked` | `tests/dashboard/test_fx_points_engine.py` | SN/TN/ON rows have `*` suffix |
| `test_sn_caption_present` | `tests/dashboard/test_fx_points_engine.py` | `'sn_caption'` in engine return dict |
| `test_turn_detector_month_end` | `tests/strategies/test_turn_detector.py` | `2024-01-31` (bday) → `"Month-End"` |
| `test_turn_detector_quarter_end` | `tests/strategies/test_turn_detector.py` | last bday of March → `"Quarter-End"` |
| `test_turn_detector_year_end` | `tests/strategies/test_turn_detector.py` | Dec 23-31 → `"Year-End"` |
| `test_turn_detector_imm` | `tests/strategies/test_turn_detector.py` | 3rd Wed of Mar 2024 (2024-03-20) → `"IMM"` |
| `test_turn_detector_holiday_pre` | `tests/strategies/test_turn_detector.py` | 2 bdays before US Christmas → `"Holiday"` |
| `test_turn_detector_priority_imm_over_quarter_end` | `tests/strategies/test_turn_detector.py` | 3rd Wed of Dec → `"IMM"` (not `"Quarter-End"`) |
| `test_turn_detector_priority_year_end_over_quarter_end` | `tests/strategies/test_turn_detector.py` | Dec 28 → `"Year-End"` (not `"Quarter-End"`) |
| `test_turn_detector_filter` | `tests/strategies/test_turn_detector.py` | `types=["IMM"]` → other types return `''` |
| `test_turn_detector_empty_filter` | `tests/strategies/test_turn_detector.py` | `types=[]` → all return `''` |
| `test_next_turn_finds_future_date` | `tests/strategies/test_turn_detector.py` | `next_turn(today)` returns valid future date |
| `test_next_turn_no_match_within_window` | `tests/strategies/test_turn_detector.py` | `lookahead_days=1` on a date with no turn → `(None, '')` |
| `test_engine_passes_imply_leg_through` | `tests/dashboard/test_fx_points_engine.py` | engine instantiates `ForwardScanner` with the passed `imply_leg` |
| `test_engine_passes_turn_types_through` | `tests/dashboard/test_fx_points_engine.py` | engine returns `'turn_banner'` key |
| `test_engine_returns_fallback_msg_on_empty_curve` | `tests/dashboard/test_fx_points_engine.py` | when `fetch_curve` returns None → `'fallback_msg'` is set |

---

## 11. Acceptance criteria

The design is complete when:

1. `pytest tests/pricing/test_ql_rates.py` — all curve parser tests pass
2. `pytest tests/strategies/test_turn_detector.py` — all 11 detector tests pass
3. `pytest tests/strategies/test_fwdscanner.py` — all `imply_leg` tests pass
4. `pytest tests/dashboard/test_fx_points_engine.py` — all engine plumbing tests pass
5. IR Curves tab no longer throws `KeyError: 'Tenor'` when Bloomberg schema varies
6. FX Forward Scanner tab shows the new "Imply" radio and "Show turn types" multi-select
7. Selecting `"base"` on EURGBP correctly flips the implied yield column
8. SN/TN/ON rows display with `*` suffix
9. Turn banner shows "Next turn: X in N days" or is empty if no turn in next 60 days
10. `ruff check .` and `mypy` pass on all modified files

---

## 12. Open questions / Future work

- **Multi-region holiday calendars** beyond US/EU/UK/JP/CN/HK/SG (e.g. India, Brazil, Mexico for EM pairs) — not in scope
- **Day count convention** — out of scope per Section 4.3
- **Roll Monitor turn detection** — the roll monitor has its own time series and would benefit from the same detector; deferred
- **"Both" imply_leg mode** — explicitly out of scope (binary toggle only)
- **Storing turn flags in the historical df** for the roll monitor — deferred to a separate spec
- **Dynamic holiday list** from Bloomberg (e.g. `WAPI` function) — not needed; hardcoded list is sufficient for 2024-2030

---

## 13. Glossary

- **TOM:** Turn of Month — last few business days of a calendar month
- **IMM:** International Monetary Market — CME's FX futures venue; expiry on the 3rd Wednesday of Mar/Jun/Sep/Dec
- **Covered interest parity (CIP):** No-arbitrage condition linking FX forward rates to interest rate differentials
- **Window dressing:** Bank behavior of temporarily reducing balance sheet items at quarter/year-end for regulatory reporting
- **Bulkref:** Bloomberg API for fetching curve data in a single call
- **DS132:** Bloomberg field — days to maturity for a forward
- **SN/TN/ON:** Spot Next / Tomorrow Next / Overnight — shortest-dated FX forward tenors (1 business day each)
- **OIS:** Overnight Index Swap — e.g. SOFR (USD), ESTR (EUR), SONIA (GBP), TONA (JPY)
