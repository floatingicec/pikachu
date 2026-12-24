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

from src.core.api_bloomberg import bdh, bdp
from src.core.cfg_base import db_password, db_port, db_user, sql_server
from src.data.access.storage.connections import create_database_engine
from src.data.fx_vol_surface_loader import _fwd_candidates

CROSS_TRIANGLE_PAIRS: tuple[str, ...] = (
    "EURJPY", "GBPJPY", "EURCHF", "CHFJPY", "EURGBP", "AUDJPY", "EURAUD",
)

EM_EXTENDED_PAIRS: tuple[str, ...] = (
    "USDPLN", "USDHUF", "USDCZK", "USDCLP", "USDCOP",
)

DEFAULT_PAIRS: tuple[str, ...] = tuple(dict.fromkeys((
    "EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD",
    "USDCNH", "USDSGD", "USDKRW", "USDTWD", "USDINR", "USDIDR", "USDMYR",
    "USDPHP", "USDTHB", "USDMXN", "USDZAR", "USDBRL", "XAUUSD",
    *CROSS_TRIANGLE_PAIRS,
    *EM_EXTENDED_PAIRS,
)))

SHORT_ATM_TENORS: tuple[str, ...] = ("1W", "2W")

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
        for st_lbl in SHORT_ATM_TENORS:
            tickers.append(f"{p}V{st_lbl} Curncy")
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
    spot_set = {f"{str(p).replace(' Curncy', '').strip().upper()} Curncy" for p in pairs}
    tickers = build_ticker_list(pairs)
    spot_tickers = [t for t in tickers if t in spot_set]
    quote_tickers = [t for t in tickers if t not in spot_set]
    print(f"[sync_fx_vol_smile_bbg] Fetching {len(spot_tickers)} spots (OHLC) + {len(quote_tickers)} smile/fwd quotes for {len(pairs)} pairs (trade_date={t_date})...")

    rows = []

    def _safe_pos_float(val) -> float | None:
        v = pd.to_numeric(val, errors="coerce")
        if pd.isna(v) or not np.isfinite(float(v)) or float(v) <= 0.0:
            return None
        return round(float(v), 8)

    # 1. Spot OHLC quotes (PX_LAST, PX_HIGH, PX_LOW) for intraday barrier monitoring
    for batch in _chunked(spot_tickers, 80):
        df = bdp(list(batch), ["PX_LAST", "PX_HIGH", "PX_LOW"])
        if df is None or df.empty:
            continue
        for sym in batch:
            if sym not in df.index:
                continue
            close_v = _safe_pos_float(df.loc[sym, "PX_LAST"]) if "PX_LAST" in df.columns else None
            if close_v is None:
                continue
            high_v = _safe_pos_float(df.loc[sym, "PX_HIGH"]) if "PX_HIGH" in df.columns else None
            low_v = _safe_pos_float(df.loc[sym, "PX_LOW"]) if "PX_LOW" in df.columns else None
            if high_v is not None:
                high_v = max(high_v, close_v)
            if low_v is not None:
                low_v = min(low_v, close_v)
            rows.append({
                "symbol": sym,
                "field": "close_price",
                "trade_date": t_date,
                "close_price": close_v,
                "high_price": high_v,
                "low_price": low_v,
                "source": "bloomberg",
                "dataset_version": "bbg_live_fx_smile_v1",
                "provider_timestamp": now_utc,
                "available_at": now_utc,
                "ingested_at": now_utc,
            })

    # 2. Vol smile, 1W/2W short ATM, FX forward points & SOFR OIS quotes
    for batch in _chunked(quote_tickers, 80):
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
            # Reject bogus zero ATM vol
            if (sym.endswith(" Curncy") and "V" in sym and "25" not in sym and "10" not in sym) and fval <= 0.0:
                continue
            rows.append({
                "symbol": sym,
                "field": "close_price",
                "trade_date": t_date,
                "close_price": round(fval, 8),
                "high_price": None,
                "low_price": None,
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
            symbol, field, trade_date, close_price, high_price, low_price, source,
            dataset_version, provider_timestamp, available_at, ingested_at
        )
        VALUES (
            :symbol, :field, :trade_date, :close_price, :high_price, :low_price, :source,
            :dataset_version, :provider_timestamp, :available_at, :ingested_at
        )
        ON DUPLICATE KEY UPDATE
            close_price = VALUES(close_price),
            high_price = COALESCE(VALUES(high_price), high_price),
            low_price = COALESCE(VALUES(low_price), low_price),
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


def backfill_fx_vol_history(
    pairs: Sequence[str] = DEFAULT_PAIRS,
    days: int = 400,
    end_date: dt.date | None = None,
) -> int:
    """Backfill historical spot OHLC + ATM (1W/1M/3M/6M/1Y) + 25R/25B (1M/3M/1Y) via Bloomberg BDH."""
    end_dt = end_date or dt.date.today()
    start_dt = end_dt - dt.timedelta(days=int(days))
    now_utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    clean_pairs = [str(p).replace(" Curncy", "").strip().upper() for p in pairs]
    spot_tickers = list(dict.fromkeys(f"{p} Curncy" for p in clean_pairs))
    vol_tickers: List[str] = []
    for p in clean_pairs:
        for t_lbl in ("1W", "1M", "3M", "6M", "1Y"):
            vol_tickers.append(f"{p}V{t_lbl} Curncy")
        for t_lbl in ("1M", "3M", "1Y"):
            vol_tickers.append(f"{p}25R{t_lbl} Curncy")
            vol_tickers.append(f"{p}25B{t_lbl} Curncy")
    vol_tickers = list(dict.fromkeys(vol_tickers))

    print(
        f"[sync_fx_vol_smile_bbg] Backfilling {len(spot_tickers)} spots (OHLC) + {len(vol_tickers)} vol/smile series "
        f"({start_dt} -> {end_dt})..."
    )

    def _safe_num(val, *, positive_only: bool = False) -> float | None:
        v = pd.to_numeric(val, errors="coerce")
        if pd.isna(v) or not np.isfinite(float(v)):
            return None
        fv = float(v)
        if positive_only and fv <= 0.0:
            return None
        return round(fv, 8)

    rows: List[dict] = []

    # 1. Spot OHLC history
    for batch in _chunked(spot_tickers, 15):
        df = bdh(list(batch), ["PX_LAST", "PX_HIGH", "PX_LOW"], start_dt, end_dt)
        if df is None or df.empty:
            continue
        is_mi = isinstance(df.columns, pd.MultiIndex)
        for sym in batch:
            for d_idx in df.index:
                t_d = pd.Timestamp(d_idx).date()
                if is_mi:
                    if (sym, "PX_LAST") not in df.columns:
                        continue
                    c_v = _safe_num(df.loc[d_idx, (sym, "PX_LAST")], positive_only=True)
                    h_v = _safe_num(df.loc[d_idx, (sym, "PX_HIGH")], positive_only=True) if (sym, "PX_HIGH") in df.columns else None
                    l_v = _safe_num(df.loc[d_idx, (sym, "PX_LOW")], positive_only=True) if (sym, "PX_LOW") in df.columns else None
                else:
                    c_v = _safe_num(df.loc[d_idx, "PX_LAST"], positive_only=True) if "PX_LAST" in df.columns else None
                    h_v = _safe_num(df.loc[d_idx, "PX_HIGH"], positive_only=True) if "PX_HIGH" in df.columns else None
                    l_v = _safe_num(df.loc[d_idx, "PX_LOW"], positive_only=True) if "PX_LOW" in df.columns else None
                if c_v is None:
                    continue
                if h_v is not None:
                    h_v = max(h_v, c_v)
                if l_v is not None:
                    l_v = min(l_v, c_v)
                rows.append({
                    "symbol": sym,
                    "field": "close_price",
                    "trade_date": t_d,
                    "close_price": c_v,
                    "high_price": h_v,
                    "low_price": l_v,
                    "source": "bloomberg",
                    "dataset_version": "bbg_hist_fx_smile_v1",
                    "provider_timestamp": now_utc,
                    "available_at": now_utc,
                    "ingested_at": now_utc,
                })

    # 2. Vol & 25R/25B smile history
    for batch in _chunked(vol_tickers, 25):
        df = bdh(list(batch), ["PX_LAST"], start_dt, end_dt)
        if df is None or df.empty:
            continue
        is_mi = isinstance(df.columns, pd.MultiIndex)
        for sym in batch:
            is_atm = ("V" in sym and "25" not in sym and "10" not in sym)
            if is_mi:
                if (sym, "PX_LAST") in df.columns:
                    ser = df[(sym, "PX_LAST")]
                elif sym in df.columns.get_level_values(0):
                    sub = df[sym]
                    ser = sub.iloc[:, 0] if isinstance(sub, pd.DataFrame) else sub
                else:
                    continue
            elif sym in df.columns:
                ser = df[sym]
            else:
                continue
            for d_idx, raw_v in ser.items():
                fv = _safe_num(raw_v, positive_only=is_atm)
                if fv is None:
                    continue
                rows.append({
                    "symbol": sym,
                    "field": "close_price",
                    "trade_date": pd.Timestamp(d_idx).date(),
                    "close_price": fv,
                    "high_price": None,
                    "low_price": None,
                    "source": "bloomberg",
                    "dataset_version": "bbg_hist_fx_smile_v1",
                    "provider_timestamp": now_utc,
                    "available_at": now_utc,
                    "ingested_at": now_utc,
                })

    if not rows:
        print("[sync_fx_vol_smile_bbg] No historical rows returned from Bloomberg BDH.")
        return 0

    eng = create_database_engine(
        f"mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/pikachu_v2"
    )
    upsert_sql = text(
        """
        INSERT INTO daily_prices (
            symbol, field, trade_date, close_price, high_price, low_price, source,
            dataset_version, provider_timestamp, available_at, ingested_at
        )
        VALUES (
            :symbol, :field, :trade_date, :close_price, :high_price, :low_price, :source,
            :dataset_version, :provider_timestamp, :available_at, :ingested_at
        )
        ON DUPLICATE KEY UPDATE
            close_price = VALUES(close_price),
            high_price = COALESCE(VALUES(high_price), high_price),
            low_price = COALESCE(VALUES(low_price), low_price),
            source = VALUES(source),
            dataset_version = VALUES(dataset_version),
            provider_timestamp = VALUES(provider_timestamp),
            available_at = VALUES(available_at),
            ingested_at = VALUES(ingested_at)
        """
    )
    with eng.begin() as conn:
        for chunk in _chunked(rows, 1000):
            conn.execute(upsert_sql, list(chunk))

    print(f"[sync_fx_vol_smile_bbg] Backfilled {len(rows)} historical rows into pikachu_v2.daily_prices ({start_dt} -> {end_dt}).")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync live Bloomberg FX 5-pillar vol smile & forwards to MariaDB.")
    parser.add_argument("--pairs", nargs="*", default=list(DEFAULT_PAIRS))
    parser.add_argument("--backfill-days", type=int, default=0, help="If >0, backfill N calendar days of spot OHLC + ATM/25RR/25BF via BDH.")
    args = parser.parse_args()
    if args.backfill_days and args.backfill_days > 0:
        backfill_fx_vol_history(args.pairs, days=int(args.backfill_days))
    else:
        sync_fx_vol_smile(args.pairs)
