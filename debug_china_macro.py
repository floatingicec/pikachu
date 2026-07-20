import sys
import traceback
import logging

logging.basicConfig(level=logging.INFO)

try:
    from src.backtest.c_ws import c_ws
    import json
    
    ws = c_ws("China_macro")
    with open("json/worksheets.json", "r") as f:
        worksheet_configs = json.load(f)
    cfg = worksheet_configs.get("China_macro", {})
    ws.tickers = cfg.get("tickers", [])
    ws.fields = cfg.get("fields", [])
    
    print("Tickers:", ws.tickers)
    print("Fields:", ws.fields)
    
    print("Calling ws.ref1(upload=True)...")
    ws.ref1(upload=True, days=365)
    print("Calling ws.res()...")
    ws.res()
    print("Finished successfully!")
except Exception as e:
    print("ERROR CAUGHT:")
    traceback.print_exc()
