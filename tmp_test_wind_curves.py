"""
Explore Wind API for HKD/SGD/KRW curve data availability.
Test what Wind codes map to the curve rates we need.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
from WindPy import w
w.start()

# Try to find Wind codes for HKD/SGD/KRW swap/curve rates
# Common Wind codes for Asian swap rates:
test_codes = {
    # HKD HIBOR / IRS
    "HKD HIBOR": ["HKIBOR3M.IB", "HKD3M.IB", "HIBOR3M.IB", "HKD3MSF.IB",
                  "HKD1Y IRS", "HKD2Y IRS", "HKD3Y IRS", "HKD5Y IRS", "HKD7Y IRS", "HKD10Y IRS",
                  "HKD1Y BGN Curncy", "HKD2Y BGN Curncy", "HKD3Y BGN Curncy", 
                  "HKD5Y BGN Curncy", "HKD7Y BGN Curncy", "HKD10Y BGN Curncy",
                  "YCSW0010.IB", "HKD3MFD Curncy"],
    # SGD SORA / OIS
    "SGD SORA": ["SGD3M.IB", "SOR3M.IB", "SORA.IB", "SGD1Y BGN Curncy",
                 "SGD2Y BGN Curncy", "SGD5Y BGN Curncy", "SGD10Y BGN Curncy",
                 "YCSW0527.IB", "SGD1YS.IB", "SGDSORA.IB"],
    # KRW KWCDC / IRS
    "KRW KWCDC": ["KWCDC3M.IB", "KRW3M.IB", "KRWCDC.IB",
                  "KRWCD3M.IB", "KRW1Y BGN Curncy", "KRW2Y BGN Curncy",
                  "KRW3Y BGN Curncy", "KRW5Y BGN Curncy", "KRW10Y BGN Curncy",
                  "YCSW0203.IB", "GB3M.IB", "KRW1YS.IB"],
}

for category, codes in test_codes.items():
    print(f'\n=== {category} ===')
    for code in codes:
        try:
            data = w.wsd(code, "close", "2026-06-17", "2026-06-17", "")
            if data.ErrorCode == 0 and data.Data[0][0] is not None:
                print(f'  âœ“ {code:30s} = {data.Data[0][0]}')
            else:
                print(f'  âœ— {code:30s} = no data')
        except Exception as e:
            print(f'  âœ— {code:30s} = error: {e}')

w.close()
