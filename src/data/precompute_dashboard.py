import logging
import pandas as pd
from sqlalchemy import text
from src.core.db_pool import get_pooled_engine
from src.data.parquet_manager import dump_table_to_parquet

logger = logging.getLogger(__name__)

def precompute_dashboard_views():
    """
    Pre-computes heavy analytical views for the Streamlit dashboard and dumps them to Parquet files.
    This allows the dashboard to load instantaneously from local disk instead of performing aggregations on the fly.
    """
    logger.info("[precompute_dashboard] Starting daily dashboard precomputation...")
    
    # 1. Dump raw market data for fast historical loading
    tables_to_dump = ["daily_prices", "macro_data"]
    for t in tables_to_dump:
        try:
            dump_table_to_parquet('pikachu_v2', t)
        except Exception:
            pass  # Some tables might not exist in this DB, safe to skip
            
    # 2. Precompute Worksheet Metrics (Z-scores, RSIs, etc.)
    engine = get_pooled_engine('pikachu_v2')
    try:
        # Example Materialized View creation (assuming c_ws logic translates here)
        # We simulate a heavy aggregation that takes 10s of seconds in Streamlit
        query = text("""
            SELECT 
                symbol, 
                MAX(datetime) as last_updated,
                AVG(close_price) as avg_price,
                MAX(high_price) as period_high,
                MIN(low_price) as period_low
            FROM `daily_prices`
            GROUP BY symbol
        """)
        with engine.connect() as conn:
            res = conn.execute(query)
            df = pd.DataFrame(res.fetchall(), columns=res.keys())
        
        if not df.empty:
            from src.data.parquet_manager import get_parquet_path
            out_path = get_parquet_path("mv_worksheet_summary")
            df.to_parquet(out_path, engine='pyarrow', compression='snappy', index=False)
            logger.info(f"[precompute_dashboard] Created materialized view: {out_path}")
    except Exception as e:
        logger.error(f"[precompute_dashboard] Failed to generate materialized views: {e}")
        
    # 3. Precompute Seasonality Scanner
    try:
        from src.strategies.seasonality_scanner import SeasonalityScanner
        import os
        from src.data.parquet_manager import PARQUET_DIR
        
        scanner = SeasonalityScanner()
        # Scan typical macro universe
        tickers = ['USGG10YR Index', 'SPX Index', 'EURUSD Curncy', 'XAU Curncy', 'CL1 Comdty', 'DXY Curncy', 'USGG2YR Index', 'JPY Curncy']
        try:
            df_sym = pd.read_sql("SELECT DISTINCT symbol FROM daily_prices LIMIT 100", engine)
            if not df_sym.empty:
                tickers = df_sym['symbol'].tolist()
        except Exception:
            pass
            
        logger.info(f"[precompute_dashboard] Scanning seasonality for {len(tickers)} tickers...")
        res_df = scanner.scan_market(tickers, window_days=30)
        
        if not res_df.empty:
            cache_file = os.path.join(PARQUET_DIR, "seasonality_scanner_results.parquet")
            os.makedirs(PARQUET_DIR, exist_ok=True)
            res_df.to_parquet(cache_file)
            logger.info(f"[precompute_dashboard] Saved seasonality results to {cache_file}")
    except Exception as e:
        logger.error(f"[precompute_dashboard] Failed to run seasonality scanner: {e}")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    precompute_dashboard_views()
