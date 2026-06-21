"""
test_wind_universes.py
======================

Diagnoses which tickers from `universes.json` are available on Wind
and reports a mapping table of `bloomberg_ticker -> wind_ticker`.

This is a dry-run: it never writes to the DB.
"""

import sys
import json
import datetime as dt
import logging
import pandas as pd
from WindPy import w

# Suppress noisy streamlit warnings
logging.getLogger('streamlit').setLevel(logging.ERROR)

sys.path.insert(0, 'U:/PythonN')
import src.core.api_bloomberg as bw

UNIVERSE_FILE = r'U:\PythonN\json\universes.json'
DAYS_BACK = 30


def wind_connect():
    if not w.isconnected():
        w.start()
    return w.isconnected()


def test_bbg(ticker, start, end):
    """Return (ok, last_close) for one Bloomberg ticker."""
    try:
        df = bw.bdh([ticker], ['PX_LAST'], start, end)
        if df is None or df.empty:
            return False, None
        # Get the last non-null value
        col_name = ('PX_LAST',) if isinstance(df.columns, pd.MultiIndex) and \
                                     ticker in df.columns.get_level_values(1) \
                  else 'PX_LAST'
        try:
            series = df[col_name] if isinstance(col_name, tuple) else df[col_name]
        except Exception:
            series = df.iloc[:, 0]
        series = series.dropna()
        if series.empty:
            return False, None
        return True, float(series.iloc[-1])
    except Exception as e:
        return False, str(e)[:50]


def test_wind(ticker, start, end):
    """Return (ok, last_close) for one Wind ticker."""
    s = start.strftime('%Y-%m-%d')
    e = end.strftime('%Y-%m-%d')
    try:
        res = w.wsd(ticker, 'close', s, e, '')
        if res is None or res.ErrorCode != 0:
            return False, f"err={getattr(res, 'ErrorCode', '?')}"
        if not res.Times or not res.Data:
            return False, 'no data'
        closes = res.Data[0]
        # last non-null
        last = None
        for c in reversed(closes):
            if c is not None:
                last = float(c)
                break
        if last is None:
            return False, 'all null'
        return True, last
    except Exception as exc:
        return False, str(exc)[:50]


def is_cn_hk(t):
    """Return True if the ticker is in a market Wind handles natively."""
    if t.endswith(('.WI', '.SH', '.SZ', '.HK', '.CFE', '.CZC',
                  '.SHF', '.DCE', '.INE')):
        return True
    return False


def main():
    if not wind_connect():
        print("WIND NOT CONNECTED.  Start Wind Terminal and re-run.")
        sys.exit(1)

    with open(UNIVERSE_FILE) as f:
        universes = json.load(f)
    all_tickers = sorted({t for v in universes.values() for t in v})

    end = dt.datetime.now()
    start = end - dt.timedelta(days=DAYS_BACK)

    print(f"Universe: {len(all_tickers)} tickers\n")
    print(f"{'Ticker':<28} {'Universe':<26} {'BBG':<8} {'BBG Last':<14} {'Wind':<8} {'Wind Last':<14}")
    print("-" * 100)

    cn_hk_count = bbg_only_count = both_count = 0
    summary_rows = []

    for t in all_tickers:
        # Find which universe(s) it belongs to
        groups = [g for g, members in universes.items() if t in members]
        primary = groups[0] if groups else '?'

        bbg_ok, bbg_last = test_bbg(t, start, end)
        wind_ok, wind_last = test_wind(t, start, end)

        bbg_str = 'OK' if bbg_ok else 'NO'
        wind_str = 'OK' if wind_ok else 'NO'

        bbg_lstr = f"{bbg_last:,.4f}" if isinstance(bbg_last, float) else (bbg_last or '-')
        wind_lstr = f"{wind_last:,.4f}" if isinstance(wind_last, float) else (wind_last or '-')

        print(f"{t:<28} {primary:<26} {bbg_str:<8} {bbg_lstr:<14} {wind_str:<8} {wind_lstr:<14}")

        if is_cn_hk(t):
            cn_hk_count += 1
        if bbg_ok and wind_ok:
            both_count += 1
        elif bbg_ok and not wind_ok:
            bbg_only_count += 1

        summary_rows.append({
            'ticker': t,
            'universe': primary,
            'bbg': bbg_str,
            'bbg_last': bbg_last if isinstance(bbg_last, float) else None,
            'wind': wind_str,
            'wind_last': wind_last if isinstance(wind_last, float) else None,
        })

    print("\n--- Summary ---")
    print(f"CN/HK tickers (Wind-native suffix): {cn_hk_count}")
    print(f"BBG only: {bbg_only_count}")
    print(f"Both BBG and Wind: {both_count}")

    # Write CSV for further analysis
    df = pd.DataFrame(summary_rows)
    df.to_csv(r'U:\PythonN\wind_universe_diag.csv', index=False)
    print(f"\nDetailed CSV: U:\\PythonN\\wind_universe_diag.csv")


if __name__ == '__main__':
    main()
