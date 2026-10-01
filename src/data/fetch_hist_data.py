
import logging
from src.data import dao, unified_dao
import pandas as pd
import datetime as dt

logger = logging.getLogger(__name__)

def fetch_hist_data():
    terms = ["1M", "3M", "12M"]
    ccy = "USDCNH"
    tickers = [f"{ccy}{x} Curncy" for x in terms]
    tickers.append("USDCNH Curncy") # Spot
    tickers.append("USOSFR1 Index") # Benchmark rate proxy
    
    start_date = (dt.datetime.now() - dt.timedelta(days=365)).strftime("%Y%m%d")
    end_date = dt.datetime.now().strftime("%Y%m%d")
    
    logger.info(f"Fetching historical data from {start_date} to {end_date}...")
    try:
        df = bw.bdh(tickers, "PX_LAST", start_date, end_date)
        logger.info("\nHistorical Data Sample:")
        logger.debug(df.tail())

        df.to_csv("fwd_hist_temp.csv")
        logger.info("\nSaved to fwd_hist_temp.csv")

    except Exception as e:
        logger.error(f"Error fetching historical data: {e}")

if __name__ == "__main__":
    fetch_hist_data()

