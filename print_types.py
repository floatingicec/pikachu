from src.data.s_data_hub import hub
import datetime as dt

tickers = ["CNH Curncy", "CNH+12M Curncy", ".SCSBA Index", "CNRR007 Index", "HI1 Index", "FCCNYFIX Index", "CNYMUSD Index", ".CHGOLD Index"]
all_data = hub.get_bulk(tickers, days=365, period="D")
for ticker, df in all_data.items():
    print(f"Ticker: {ticker}")
    if not df.empty:
        print(df.dtypes)
        for col in df.columns:
            types = set(type(x) for x in df[col])
            print(f"  Col '{col}' unique types: {types}")
