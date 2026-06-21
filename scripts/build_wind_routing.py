"""
build_wind_routing.py
=====================

For each ticker in the universe, find a working Wind equivalent (if any)
and emit a routing table `wind_route_map.json` consumed by the smart router.

Strategy
--------
- If a ticker is in the "China Macro & Wind EDB" group, try the .WI suffix
  AND a bare-code variant (the Wind EDB codes like S2707371 often work
  without the suffix).
- For Asian equity tickers (HSI/SHCOMP/KOSPI/etc.) and HK Rates, try
  canonical Wind indices/futures codes.
- For BBG-style Curncy/Index/Equity/Comdty tickers, mark as BBG-only
  (Wind has no equivalent).
"""

import sys
import json
import datetime as dt
import logging
import pandas as pd
from WindPy import w

logging.basicConfig(level=logging.INFO, format='%(message)s')
logging.getLogger('streamlit').setLevel(logging.ERROR)

UNIVERSE_FILE = r'U:\PythonN\json\universes.json'
DAYS_BACK = 30
OUTPUT_FILE = r'U:\PythonN\json\wind_route_map.json'


# ---------------------------------------------------------------------------
# Candidate Wind tickers for known Bloomberg tickers
# ---------------------------------------------------------------------------
# Format:  bloomberg_ticker -> [list of candidate wind tickers to test]
CANDIDATES = {
    # China onshore / offshore
    'CNH Curncy':         ['USDCNH.EX', 'CNH.EX', 'USCNH.EX', 'CNH.FX'],
    'CNH+12M Curncy':     ['CNH1Y.FX', 'USDCNH1Y.EX', 'CNHF12.EX'],
    'USDCNH Curncy':      ['USDCNH.EX', 'CNHUSD.EX'],

    # Wind EDB codes (drop the .WI suffix)
    'SHSCNC.WI':          ['S2707371', 'SHSCNC'],
    'HKSCSH.WI':          ['M0017126', 'HKSCSH'],
    'M0017126.WI':        ['M0017126'],
    'S2707371.WI':        ['S2707371'],

    # Asia equity indices
    'HSI Index':          ['HSI.HI', 'HSI.IDX'],
    'HSCEI Index':        ['HSCEI.HI'],
    'SHCOMP Index':       ['000001.SH', 'SHCOMP.SS', 'SSE.A'],
    'KOSPI Index':        ['KS11.IDX', 'KOSPI.IDX'],
    'TWSE Index':         ['TWSE.IDX', 'TWII.IDX'],
    'NKY Index':          ['N225.IDX', 'NKY.IDX'],
    'TOPIX Index':        ['TOPX.IDX'],
    'AS51 Index':         ['AS51.IDX', 'XJO.AX'],
    'SENSEX Index':       ['SENSEX.BO', 'BSE30.BO'],
    'NIFTY Index':        ['NIFTY.BO'],
    'STI Index':          ['STI.SI', 'FSSTI.SI'],
    'SET Index':          ['SET.BK', 'SETI.BK'],

    # European equity indices
    'SX5E Index':         ['SX5E.IDX', 'EURO50.IDX'],
    'UKX Index':          ['UKX.IDX', 'FTSE100.IDX'],
    'DAX Index':          ['DAX.GI', 'DAX.IDX'],
    'CAC Index':          ['CAC.IDX'],
    'FTSEMIB Index':      ['FTSEMIB.IDX'],
    'IBEX Index':         ['IBEX.IDX'],
    'AEX Index':          ['AEX.IDX'],
    'SMI Index':          ['SMI.IDX'],
    'OMX Index':          ['OMX.IDX'],

    # US indices
    'SPX Index':          ['SPX.IDX', 'GSPC.IDX'],
    'NDX Index':          ['NDX.IDX'],
    'RTY Index':          ['RTY.IDX'],
    'VIX Index':          ['VIX.IDX', 'VIX.FX'],
    'VIX3M Index':        ['VIX3M.IDX'],
    'VIX6M Index':        ['VIX6M.IDX'],
    'VIX1Y Index':        ['VIX1Y.IDX'],
    'MOVE Index':         ['MOVE.IDX'],
    'CVIX Index':         ['CVIX.IDX'],
    'GVZ Index':          ['GVZ.IDX'],
    'OVX Index':          ['OVX.IDX'],
    'EVZ Curncy':         ['EVZ.IDX'],
    'V2X Index':          ['V2X.IDX'],
    'SOX Index':          ['SOX.IDX'],
    'BKX Index':          ['BKX.IDX'],
    'DXY Curncy':         ['DXY.IDX', 'USDOLLAR.IDX'],
    'BXY Curncy':         ['BXY.IDX'],
    'AXY Curncy':         ['AXY.IDX'],

    # HK rates
    'EFBF3M Index':       ['EFBF3M.HK'],
    'HKDI3M Index':       ['HKDI3M.HK'],
    'HIHD03M Index':      ['HIHD03M.HK'],
    'HDDR1T Curncy':      ['HDDR1T.HK'],
    'HKD+3M FMD Curncy':  ['HKD3M.FX'],
    'HKD+12M FMD Curncy': ['HKD12M.FX'],
    'HKD CNR Curncy':     ['HKDCNR.FX'],
    'HKDCNY3M Curncy':    ['HKDCNY3M.FX'],

    # China EDB
    '.SCSBA Index':       ['S0057526', 'SCSBA'],
    'CNRR007 Index':      ['M0066350', 'CNRR007'],
    'HI1 Index':          ['HI1.IDX'],
    'FCCNYFIX Index':     ['FCCNYFIX.FX', 'CNYFIX.FX'],

    # Asia FX
    'USDCNH Curncy':      ['USDCNH.EX'],
    'USDKRW Curncy':      ['USDKRW.EX'],
    'USDTWD Curncy':      ['USDTWD.EX'],
    'USDSGD Curncy':      ['USDSGD.EX'],
    'USDIDR Curncy':      ['USDIDR.EX'],
    'USDINR Curncy':      ['USDINR.EX'],
    'USDPHP Curncy':      ['USDPHP.EX'],
    'USDMYR Curncy':      ['USDMYR.EX'],
    'USDTHB Curncy':      ['USDTHB.EX'],
    'USDVND Curncy':      ['USDVND.EX'],
    'ASIADOLR Index':     ['ASIADOLR.IDX'],

    # LatAm & EMEA FX
    'USDMXN Curncy':      ['USDMXN.EX'],
    'USDBRL Curncy':      ['USDBRL.EX'],
    'USDCLP Curncy':      ['USDCLP.EX'],
    'USDCOP Curncy':      ['USDCOP.EX'],
    'USDARS Curncy':      ['USDARS.EX'],
    'USDPEN Curncy':      ['USDPEN.EX'],
    'USDZAR Curncy':      ['USDZAR.EX'],
    'USDTRY Curncy':      ['USDTRY.EX'],
    'USDPLN Curncy':      ['USDPLN.EX'],
    'USDHUF Curncy':      ['USDHUF.EX'],
    'USDCZK Curncy':      ['USDCZK.EX'],
    'USDRON Curncy':      ['USDRON.EX'],
    'USDILS Curncy':      ['USDILS.EX'],
    'USDSAR Curncy':      ['USDSAR.EX'],

    # G10 FX
    'EURUSD Curncy':      ['EURUSD.EX'],
    'GBPUSD Curncy':      ['GBPUSD.EX'],
    'USDJPY Curncy':      ['USDJPY.EX'],
    'AUDUSD Curncy':      ['AUDUSD.EX'],
    'NZDUSD Curncy':      ['NZDUSD.EX'],
    'USDCAD Curncy':      ['USDCAD.EX'],
    'USDCHF Curncy':      ['USDCHF.EX'],
    'USDNOK Curncy':      ['USDNOK.EX'],
    'USDSEK Curncy':      ['USDSEK.EX'],
    'EURGBP Curncy':      ['EURGBP.EX'],
    'EURJPY Curncy':      ['EURJPY.EX'],
    'EURCHF Curncy':      ['EURCHF.EX'],
    'EURSEK Curncy':      ['EURSEK.EX'],
    'EURNOK Curncy':      ['EURNOK.EX'],
    'GBPJPY Curncy':      ['GBPJPY.EX'],
    'AUDJPY Curncy':      ['AUDJPY.EX'],
    'AUDNZD Curncy':      ['AUDNZD.EX'],
    'CADJPY Curncy':      ['CADJPY.EX'],
    'CHFJPY Curncy':      ['CHFJPY.EX'],
    'NZDJPY Curncy':      ['NZDJPY.EX'],
}


def wind_test(t, start, end):
    """Try one Wind ticker, return (ok, last_close)."""
    s = start.strftime('%Y-%m-%d')
    e = end.strftime('%Y-%m-%d')
    try:
        res = w.wsd(t, 'close', s, e, '')
        if res is None or res.ErrorCode != 0:
            return False, f"err={getattr(res, 'ErrorCode', '?')}"
        if not res.Times or not res.Data:
            return False, 'no data'
        closes = res.Data[0]
        last = next((c for c in reversed(closes) if c is not None), None)
        if last is None:
            return False, 'all null'
        return True, float(last)
    except Exception as exc:
        return False, str(exc)[:50]


def main():
    if not w.isconnected():
        w.start()
    if not w.isconnected():
        print("WIND NOT CONNECTED")
        sys.exit(1)

    with open(UNIVERSE_FILE) as f:
        universes = json.load(f)
    all_tickers = sorted({t for v in universes.values() for t in v})

    end = dt.datetime.now()
    start = end - dt.timedelta(days=DAYS_BACK)

    route_map = {}
    print("Testing Wind candidates for all universe tickers:\n")
    print("{:<28} {:<30} {:<12} {:<14}".format("Bloomberg", "Wind", "Result", "Last"))
    print("-" * 90)

    for bb in all_tickers:
        candidates = CANDIDATES.get(bb, [bb])
        # Always also try the original as-is, in case it's a Wind ticker
        if bb not in candidates:
            candidates = [bb] + candidates
        # Drop .WI suffix variant
        bare = bb.replace('.WI', '')
        if bare not in candidates:
            candidates = candidates + [bare]

        chosen = None
        last = None
        reason = None
        for c in candidates:
            ok, val = wind_test(c, start, end)
            if ok:
                chosen = c
                last = val
                reason = 'OK'
                break
            else:
                reason = val

        route_map[bb] = {
            'wind_ticker': chosen,
            'wind_last': last,
            'candidates_tried': candidates,
            'result': reason,
        }

        last_str = '{:,.4f}'.format(last) if isinstance(last, float) else '-'
        print("{:<28} {:<30} {:<12} {:<14}".format(bb, chosen or '-', reason or 'NO', last_str))

    # Save
    with open(OUTPUT_FILE, 'w') as f:
        json.dump(route_map, f, indent=2, default=str)
    print("\nRoute map saved to: {}".format(OUTPUT_FILE))

    # Stats
    routed = sum(1 for v in route_map.values() if v['wind_ticker'])
    print("\nSummary: {} / {} tickers routed to Wind".format(routed, len(route_map)))


if __name__ == '__main__':
    main()
