# -*- coding: utf-8 -*-
"""Sync live Bloomberg FX Spot, 5-Pillar Vol Smile (ATM/25RR/25BF/10RR/10BF),
FX Forward Points, and USD SOFR OIS into canonical MariaDB ``pikachu_v2.daily_prices``.

Usage:
    python scripts/sync_fx_vol_smile_bbg.py
    python scripts/sync_fx_vol_smile_bbg.py --pairs EURUSD USDJPY USDCNH
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from typing import Iterable, List, Sequence

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.core.api_bloomberg import bdp
from src.core.cfg_base import db_password, db_port, db_user, sql_server
from src.data.access.storage.connections import create_database_engine
from src.data.fx_vol_surface_loader import _fwd_candidates

DEFAULT_PAIRS: tuple[str, ...] = (
    "EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD",
    "USDCNH", "USDSGD", "USDKRW", "USDTWD", "USDINR", "USDIDR", "USDMYR",
    "USDPHP", "USDTHB", "USDMXN", "USDZAR", "USDBRL", "XAUUSD",
)

TENORS: tuple[tuple[int, str], ...] = (
    (1, "1M"),
    (2, "2M"),
    (3, "3M"),
    (6, "6M"),
    (12, "1Y"),
)

SOFR_OIS_TICKERS: tuple[str, ...] = (
    "USOSFRA Curncy",
    "USOSFRB Curncy",
    "USOSFRC Curncy",
    "USOSFRF Curncy",
    "USOSFR1 Curncy",
)


def build_ticker_list(pairs: Sequence[str]) -> List[str]:
    tickers: List[str] = list(SOFR_OIS_TICKERS)
    for raw_p in pairs:
        p = str(raw_p).replace(" Curncy", "").strip().upper()
        tickers.append(f"{p} Curncy")
        for m, t_lbl in TENORS:
            tickers.append(f"{p}V{t_lbl} Curncy")
            tickers.append(f"{p}25R{t_lbl} Curncy")
            tickers.append(f"{p}25B{t_lbl} Curncy")
            tickers.append(f"{p}10R{t_lbl} Curncy")
            tickers.append(f"{p}10B{t_lbl} Curncy")
            fwd_cands = _fwd_candidates(p, f"{m}M")
            if fwd_cands:
                tickers.append(fwd_cands[0])
    return list(dict.fromkeys(tickers))


def _chunked(seq: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def sync_fx_vol_smile(pairs: Sequence[str] = DEFAULT_PAIRS, trade_date: dt.date | None = None) -> int:
    t_date = trade_date or dt.date.today()
    now_utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    tickers = build_ticker_list(pairs)
    print(f"[sync_fx_vol_smile_bbg] Fetching {len(tickers)} live Bloomberg quotes for {len(pairs)} pairs (trade_date={t_date})...")

    rows = []
    for batch in _chunked(tickers, 80):
        df = bdp(list(batch), ["PX_LAST"])
        if df is None or df.empty:
            continue
        for sym in batch:
            if sym not in df.index:
                continue
            val = pd.to_numeric(df.loc[sym, "PX_LAST"], errors="coerce")
            if pd.isna(val) or not np.isfinite(float(val)):
                continue
            fval = float(val)
            # Reject bogus zero spot or zero ATM vol
            if (sym.endswith(" Curncy") and "V" in sym and "25" not in sym and "10" not in sym) and fval <= 0.0:
                continue
            rows.append({
                "symbol": sym,
                "field": "close_price",
                "trade_date": t_date,
                "close_price": round(fval, 8),
                "source": "bloomberg",
                "dataset_version": "bbg_live_fx_smile_v1",
                "provider_timestamp": now_utc,
                "available_at": now_utc,
                "ingested_at": now_utc,
            })

    if not rows:
        print("[sync_fx_vol_smile_bbg] No valid quotes returned from Bloomberg.")
        return 0

    eng = create_database_engine(
        f"mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/pikachu_v2"
    )
    upsert_sql = text(
        """
        INSERT INTO daily_prices (
            symbol, field, trade_date, close_price, source,
            dataset_version, provider_timestamp, available_at, ingested_at
        )
        VALUES (
            :symbol, :field, :trade_date, :close_price, :source,
            :dataset_version, :provider_timestamp, :available_at, :ingested_at
        )
        ON DUPLICATE KEY UPDATE
            close_price = VALUES(close_price),
            source = VALUES(source),
            dataset_version = VALUES(dataset_version),
            provider_timestamp = VALUES(provider_timestamp),
            available_at = VALUES(available_at),
            ingested_at = VALUES(ingested_at)
        """
    )
    with eng.begin() as conn:
        conn.execute(upsert_sql, rows)

    print(f"[sync_fx_vol_smile_bbg] Upserted {len(rows)} canonical quotes into pikachu_v2.daily_prices for {t_date}.")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync live Bloomberg FX 5-pillar vol smile & forwards to MariaDB.")
    parser.add_argument("--pairs", nargs="*", default=list(DEFAULT_PAIRS))
    args = parser.parse_args()
    sync_fx_vol_smile(args.pairs)
