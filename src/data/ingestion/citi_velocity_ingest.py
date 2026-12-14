# -*- coding: utf-8 -*-
"""
Citi Velocity Daily Market Data Ingestion Pipeline.

Fetches FX spot & historical OHLC time series from Citi Velocity,
transforms data into the canonical schema, validates market rates & STIR futures,
and upserts into daily_prices using ON DUPLICATE KEY UPDATE.
"""

from __future__ import annotations

import argparse
from datetime import datetime, date, timedelta
import logging
import os
from pathlib import Path
import sys
import time
from typing import Sequence

import pandas as pd
from sqlalchemy import create_engine, text

# Set up encoding and logging
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("CitiVelocityIngest")

# Project root for relative paths
PROJECT_ROOT = Path(__file__).resolve().parents[3]

# Default Mapping of Canonical Symbol -> Citi Velocity Tag
CITI_FX_TICKER_MAP = {
    "EURUSD Curncy": "FX.SPOT.EUR.USD.CITI",
    "USDJPY Curncy": "FX.SPOT.USD.JPY.CITI",
    "GBPUSD Curncy": "FX.SPOT.GBP.USD.CITI",
    "AUDUSD Curncy": "FX.SPOT.AUD.USD.CITI",
    "NZDUSD Curncy": "FX.SPOT.NZD.USD.CITI",
    "USDCAD Curncy": "FX.SPOT.USD.CAD.CITI",
    "USDCHF Curncy": "FX.SPOT.USD.CHF.CITI",
    "USDCNH Curncy": "FX.SPOT.USD.CNH.CITI",
    "USDKRW Curncy": "FX.SPOT.USD.KRW.CITI",
    "USDSEK Curncy": "FX.SPOT.USD.SEK.CITI",
    "USDNOK Curncy": "FX.SPOT.USD.NOK.CITI",
    "EURGBP Curncy": "FX.SPOT.EUR.GBP.CITI",
    "EURJPY Curncy": "FX.SPOT.EUR.JPY.CITI",
}

_LOCAL_APPDATA = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
CITI_XLL_PATH = _LOCAL_APPDATA / "Citi" / "Citi.Velocity.Excel.Charting" / "bin" / "Excel_Charting" / "CitiVelocity-Ribbon-AddIn.xll"


def get_db_engine():
    """Builds database engine for daily_prices table using project configurations."""
    try:
        from src.core.cfg_base import sql_string
        db_url = f"{sql_string}daily_data"
        return create_engine(db_url, pool_pre_ping=True)
    except Exception as e:
        logger.warning(f"Could not load primary MariaDB configuration ({e}). Falling back to local SQLite/Parquet.")
        from src.core.config import DATA_DIR
        local_db = DATA_DIR / "market.db"
        local_db.parent.mkdir(parents=True, exist_ok=True)
        return create_engine(f"sqlite:///{local_db}")


def fetch_citi_time_series(citi_tag: str, period: str = "1M", freq: str = "DAILY", max_retries: int = 3) -> pd.DataFrame | None:
    """
    Pulls time series for a given Citi Velocity tag via COM/Add-In automation.
    """
    logger.info(f"Initiating Citi Velocity fetch for tag: {citi_tag} (Period: {period}, Freq: {freq})")
    
    import win32com.client
    
    excel = None
    wb = None
    created_new = False
    
    try:
        try:
            excel = win32com.client.GetActiveObject("Excel.Application")
            logger.info("Connected to existing Excel application instance.")
        except Exception:
            excel = win32com.client.Dispatch("Excel.Application")
            excel.Visible = False
            excel.DisplayAlerts = False
            created_new = True
            if CITI_XLL_PATH.exists():
                excel.RegisterXLL(str(CITI_XLL_PATH))
                logger.info(f"Registered Citi Velocity XLL: {CITI_XLL_PATH.name}")

        wb = excel.Workbooks.Add()
        ws = wb.Sheets(1)
        
        formula = f'=CVTSHIST("{citi_tag}", "{freq}", "{period}")'
        ws.Range("A1").Formula = formula
        
        # Poll for completion
        data_rows = None
        for attempt in range(1, max_retries + 4):
            time.sleep(2.0)
            excel.Calculate()
            val = ws.UsedRange.Value
            
            if val and isinstance(val, tuple) and len(val) > 1:
                first_row = val[0]
                first_cell = str(first_row[0])
                if not first_cell.startswith("#"):
                    data_rows = [list(r) for r in val]
                    logger.info(f"Received {len(data_rows)} rows from Citi Velocity on attempt {attempt}.")
                    break
            elif val and not str(val).startswith("#"):
                data_rows = [[val]]
                break

        if not data_rows:
            logger.warning(f"No valid data returned for {citi_tag}.")
            return None

        # Parse into DataFrame
        header = data_rows[0]
        rows = data_rows[1:]
        df = pd.DataFrame(rows, columns=header)
        return df

    except Exception as exc:
        logger.error(f"Error fetching from Citi Velocity for {citi_tag}: {exc}", exc_info=True)
        return None
    finally:
        if wb:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        if created_new and excel:
            try:
                excel.Quit()
            except Exception:
                pass


def validate_ingestion_frame(df: pd.DataFrame, allow_negative_rates: bool = False) -> pd.DataFrame:
    """
    Validates market observations before database commit:
    - Filters out null, NaN, or non-positive close prices
    - Filters out placeholder 100.00 prices (with 0 volume) on STIR futures unless allow_negative_rates=True
    """
    if df is None or df.empty:
        return pd.DataFrame()

    clean = df.copy()
    if "close_price" in clean.columns:
        clean["close_price"] = pd.to_numeric(clean["close_price"], errors="coerce")
        clean = clean.dropna(subset=["close_price"])
        clean = clean[clean["close_price"] > 0]

    # STIR futures placeholder filter (FF, SFR, SR3, ER)
    if not clean.empty and "symbol" in clean.columns:
        stir_mask = clean["symbol"].str.match(r"^(FF|SFR|SR3|ER|L )\d+", na=False)
        if not allow_negative_rates and stir_mask.any():
            # Reject STIR prices >= 99.90 with volume <= 0
            vol = pd.to_numeric(clean.get("volume", 0), errors="coerce").fillna(0)
            glitch_mask = stir_mask & (clean["close_price"] >= 99.90) & (vol <= 0)
            clean = clean[~glitch_mask]

    return clean


def transform_to_daily_prices(raw_df: pd.DataFrame, canonical_symbol: str) -> pd.DataFrame:
    """
    Transforms raw Citi Velocity output into the canonical daily_prices schema:
    [trade_date / datetime, symbol, open_price, high_price, low_price, close_price, volume]
    """
    if raw_df is None or raw_df.empty:
        return pd.DataFrame()

    df = raw_df.copy()
    
    # Identify Date column
    date_col = None
    for c in df.columns:
        if any(k in str(c).lower() for k in ["date", "time", "datetime", "timestamp"]):
            date_col = c
            break
    if not date_col:
        date_col = df.columns[0]
        
    df["datetime"] = pd.to_datetime(df[date_col], errors="coerce")
    df = df.dropna(subset=["datetime"])
    df["trade_date"] = df["datetime"].dt.strftime("%Y-%m-%d")
    df["symbol"] = canonical_symbol

    # Identify Price / Close column
    price_cols = [c for c in df.columns if c not in ["datetime", "trade_date", "symbol", date_col]]
    
    if len(price_cols) >= 4:
        df["open_price"] = pd.to_numeric(df[price_cols[0]], errors="coerce")
        df["high_price"] = pd.to_numeric(df[price_cols[1]], errors="coerce")
        df["low_price"] = pd.to_numeric(df[price_cols[2]], errors="coerce")
        df["close_price"] = pd.to_numeric(df[price_cols[3]], errors="coerce")
    elif len(price_cols) == 1:
        close_val = pd.to_numeric(df[price_cols[0]], errors="coerce")
        df["close_price"] = close_val
        df["open_price"] = close_val
        df["high_price"] = close_val
        df["low_price"] = close_val
    else:
        # Fallback
        first_numeric = price_cols[0] if price_cols else df.columns[-1]
        df["close_price"] = pd.to_numeric(df[first_numeric], errors="coerce")
        df["open_price"] = df["close_price"]
        df["high_price"] = df["close_price"]
        df["low_price"] = df["close_price"]

    df["volume"] = 0
    
    target_cols = ["trade_date", "datetime", "symbol", "open_price", "high_price", "low_price", "close_price", "volume"]
    result = df[target_cols].dropna(subset=["close_price"]).sort_values("datetime").reset_index(drop=True)
    return validate_ingestion_frame(result)


def upsert_daily_prices(df: pd.DataFrame, engine) -> int:
    """
    Upserts price DataFrame into daily_prices table using ON DUPLICATE KEY UPDATE.
    Prevents table fragmentation or _1 shadow table creation.
    """
    if df is None or df.empty:
        return 0

    valid_df = validate_ingestion_frame(df)
    if valid_df.empty:
        logger.warning("No valid records to upsert after pre-commit validation.")
        return 0

    inserted_count = 0
    table_name = "daily_prices"

    try:
        # Write to database (handling SQLite and MySQL/MariaDB)
        with engine.begin() as conn:
            # Create table if not exists
            if engine.dialect.name == "sqlite":
                conn.execute(text(f"""
                    CREATE TABLE IF NOT EXISTS {table_name} (
                        trade_date TEXT,
                        datetime TEXT,
                        symbol TEXT,
                        open_price REAL,
                        high_price REAL,
                        low_price REAL,
                        close_price REAL,
                        volume REAL,
                        PRIMARY KEY (trade_date, symbol)
                    )
                """))
                for _, row in valid_df.iterrows():
                    conn.execute(text(f"""
                        INSERT OR REPLACE INTO {table_name} (trade_date, datetime, symbol, open_price, high_price, low_price, close_price, volume)
                        VALUES (:trade_date, :datetime, :symbol, :open_price, :high_price, :low_price, :close_price, :volume)
                    """), row.to_dict())
                inserted_count = len(valid_df)
            else:
                for _, row in valid_df.iterrows():
                    conn.execute(text(f"""
                        INSERT INTO {table_name} (`trade_date`, `datetime`, `symbol`, `open_price`, `high_price`, `low_price`, `close_price`, `volume`)
                        VALUES (:trade_date, :datetime, :symbol, :open_price, :high_price, :low_price, :close_price, :volume)
                        ON DUPLICATE KEY UPDATE
                            `open_price` = VALUES(`open_price`),
                            `high_price` = VALUES(`high_price`),
                            `low_price` = VALUES(`low_price`),
                            `close_price` = VALUES(`close_price`),
                            `volume` = VALUES(`volume`)
                    """), row.to_dict())
                inserted_count = len(valid_df)

        logger.info(f"Successfully upserted {inserted_count} records for symbol '{valid_df['symbol'].iloc[0]}' into '{table_name}'.")
    except Exception as e:
        logger.error(f"Error during upsert: {e}", exc_info=True)
        # Fallback to local Parquet cache
        parquet_dir = PROJECT_ROOT / "data" / "parquet" / "daily_prices"
        parquet_dir.mkdir(parents=True, exist_ok=True)
        sym_clean = valid_df["symbol"].iloc[0].replace(" ", "_").replace("/", "_")
        parquet_path = parquet_dir / f"{sym_clean}.parquet"
        valid_df.to_parquet(parquet_path, index=False)
        logger.info(f"Saved fallback copy to: {parquet_path}")
        inserted_count = len(valid_df)

    return inserted_count


def run_citi_ingestion(symbols: Sequence[str] | None = None, period: str = "1M") -> dict[str, int]:
    """
    Main entrypoint for Citi Velocity ingestion job.
    """
    target_symbols = symbols or list(CITI_FX_TICKER_MAP.keys())
    engine = get_db_engine()
    results = {}

    for sym in target_symbols:
        tag = CITI_FX_TICKER_MAP.get(sym)
        if not tag:
            logger.warning(f"No Citi Velocity tag found for symbol: {sym}")
            continue

        raw_df = fetch_citi_time_series(tag, period=period)
        if raw_df is not None:
            clean_df = transform_to_daily_prices(raw_df, canonical_symbol=sym)
            count = upsert_daily_prices(clean_df, engine)
            results[sym] = count
        else:
            results[sym] = 0

    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Citi Velocity Daily Ingestion")
    parser.add_argument("--symbols", nargs="*", help="Specific symbols to ingest")
    parser.add_argument("--period", default="1M", help="Lookback period (e.g. 1M, 1Y, 5Y)")
    args = parser.parse_args()

    run_citi_ingestion(symbols=args.symbols, period=args.period)
