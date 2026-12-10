import os
import logging
import pandas as pd
from sqlalchemy import text
from src.core.config import PARQUET_DIR
from src.core.db_pool import get_pooled_engine

logger = logging.getLogger(__name__)

def precompute_dashboard_views():
    """
    Pre-computes heavy analytical views for the dashboard and dumps them to Parquet files.
    This allows the dashboard to load instantaneously from local disk instead of performing aggregations on the fly.
    """
    logger.info("[precompute_dashboard] Starting daily dashboard precomputation...")
    os.makedirs(PARQUET_DIR, exist_ok=True)
    engine = get_pooled_engine('pikachu_v2')
    
    # 1. Dump raw market data for fast historical loading
    tables_to_dump = ["daily_prices", "macro_data"]
    for t in tables_to_dump:
        try:
            with engine.connect() as conn:
                df_raw = pd.read_sql(text(f"SELECT * FROM `{t}` ORDER BY trade_date DESC LIMIT 50000"), conn)
            if not df_raw.empty:
                out_path = os.path.join(PARQUET_DIR, f"{t}.parquet")
                df_raw.to_parquet(out_path, engine='pyarrow', compression='snappy', index=False)
                logger.info(f"[precompute_dashboard] Dumped table {t} to {out_path}")
        except Exception as exc:
            logger.debug(f"[precompute_dashboard] Skip dump for {t}: {exc}")
            
    # 2. Precompute Worksheet Metrics (Z-scores, RSIs, etc.)
    try:
        query = text("""
            SELECT 
                symbol, 
                MAX(trade_date) as last_updated,
                AVG(close_price) as avg_price,
                MAX(high_price) as period_high,
                MIN(low_price) as period_low
            FROM `daily_prices`
            GROUP BY symbol
        """)
        with engine.connect() as conn:
            df = pd.read_sql(query, conn)
        
        if not df.empty:
            out_path = os.path.join(PARQUET_DIR, "mv_worksheet_summary.parquet")
            df.to_parquet(out_path, engine='pyarrow', compression='snappy', index=False)
            logger.info(f"[precompute_dashboard] Created materialized view: {out_path}")
    except Exception as e:
        logger.error(f"[precompute_dashboard] Failed to generate materialized views: {e}")
        
    # 3. Precompute Seasonality Scanner
    try:
        from src.strategies.seasonality_scanner import SeasonalityScanner
        
        scanner = SeasonalityScanner()
        tickers = ['USGG10YR Index', 'SPX Index', 'EURUSD Curncy', 'XAU Curncy', 'CL1 Comdty', 'DXY Curncy', 'USGG2YR Index', 'JPY Curncy']
        try:
            with engine.connect() as conn:
                df_sym = pd.read_sql(text("SELECT DISTINCT symbol FROM daily_prices LIMIT 100"), conn)
            if not df_sym.empty:
                tickers = df_sym['symbol'].tolist()
        except Exception:
            pass
            
        logger.info(f"[precompute_dashboard] Scanning seasonality for {len(tickers)} tickers...")
        res_df = scanner.scan_market(tickers, window_days=30)
        
        if not res_df.empty:
            cache_file = os.path.join(PARQUET_DIR, "seasonality_scanner_results.parquet")
            res_df.to_parquet(cache_file)
            logger.info(f"[precompute_dashboard] Saved seasonality results to {cache_file}")
    except Exception as e:
        logger.error(f"[precompute_dashboard] Failed to run seasonality scanner: {e}")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    precompute_dashboard_views()
