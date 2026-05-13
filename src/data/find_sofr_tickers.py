
import src.core.api_bloomberg as bw
import pandas as pd

def find_sofr_tickers():
    tenors = ["1W", "1M", "3M", "6M", "1Y", "2Y"]
    patterns = [
        "USOSFR{t} Index",
        "USOSFR{t} Curncy",
        "USSOFR{t} Index",
        "SOFR{t} Index",
        "USDOSFR{t} Index"
    ]
    
    # Also test dropping 'Y' or 'M'
    results = []
    
    for t in tenors:
        t_clean = t.replace('Y', '').replace('M', '')
        t_variants = [t, t_clean]
        
        for p in patterns:
            for tv in t_variants:
                ticker = p.format(t=tv)
                try:
                    df = bw.bdp(ticker, "PX_LAST")
                    val = df.iloc[0,0]
                    results.append({'Tenor': t, 'Ticker': ticker, 'Value': val, 'Status': 'OK'})
                    print(f"FOUND: {ticker} = {val}")
                    break # Stop for this tenor if found
                except:
                    pass
            else:
                continue
            break
            
    df_found = pd.DataFrame(results)
    print("\nFinal Working Tickers:")
    print(df_found)

if __name__ == "__main__":
    find_sofr_tickers()
