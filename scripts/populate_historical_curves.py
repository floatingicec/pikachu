"""
Populate Historical Curves: CNY-3m, HKD-3m, USD-OIS, EUR-OIS, JPY-OIS, KRW-3m.
Fetches up to 1000 daily historical snapshots (~4 years since June 2022) from Bloomberg using BQL.
Saves curve snapshots to the curve_objects table in pikachu_v2.
"""
import json
import os
import sys
from datetime import date, datetime
import logging

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from sqlalchemy import create_engine, text
from src.core.api_bloomberg import bulkref, bql
from src.core.cfg_base import sql_string
from src.dashboard.curve_cache_manager import load_registry

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("populate_historical_curves")

# Target curves mapped in curve_registry.json
TARGET_CURVES = [
    "CNY-3m",   # CNY NDIRS (vs 7D Repo)
    "HKD-3m",   # HKD HIBOR 3M swap
    "USD-OIS",  # USD SOFR OIS
    "EUR-OIS",  # EUR ESTR OIS
    "JPY-OIS",  # JPY TONA OIS
    "KRW-3m",   # KRW CD 3M swap
    "AUD-OIS",  # AUD AONIA OIS
    "AUD-3m",   # AUD 3M swap
    "NZD-3m",   # NZD 3M swap
    "THB-OIS",  # THB Offshore THOR
    "SGD-OIS",  # SGD SORA OIS
    "CNY-3m-Offsh", # CNY Offshore NDIRS
    "KRW-3m-Offsh", # KRW Offshore swap
    "THB-OIS-Onsh", # THB Onshore THOR
]

START_DATE = "2011-06-21"  # ~15 years back to get historical snapshots
END_DATE = date.today().isoformat()


def process_curve(engine, curve_key: str, entry: dict) -> None:
    ticker = entry.get("bbg_ticker")
    if not ticker:
        logger.warning(f"No Bloomberg ticker configured for {curve_key}. Skipping.")
        return

    logger.info(f"=== Processing {curve_key} ({ticker}) ===")

    # 1. Fetch current tenor mappings
    try:
        ref_df = bulkref(ticker, "CURVE_TENOR_RATES")
    except Exception as e:
        logger.error(f"Failed to fetch tenor mappings for {curve_key} via bulkref: {e}")
        return

    if ref_df is None or ref_df.empty:
        logger.warning(f"Tenor mapping returned empty for {curve_key}. Skipping.")
        return

    # Pivot to match tenors to tickers
    try:
        curve_data = ref_df.pivot(index="position", columns="name", values="value")
        mapping = {}
        for _, row in curve_data.iterrows():
            t_label = row.get("Tenor")
            t_ticker = row.get("Tenor Ticker")
            if t_label and t_ticker:
                mapping[str(t_ticker).strip().upper()] = str(t_label).strip()
        logger.info(f"Mapped {len(mapping)} tenors for {curve_key}.")
    except Exception as e:
        logger.error(f"Failed to parse tenor mappings for {curve_key}: {e}")
        return

    # 2. Run historical BQL query in 3-year chunks to bypass Bloomberg's 4MB response limit
    chunks = [
        ("2011-06-21", "2014-06-21"),
        ("2014-06-21", "2017-06-21"),
        ("2017-06-21", "2020-06-21"),
        ("2020-06-21", "2023-06-21"),
        ("2023-06-21", "2026-06-21"),
    ]
    
    total_saved = 0

    for chunk_start, chunk_end in chunks:
        query = f"get(PX_LAST(start='{chunk_start}', end='{chunk_end}')) for(curveMembers('{ticker}'))"
        logger.info(f"Querying history via BQL chunk {chunk_start} to {chunk_end}: {query}")
        try:
            df = bql(query)
        except Exception as e:
            logger.error(f"BQL historical query chunk failed for {curve_key} ({chunk_start}-{chunk_end}): {e}")
            continue

        if df is None or df.empty:
            logger.warning(f"BQL returned no historical data for {curve_key} chunk {chunk_start}-{chunk_end}.")
            continue

        # Filter for DATE rows
        dates_df = df[df["secondary_name"] == "DATE"]
        if dates_df.empty:
            continue

        # Group by date and reconstruct the curve snapshots for this chunk
        snapshots = {}
        for _, row in dates_df.iterrows():
            sec = str(row["security"]).strip().upper()
            tenor = mapping.get(sec)
            if not tenor:
                continue
            
            raw_date_str = str(row["secondary_value"]).split("T")[0]
            try:
                val_date = datetime.strptime(raw_date_str, "%Y-%m-%d").date()
            except ValueError:
                continue

            val = row["value"]
            if val is None or (isinstance(val, float) and pd.isna(val)):
                continue

            if val_date not in snapshots:
                snapshots[val_date] = {}
            snapshots[val_date][tenor] = round(float(val), 6)

        params_list = []
        for val_date, tenor_rates in snapshots.items():
            if len(tenor_rates) < 3:
                # Need at least 3 points for a valid curve
                continue
            params_list.append({
                "cid": entry.get("curve_id") or 0,
                "ck": curve_key,
                "ccy": entry.get("currency", ""),
                "ctype": entry.get("type", ""),
                "adate": val_date,
                "bbg": ticker,
                "tenors": json.dumps(tenor_rates),
            })

        if params_list:
            sql_parts = []
            binds = {}
            for idx, param in enumerate(params_list):
                sql_parts.append(
                    f"(:cid{idx}, :ck{idx}, :ccy{idx}, :ctype{idx}, :adate{idx}, "
                    f"'bloomberg_swap_curve', :bbg{idx}, :tenors{idx}, NOW(), NOW())"
                )
                binds[f"cid{idx}"] = param["cid"]
                binds[f"ck{idx}"] = param["ck"]
                binds[f"ccy{idx}"] = param["ccy"]
                binds[f"ctype{idx}"] = param["ctype"]
                binds[f"adate{idx}"] = param["adate"]
                binds[f"bbg{idx}"] = param["bbg"]
                binds[f"tenors{idx}"] = param["tenors"]

            sql = f"""
                INSERT INTO curve_objects
                    (curve_id, curve_key, currency, curve_type, as_of_date,
                     source, bbg_ticker, tenor_rates, created_at, updated_at)
                VALUES
                    {", ".join(sql_parts)}
                ON DUPLICATE KEY UPDATE
                    tenor_rates = VALUES(tenor_rates),
                    updated_at = NOW()
            """
            with engine.begin() as conn:
                conn.execute(text(sql), binds)
            total_saved += len(params_list)

    logger.info(f"Successfully saved {total_saved} snapshots to database for {curve_key}.")


def main():
    logger.info("Starting historical curve population...")
    
    registry = load_registry()
    curves = registry.get("curves", {})

    engine = create_engine(f"{sql_string}pikachu_v2", echo=False)

    for curve_key in TARGET_CURVES:
        if curve_key not in curves:
            logger.warning(f"Curve {curve_key} not found in registry. Skipping.")
            continue
        process_curve(engine, curve_key, curves[curve_key])

    engine.dispose()
    logger.info("Finished historical curve population.")


if __name__ == "__main__":
    main()
