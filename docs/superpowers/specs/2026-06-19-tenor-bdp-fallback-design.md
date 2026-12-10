# Tenor-Level BDP Fallback for Curve Preload

## Problem

Two preload-enabled curves — `USD-IRS` (YCSW0049 Index) and `CNY-3m` (YCSW0139 Index) — do not support `CURVE_TENOR_RATES` bulkref. Bloomberg returns a single NaN row, so `_parse_bulkref_result()` returns `None` and the preload fails.

Both curves *do* expose their individual tenor points as separate Bloomberg tickers that work via `bdp()`.

## Solution: BDP Tenor Fallback

Add a `tenor_ticker_fallback` mapping in `curve_registry.json` for these two curves, mapping tenor labels to individual Bloomberg tickers. When `bulkref()` + `_parse_bulkref_result()` returns no data, attempt a single `bdp()` call fetching all tenor tickers simultaneously.

## Design

### 1. Registry Schema Addition

Each curve entry gains an optional `tenor_ticker_fallback` dict:

```json
"USD-IRS": {
    "curve_id": null,
    "currency": "USD",
    "type": "IRS",
    "preload": true,
    "bbg_ticker": "YCSW0049 Index",
    "refresh_priority": 1,
    "tenor_ticker_fallback": {
        "1M": "USOSFRA Curncy",
        "2M": "USOSFRB Curncy",
        ...
        "30Y": "USOSFR30 Curncy"
    }
}
```

### 2. New Function: `fetch_curve_by_bdp_tenors()`

Located in `curve_cache_manager.py`. Signature:

```python
def fetch_curve_by_bdp_tenors(entry: dict) -> dict[str, float] | None
```

Logic:
1. Read `tenor_ticker_fallback` from entry
2. Collect all unique tickers into a single `bdp(tickers, "PX_LAST")` call
3. Parse result: for each `{tenor_label: ticker}` pair, look up ticker in the DataFrame
4. Return `{tenor_label: rate}` dict (or None if all NaN)

### 3. Modified: `fetch_and_store_curve()`

Add optional `entry: dict | None = None` parameter. After bulkref returns no data, check for `tenor_ticker_fallback` in the entry and call `fetch_curve_by_bdp_tenors()`. If that also fails, return False as before.

All existing callers unchanged — the `entry` parameter defaults to `None`.

### 4. Callers Updated

- `preload_curves()` — passes the full `entry` dict from registry
- `curve_browser_tab.py` lazy-fetch button — passes the `entry` dict from registry

### 5. Bloomberg Ticker Mappings (Live Verified)

**USD-IRS (25 tenors):**

| Tenor | Ticker | Rate (2026-06-19) |
|-------|--------|--------------------|
| 1M | USOSFRA Curncy | 3.63935 |
| 2M | USOSFRB Curncy | 3.69685 |
| 3M | USOSFRC Curncy | 3.73150 |
| 4M | USOSFRD Curncy | 3.77635 |
| 5M | USOSFRE Curncy | 3.81850 |
| 6M | USOSFRF Curncy | 3.86900 |
| 7M | USOSFRG Curncy | 3.91180 |
| 8M | USOSFRH Curncy | 3.94915 |
| 9M | USOSFRI Curncy | 3.97495 |
| 10M | USOSFRJ Curncy | 4.00795 |
| 1Y | USOSFR1 Curncy | 4.05400 |
| 2Y | USOSFR2 Curncy | 4.04570 |
| 3Y | USOSFR3 Curncy | 3.99215 |
| 4Y | USOSFR4 Curncy | 3.96275 |
| 5Y | USOSFR5 Curncy | 3.95400 |
| 6Y | USOSFR6 Curncy | 3.96303 |
| 7Y | USOSFR7 Curncy | 3.97795 |
| 8Y | USOSFR8 Curncy | 4.00070 |
| 9Y | USOSFR9 Curncy | 4.02386 |
| 10Y | USOSFR10 Curncy | 4.04950 |
| 12Y | USOSFR12 Curncy | 4.10325 |
| 15Y | USOSFR15 Curncy | 4.17900 |
| 20Y | USOSFR20 Curncy | 4.24125 |
| 25Y | USOSFR25 Curncy | 4.23090 |
| 30Y | USOSFR30 Curncy | 4.18700 |

**CNY-3m (11 tenors):**

| Tenor | Ticker | Rate (2026-06-19) |
|-------|--------|--------------------|
| 1M | CCSWOA Curncy | 1.48500 |
| 2M | CCSWOB Curncy | 1.48500 |
| 3M | CCSWOC Curncy | 1.46750 |
| 6M | CCSWOF Curncy | 1.45500 |
| 1Y | CCSWO1 Curncy | 1.44250 |
| 2Y | CCSWO2 Curncy | 1.44500 |
| 3Y | CCSWO3 Curncy | 1.46500 |
| 4Y | CCSWO4 Curncy | 1.49500 |
| 5Y | CCSWO5 Curncy | 1.52380 |
| 7Y | CCSWO7 Curncy | 1.57500 |
| 10Y | CCSWO10 Curncy | 1.65500 |

## Edge Cases Handled

- **Bloomberg down**: `bdp()` returns empty DataFrame → fallback returns False → preload continues
- **Partial data**: Some tickers return NaN → only valid tenors included in result
- **No fallback configured**: Entry has no `tenor_ticker_fallback` → fallback skipped, returns False as before
- **No preload**: Curves without `preload=true` unaffected
