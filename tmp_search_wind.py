"""
Search Wind codes for HKD, SGD, KRW interest rate data.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
from WindPy import w
w.start()

# Try common Wind code formats for Asian interest rates
test_codes = [
    # FX spots
    "USDHKD.FX", "USDSGD.FX", "USDKRW.FX",
    # Wind fixed income codes
    "HKD3MD.R", "HKD3M RIC", "HKD3M=",
    "SGD3MD.R", "SGD3M RIC", "SGD3M=",
    "KRW3MD.R", "KRW3M RIC", "KRW3M=",
    # More HKD formats
    "HKIO3M Index", "HKIO3M.IB", "HIHKD3M.IB",
    "HKD3M.IB", "HKD3MFD.IB",
    "HKD3M CURNCY", "HKD3M BGN Curncy",
    # More SGD formats
    "SGD3M.IB", "SGD3MFD.IB",
    "SGD3M CURNCY", "SGD3M BGN Curncy",
    "SGD6M.IB", "SGD6MFD.IB",
    # More KRW formats
    "KRWCD.IB", "KRW3MFD.IB",
    "KRW3M CURNCY", "KRW3M BGN Curncy",
    "KRW6M.IB",
    # Try without extension
    "HKD3M", "SGD3M", "KRW3M",
    # SWAP codes  
    "HKD1YS", "HKD2YS", "HKD5YS", "HKD10YS",
    "SGD1YS", "SGD2YS", "SGD5YS", "SGD10YS",
    "KRW1YS", "KRW2YS", "KRW5YS", "KRW10YS",
    # Bloomberg equivalents in Wind
    "YCSW0010.IB", "YCSW0527.IB", "YCSW0203.IB",
    # More creative tries
    "H0003M.IB", "I0003M.IB",
    "HIBOR3M.IB", "SIBOR3M.IB",
    "HI3M.IB", "SI3M.IB", "KW3M.IB",
    # Wind industry codes
    "IRS.HKD.1Y", "IRS.HKD.2Y", "IRS.HKD.3Y", "IRS.HKD.5Y", "IRS.HKD.10Y",
    "IRS.SGD.1Y", "IRS.SGD.2Y", "IRS.SGD.3Y", "IRS.SGD.5Y", "IRS.SGD.10Y",
    "IRS.KRW.1Y", "IRS.KRW.2Y", "IRS.KRW.3Y", "IRS.KRW.5Y", "IRS.KRW.10Y",
    # RP / Repo rates
    "HKD3M RATE", "SGD3M RATE", "KRW3M RATE",
]

for code in test_codes:
    try:
        data = w.wsd(code, "close", "2026-06-17", "2026-06-17", "")
        if data.ErrorCode == 0 and data.Data[0][0] is not None:
            print(f'OK {code:30s} = {data.Data[0][0]}')
    except:
        pass

# Also try wsq for real-time
print('\n=== wsq (real-time) ===')
for code in ["USDHKD.FX", "USDSGD.FX", "USDKRW.FX"]:
    try:
        d = w.wsq(code, "rt_last")
        if d.ErrorCode == 0:
            print(f'  {code}: {d.Data[0][0]}')
    except:
        pass

w.close()
print('\nDone')
