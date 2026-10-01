
import logging
from src.data import dao, unified_dao
import pandas as pd

logger = logging.getLogger(__name__)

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
                    logger.info(f"FOUND: {ticker} = {val}")
                    break # Stop for this tenor if found
                except Exception:
                    pass
            else:
                continue
            break
            
    df_found = pd.DataFrame(results)
    logger.info("\nFinal Working Tickers:")
    logger.info(df_found)

if __name__ == "__main__":
    find_sofr_tickers()

