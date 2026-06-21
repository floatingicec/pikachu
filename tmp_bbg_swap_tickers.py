"""
Try Bloomberg for individual HKD/SGD/KRW swap rates at different tenors.
Also check what's in the Pricer V5.xlsm for these curves.
"""
import sys; sys.path.insert(0, 'U:\\PythonN')
import blpapi
import openpyxl

# Part 1: Try individual swap rate tickers
SESSION = blpapi.Session()
SESSION.start()
SESSION.openService('//blp/refdata')
svc = SESSION.getService('//blp/refdata')

# Test various potential swap rate ticker formats
test_tickers = {
    # HKD swap rates
    'HKSW1Y Index': 'HKD 1Y Swap',
    'HKSW2Y Index': 'HKD 2Y Swap',
    'HKSW3Y Index': 'HKD 3Y Swap',
    'HKSW5Y Index': 'HKD 5Y Swap',
    'HKSW7Y Index': 'HKD 7Y Swap',
    'HKSW10Y Index': 'HKD 10Y Swap',
    'HIBOR 1M Index': 'HIBOR 1M',
    'HIBOR 3M Index': 'HIBOR 3M',
    'HIBOR 6M Index': 'HIBOR 6M',
    'HIBOR12M Index': 'HIBOR 12M',
    'HKOOIS1Y Index': 'HKD OIS 1Y',
    'HKOOIS2Y Index': 'HKD OIS 2Y',
    'HKOOIS5Y Index': 'HKD OIS 5Y',
    'HKOOIS10Y Index': 'HKD OIS 10Y',
    'SORA Index': 'SORA O/N',
    # SGD swap rates
    'SGSW1Y Index': 'SGD 1Y Swap',
    'SGSW2Y Index': 'SGD 2Y Swap',
    'SGSW3Y Index': 'SGD 3Y Swap',
    'SGSW5Y Index': 'SGD 5Y Swap',
    'SGSW7Y Index': 'SGD 7Y Swap',
    'SGSW10Y Index': 'SGD 10Y Swap',
    'SORA1Y Index': 'SGD SORA 1Y',
    'SORA2Y Index': 'SGD SORA 2Y',
    'SORA5Y Index': 'SGD SORA 5Y',
    'SORA10Y Index': 'SGD SORA 10Y',
    # KRW swap rates    
    'KRSW1Y Index': 'KRW 1Y Swap',
    'KRSW2Y Index': 'KRW 2Y Swap',
    'KRSW3Y Index': 'KRW 3Y Swap',
    'KRSW5Y Index': 'KRW 5Y Swap',
    'KRSW7Y Index': 'KRW 7Y Swap',
    'KRSW10Y Index': 'KRW 10Y Swap',
    'KWCD1M Index': 'KWCD 1M',
    'KWCD3M Index': 'KWCD 3M',
    'KWCD6M Index': 'KWCD 6M',
    'KRWCDC1Y Index': 'KRW CDC 1Y',
    'KRWCDC2Y Index': 'KRW CDC 2Y',
    'KRWCDC3Y Index': 'KRW CDC 3Y',
    'KRWCDC5Y Index': 'KRW CDC 5Y',
    'KRWCDC10Y Index': 'KRW CDC 10Y',
}

req = svc.createRequest('ReferenceDataRequest')
for t in test_tickers:
    req.getElement('securities').appendValue(t)
req.getElement('fields').appendValue('NAME')
req.getElement('fields').appendValue('PX_LAST')

SESSION.sendRequest(req)

results = {}
while True:
    ev = SESSION.nextEvent(500)
    for msg in ev:
        if msg.messageType() == 'ReferenceDataResponse':
            sd = msg.getElement('securityData')
            for i in range(sd.numValues()):
                sec = sd.getValueAsElement(i)
                tkr = sec.getElementAsString('security')
                has_data = False
                name = ''
                value = None
                if sec.hasElement('fieldData'):
                    fd = sec.getElement('fieldData')
                    if fd.hasElement('NAME'):
                        name = fd.getElementAsString('NAME')
                    if fd.hasElement('PX_LAST'):
                        value = fd.getElementAsFloat('PX_LAST')
                        has_data = True
                results[tkr] = (name, value)
    if ev.eventType() == blpapi.Event.RESPONSE:
        break

print('=== Bloomberg swap rate tickers ===')
for tkr, (name, val) in sorted(results.items()):
    label = test_tickers[tkr]
    status = f' = {val}' if val is not None else ' = N/A'
    print(f'  {tkr:25s} {status:15s}  {name}')

SESSION.stop()

# Part 2: Check Pricer V5 for HKD/SGD/KRW sheets
print('\n=== Pricer V5.xlsm sheets ===')
excel_path = r'V:\Core worksheet\Pricer V5.xlsm'
try:
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    print(f'  Sheet names: {wb.sheetnames}')
    for sn in wb.sheetnames:
        ws = wb[sn]
        # Check row 1-3 for curve name
        a1 = ws.cell(1, 1).value or ''
        a2 = ws.cell(2, 1).value or ''
        b1 = ws.cell(1, 2).value or ''
        b2 = ws.cell(2, 2).value or ''
        print(f'  {sn:15s} | {str(a1):30s} | {str(b1):30s}')
    wb.close()
except Exception as e:
    print(f'  Error: {e}')
