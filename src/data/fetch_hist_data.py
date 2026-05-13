
import src.core.api_bloomberg as bw
import pandas as pd
import datetime as dt

def fetch_hist_data():
    terms = ["1M", "3M", "12M"]
    ccy = "USDCNH"
    tickers = [f"{ccy}{x} Curncy" for x in terms]
    tickers.append("USDCNH Curncy") # Spot
    tickers.append("USOSFR1 Index") # Benchmark rate proxy
    
    start_date = (dt.datetime.now() - dt.timedelta(days=365)).strftime("%Y%m%d")
    end_date = dt.datetime.now().strftime("%Y%m%d")
    
    print(f"Fetching historical data from {start_date} to {end_date}...")
    try:
        df = bw.bdh(tickers, "PX_LAST", start_date, end_date)
        print("\nHistorical Data Sample:")
        print(df.tail())
        
        # Save to temp for inspection
        df.to_csv("fwd_hist_temp.csv")
        print("\nSaved to fwd_hist_temp.csv")

    except Exception as e:
        print(f"Error fetching historical data: {e}")

if __name__ == "__main__":
    fetch_hist_data()
