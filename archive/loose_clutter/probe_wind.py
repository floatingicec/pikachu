import sys
import datetime as dt
import pandas as pd
from WindPy import w

if not w.isconnected():
    w.start()
print('Connected:', w.isconnected())

end = dt.datetime.now()
start = end - dt.timedelta(days=10)
s = start.strftime('%Y-%m-%d')
e = end.strftime('%Y-%m-%d')

# Try common Wind-native tickers
test_set = [
    ('600519.SH',       'Kweichow Moutai A-share'),
    ('00700.HK',        'Tencent HK'),
    ('000001.SZ',       'Ping An SZ'),
    ('510050.SH',       'SSE 50 ETF'),
    ('USDCNH.EX',       'CNH'),
    ('AUUS.SHF',        'Gold futures'),
    ('AG.SHF',          'Silver futures'),
    ('CU.SHF',          'Copper futures'),
    ('I.DCE',           'Iron ore'),
    ('AU0.SHF',         'Gold future'),
    ('SCN.INE',         'Crude oil'),
    ('510300.SH',       'CSI 300 ETF'),
    ('600036.SH',       'China Merch Bank'),
    ('M0066350',        'Wind macro series'),
    ('S2707371',        'Wind EDB id'),
    ('M0017126',        'Wind macro id'),
    ('HKSCSH',          'Wind HK EDB id'),
    ('SHSCNC',          'Wind SH EDB id'),
    ('CNH.EX',          'Offshore CNH'),
    ('USCNY.EX',        'Onshore CNY'),
    ('CNY.EX',          'CNY'),
    ('DXY.EX',          'DXY'),
    ('USDOLLAR.IDX',    'Dollar index'),
    ('CN.10Y',          'CN 10Y yield'),
    ('CN10Y.CGB',       'CN 10Y gov bond'),
    ('GOLD.SHF',        'Gold SHF'),
    ('AGOLD.SHF',       'Gold SHF 2'),
    ('CU0.SHF',         'Copper SHF'),
    ('RB.SHF',          'Rebar'),
    ('C.DCE',           'Corn'),
]
for t, desc in test_set:
    res = w.wsd(t, 'close', s, e, '')
    if res and res.Times and res.Data:
        closes = res.Data[0]
        last = next((c for c in reversed(closes) if c is not None), None)
        if last is not None:
            print('  {:20s} {:30s} -> {:.4f} (n={}, err={})'.format(
                t, desc, last, len(res.Times), res.ErrorCode))
        else:
            print('  {:20s} {:30s} -> all null (err={})'.format(t, desc, res.ErrorCode))
    else:
        err = getattr(res, 'ErrorCode', '?') if res else 'no_res'
        print('  {:20s} {:30s} -> err={}, no data'.format(t, desc, err))
