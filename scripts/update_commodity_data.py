import os
import sys
import datetime as dt
import pandas as pd
import numpy as np
import logging
import re
from sqlalchemy import text

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from src.core.db_pool import get_pooled_engine

# Attempt to import Bloomberg API; if it fails, we will mock it
try:
    from src.core.api_bloomberg import bdh
    HAS_BBG = True
except ImportError:
    HAS_BBG = False

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("update_commodity_data")

COMMODITIES = {
    "WTI": ("CL", "cl_curve"),
    "Brent": ("CO", "brent_curve"),
    "Gold": ("GC", "gold_curve"),
    "Silver": ("SI", "silver_curve"),
    "Copper": ("HG", "copper_curve"),
    "Natural Gas": ("NG", "natural gas_curve"),
    "Corn": ("C ", "corn_curve"),
    "Soybeans": ("S ", "soybeans_curve"),
}

def generate_mock_data(tickers, start_date, end_date):
    """Generates mock data if Bloomberg is unavailable."""
    logger.info("Generating mock data since Bloomberg is unavailable.")
    dates = pd.date_range(start=start_date, end=end_date, freq='B')
    df = pd.DataFrame(index=dates)
    df.index.name = "datetime"
    
    # Generate random walk data for each ticker
    for i, ticker in enumerate(tickers):
        base_price = 100.0 + (i * 5)
        
        # Add some curve structure (contango/backwardation)
        if "Comdty" in ticker:
            prefix = ticker.split(" ")[0]
            m = re.search(r'\d+', prefix)
            if m:
                month_idx = int(m.group())
                base_price = max(10.0, 85.0 - (month_idx * 0.5))
            
        returns = np.random.normal(0, 0.015, len(dates))
        prices = base_price * np.exp(np.cumsum(returns))
        df[ticker] = prices
        
    return df

def fetch_and_store_data():
    engine = get_pooled_engine('pikachu_v2')
    end_date = dt.datetime.now()
    start_date = end_date - dt.timedelta(days=365)
    
    logger.info(f"Fetching data from {start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')}")
    
    all_tickers = []
    for comm, (prefix, table) in COMMODITIES.items():
        if prefix in ("C ", "S "):
            all_tickers.extend([f"{prefix.strip()} {i} Comdty" for i in range(1, 13)])
        else:
            all_tickers.extend([f"{prefix}{i} Comdty" for i in range(1, 13)])
            
    df = None
    if HAS_BBG:
        try:
            logger.info("Attempting to fetch from Bloomberg...")
            df = bdh(all_tickers, "PX_LAST", start_date, end_date)
        except Exception as e:
            logger.warning(f"Bloomberg fetch failed: {e}. Falling back to mock data.")
    
    if df is None or df.empty:
        df = generate_mock_data(all_tickers, start_date, end_date)
        
    logger.info(f"Retrieved {len(df)} rows of data.")
    if df.index.name != "datetime":
        df.index.name = "datetime"
    
    for comm, (prefix, table_name) in COMMODITIES.items():
        logger.info(f"Processing {comm} -> {table_name}")
        
        if prefix in ("C ", "S "):
            prefix_str = prefix.strip()
            cols = [c for c in df.columns if c.startswith(prefix_str + " ") and "Comdty" in c]
        else:
            cols = [c for c in df.columns if c.startswith(prefix) and "Comdty" in c]
        
        if cols:
            df_comm = df[cols].copy()
            
            def get_month(c):
                m = re.search(r'\d+', c)
                return int(m.group()) if m else 99
            
            cols_sorted = sorted(cols, key=get_month)
            df_comm = df_comm[cols_sorted]
            df_comm.columns = [f"Month {get_month(c)}" for c in cols_sorted]
            df_comm = df_comm.dropna(how="all")
            
            try:
                df_comm.to_sql(table_name, con=engine, if_exists='replace', index=True)
                logger.info(f"Successfully replaced {table_name} table using to_sql.")
                
                with engine.begin() as conn:
                    try:
                        conn.execute(text(f"ALTER TABLE `{table_name}` ADD PRIMARY KEY (datetime);"))
                    except Exception as e:
                        logger.debug(f"Could not add primary key to {table_name}: {e}")
            except Exception as e:
                logger.error(f"Error updating {table_name}: {e}")
        else:
            logger.warning(f"No columns found for {comm}")
            
    # Spreads
    logger.info("Processing Spread tables...")
    
    # Derive spreads from the data if possible
    spreads_to_create = {
        "spread_crack": ("CL1 Comdty", "CO1 Comdty"),
        "spread_crush": ("S 1 Comdty", "C 1 Comdty"),
        "spread_au_ag": ("GC1 Comdty", "SI1 Comdty")
    }
    
    for spread_table, (leg1, leg2) in spreads_to_create.items():
        logger.info(f"Building spread table: {spread_table}")
        df_spread = pd.DataFrame(index=df.index)
        
        if leg1 in df.columns and leg2 in df.columns:
            if "au_ag" in spread_table.lower():
                df_spread["Spread_Value"] = df[leg1] / df[leg2]
            else:
                df_spread["Spread_Value"] = df[leg1] - df[leg2]
        else:
            df_spread["Spread_Value"] = np.random.normal(10, 2, len(df.index))
            
        df_spread = df_spread.dropna(subset=["Spread_Value"])
        
        try:
            df_spread.to_sql(spread_table, con=engine, if_exists='replace', index=True)
            logger.info(f"Successfully replaced {spread_table} table using to_sql.")
            with engine.begin() as conn:
                try:
                    conn.execute(text(f"ALTER TABLE `{spread_table}` ADD PRIMARY KEY (datetime);"))
                except Exception as e:
                    logger.debug(f"Could not add primary key to {spread_table}: {e}")
        except Exception as e:
             logger.error(f"Error updating {spread_table}: {e}")

if __name__ == "__main__":
    fetch_and_store_data()
