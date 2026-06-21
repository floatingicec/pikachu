import os
import sys

# Ensure project root is in path
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

def check_tickers():
    print("--- Verifying Ticker Availability in Bloomberg ---")
    try:
        from src.core.api_bloomberg import bdp
        
        tickers = {
            "FX Volatility & Skew": [
                "EURUSDV1M Curncy",
                "EURUSDRR1M Curncy"
            ],
            "Credit Derivatives": [
                "IBOXUMAE Index", 
                "IBOXHYAE Index",
                "ITRX XOVER CDSI Gen 5Y Corp"
            ],
            "Global Short-Term Rates (OIS)": [
                "ESTRON Index",
                "SONIO/N Index",
                "MUTKCALM Index"
            ],
            "Citi Economic Surprise Indices": [
                "CESIUSD Index",
                "CESIEUR Index",
                "CESICNY Index"
            ],
            "Cryptocurrency": [
                "XBT Curncy",
                "XET Curncy",
                "BTCUSD Curncy"
            ]
        }
        
        valid_tickers = []
        invalid_tickers = []
        
        for category, ticker_list in tickers.items():
            print(f"\n[{category}]")
            for ticker in ticker_list:
                try:
                    # Checking if PX_LAST or NAME is available
                    res = bdp(ticker, ["NAME", "PX_LAST"])
                    if not res.empty and not res.isna().all().all():
                        name = res['NAME'].iloc[0] if 'NAME' in res.columns else "N/A"
                        px = res['PX_LAST'].iloc[0] if 'PX_LAST' in res.columns else "N/A"
                        print(f"  [VALID] {ticker:30} -> {name} (Last: {px})")
                        valid_tickers.append(ticker)
                    else:
                        print(f"  [INVALID] {ticker:28} -> No data returned / Unlicensed")
                        invalid_tickers.append(ticker)
                except Exception as e:
                    print(f"  [ERROR] {ticker:30} -> {str(e)}")
                    invalid_tickers.append(ticker)
                    
        print("\n--- Summary ---")
        print(f"Valid: {len(valid_tickers)}")
        print(f"Invalid/Unlicensed: {len(invalid_tickers)}")
                    
    except Exception as e:
        print(f"Global Error: {e}")

if __name__ == "__main__":
    check_tickers()
