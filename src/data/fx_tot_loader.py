"""Citi Terms-of-Trade (CTOT) ingestion & Unified DAO panel loader.

Ingests 5Y daily history for the 18 live verified Citi ToT series
(``CTOT<CCY> Index``) from Bloomberg into MariaDB ``daily_prices`` and
provides pure DAO-only read loaders for single-currency and quote-convention-
aligned FX relative ToT panels.

Strictly Zero-Mock: ``load_tot_panel`` and ``load_relative_tot_panel`` perform
zero live Bloomberg/network calls during UI or model execution and fail closed
with empty DataFrames when canonical DAO data is absent.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any, Mapping, Sequence

import pandas as pd

from src.data import dao, unified_dao

logger = logging.getLogger(__name__)

CTOT_UNIVERSE: dict[str, str] = {
    "USD": "CTOTUSD Index",
    "EUR": "CTOTEUR Index",
    "GBP": "CTOTGBP Index",
    "JPY": "CTOTJPY Index",
    "AUD": "CTOTAUD Index",
    "NZD": "CTOTNZD Index",
    "CAD": "CTOTCAD Index",
    "CHF": "CTOTCHF Index",
    "NOK": "CTOTNOK Index",
    "SEK": "CTOTSEK Index",
    "CNY": "CTOTCNY Index",
    "KRW": "CTOTKRW Index",
    "INR": "CTOTINR Index",
    "MXN": "CTOTMXN Index",
    "BRL": "CTOTBRL Index",
    "ZAR": "CTOTZAR Index",
    "SGD": "CTOTSGD Index",
    "TWD": "CTOTTWD Index",
}

_CCY_ALIAS: dict[str, str] = {
    "CNH": "CNY",
    "RMB": "CNY",
}

EXTENDED_FX_SPOT_SWAP: dict[str, tuple[str, str]] = {
    "EURUSD": ("EURUSD Curncy", "EUR3M Curncy"),
    "GBPUSD": ("GBPUSD Curncy", "GBP3M Curncy"),
    "USDJPY": ("USDJPY Curncy", "JPY3M Curncy"),
    "AUDUSD": ("AUDUSD Curncy", "AUD3M Curncy"),
    "NZDUSD": ("NZDUSD Curncy", "NZD3M Curncy"),
    "USDCAD": ("USDCAD Curncy", "CAD3M Curncy"),
    "USDCHF": ("USDCHF Curncy", "CHF3M Curncy"),
    "USDCNH": ("USDCNH Curncy", "CNH3M Curncy"),
    "USDSGD": ("USDSGD Curncy", "SGD3M Curncy"),
    "USDKRW": ("USDKRW Curncy", "KWN3M Curncy"),
    "USDINR": ("USDINR Curncy", "IRN3M Curncy"),
    "USDNOK": ("USDNOK Curncy", "NOK3M Curncy"),
    "USDSEK": ("USDSEK Curncy", "SEK3M Curncy"),
    "USDMXN": ("USDMXN Curncy", "MXN3M Curncy"),
    "USDBRL": ("USDBRL Curncy", "BCN3M Curncy"),
    "USDZAR": ("USDZAR Curncy", "ZAR3M Curncy"),
}


def _normalize_ccy(ccy: str) -> str:
    clean = str(ccy or "").strip().upper()
    return _CCY_ALIAS.get(clean, clean)


def _to_wide_numeric(frame: pd.DataFrame | None) -> pd.DataFrame:
    if frame is None or frame.empty:
        return pd.DataFrame()
    if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        work = frame.copy()
        work["trade_date"] = pd.to_datetime(work["trade_date"], errors="coerce")
        work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
        work = work.dropna(subset=["trade_date", "symbol", "close_price"])
        if work.empty:
            return pd.DataFrame()
        piv = work.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        ).sort_index()
        piv.index = pd.to_datetime(piv.index).normalize()
        return piv
    work = frame.apply(pd.to_numeric, errors="coerce")
    work.index = pd.to_datetime(work.index, errors="coerce")
    work = work.loc[work.index.notna()].sort_index()
    work.index = work.index.normalize()
    return work


def _read_dao_readonly(
    access: Any,
    symbols: tuple[str, ...],
    start_d: date,
    end_d: date,
) -> pd.DataFrame:
    ensure_fn = getattr(access.market, "ensure_history", None)
    if callable(ensure_fn):
        res = ensure_fn(
            symbols,
            start=start_d,
            end=end_d,
            fields=("close_price",),
            allow_ingest=False,
        )
    else:
        res = access.market.history(
            symbols=symbols,
            start=start_d,
            end=end_d,
            fields=("close_price",),
        )
    frame = getattr(res, "data", None) if not isinstance(res, pd.DataFrame) else res
    return _to_wide_numeric(frame)


def ingest_citi_tot_history(
    years: int = 5,
    *,
    data_access: Any = None,
    include_extended_fx: bool = True,
) -> dict[str, int]:
    """Ingest ``years`` of daily Citi ToT series (and optional extended FX spot/3M swaps) via live BBG -> MariaDB."""
    from src.data.fx_vol_cuts import is_bloomberg_online

    if not is_bloomberg_online():
        raise RuntimeError("Bloomberg Terminal (127.0.0.1:8194) is offline; cannot ingest Citi ToT history.")

    access = data_access or unified_dao
    end_dt = date.today() - timedelta(days=1)
    start_dt = end_dt - timedelta(days=int(max(1, years) * 366))

    counts: dict[str, int] = {}
    ctot_syms = tuple(CTOT_UNIVERSE.values())

    # Batch CTOT tickers through canonical DAO ingestion (populates daily_prices + raw parquet + version ledger)
    res_tot = access.market.ensure_history(
        ctot_syms,
        start=start_dt,
        end=end_dt,
        fields=("close_price",),
        allow_ingest=True,
        fresh_as_of=end_dt,
    )
    wide_tot = _to_wide_numeric(getattr(res_tot, "data", None))
    for sym in ctot_syms:
        if sym in wide_tot.columns:
            counts[sym] = int(wide_tot[sym].dropna().shape[0])
        else:
            counts[sym] = 0

    if include_extended_fx:
        ext_syms = sorted(
            {
                sym
                for pair in ("USDNOK", "USDSEK", "USDMXN", "USDBRL", "USDZAR", "EURUSD", "GBPUSD", "USDJPY")
                for sym in EXTENDED_FX_SPOT_SWAP[pair]
            }
        )
        for idx in range(0, len(ext_syms), 8):
            chunk = tuple(ext_syms[idx : idx + 8])
            try:
                res_fx = access.market.ensure_history(
                    chunk,
                    start=start_dt,
                    end=end_dt,
                    fields=("close_price",),
                    allow_ingest=True,
                    fresh_as_of=end_dt,
                )
                wide_fx = _to_wide_numeric(getattr(res_fx, "data", None))
                for sym in chunk:
                    counts[sym] = int(wide_fx[sym].dropna().shape[0]) if sym in wide_fx.columns else 0
            except Exception as exc:
                logger.warning("Extended FX chunk ingest warning for %s: %s", chunk, exc)

    return counts


def load_tot_panel(
    currencies: Sequence[str],
    start: date | datetime | str,
    end: date | datetime | str,
    *,
    data_access: Any = None,
) -> pd.DataFrame:
    """Load daily Citi ToT levels for ``currencies`` strictly from Unified DAO (zero network calls)."""
    access = data_access or unified_dao
    start_d = pd.Timestamp(start).date()
    end_d = pd.Timestamp(end).date()

    requested = [str(c).strip().upper() for c in currencies if str(c).strip()]
    if not requested:
        return pd.DataFrame()

    ccy_to_ticker: dict[str, str] = {}
    for ccy in requested:
        canon = _normalize_ccy(ccy)
        ticker = CTOT_UNIVERSE.get(canon)
        if ticker:
            ccy_to_ticker[ccy] = ticker

    if not ccy_to_ticker:
        return pd.DataFrame()

    unique_tickers = tuple(dict.fromkeys(ccy_to_ticker.values()))
    wide = _read_dao_readonly(access, unique_tickers, start_d, end_d)
    if wide.empty:
        return pd.DataFrame()

    out_cols: dict[str, pd.Series] = {}
    for ccy, ticker in ccy_to_ticker.items():
        if ticker in wide.columns:
            out_cols[ccy] = pd.to_numeric(wide[ticker], errors="coerce")

    if not out_cols:
        return pd.DataFrame()

    panel = pd.DataFrame(out_cols, index=wide.index).sort_index().ffill(limit=5)
    return panel.dropna(how="all")


def load_relative_tot_panel(
    pairs: Sequence[str],
    start: date | datetime | str,
    end: date | datetime | str,
    *,
    data_access: Any = None,
) -> pd.DataFrame:
    """Compute quote-convention-aligned relative Citi ToT (ToT_base - ToT_quote) for FX pairs.

    Examples:
      - ``EURUSD`` -> ``ToT_EUR - ToT_USD`` (positive = bullish EURUSD)
      - ``USDJPY`` -> ``ToT_USD - ToT_JPY`` (positive = bullish USDJPY)
      - ``USDCNH`` -> ``ToT_USD - ToT_CNY`` (positive = bullish USDCNH)
    """
    clean_pairs = [
        str(p).replace(" Curncy", "").strip().upper()
        for p in pairs
        if len(str(p).replace(" Curncy", "").strip()) >= 6
    ]
    if not clean_pairs:
        return pd.DataFrame()

    legs: list[str] = []
    pair_legs: dict[str, tuple[str, str]] = {}
    for pair in clean_pairs:
        base = _normalize_ccy(pair[:3])
        quote = _normalize_ccy(pair[3:6])
        if base in CTOT_UNIVERSE and quote in CTOT_UNIVERSE:
            pair_legs[pair] = (base, quote)
            legs.extend([base, quote])

    if not pair_legs:
        return pd.DataFrame()

    tot_df = load_tot_panel(tuple(dict.fromkeys(legs)), start, end, data_access=data_access)
    if tot_df.empty:
        return pd.DataFrame()

    rel_cols: dict[str, pd.Series] = {}
    for pair, (base, quote) in pair_legs.items():
        if base in tot_df.columns and quote in tot_df.columns:
            rel_cols[pair] = tot_df[base] - tot_df[quote]

    if not rel_cols:
        return pd.DataFrame()

    return pd.DataFrame(rel_cols, index=tot_df.index).sort_index().dropna(how="all")


__all__ = [
    "CTOT_UNIVERSE",
    "EXTENDED_FX_SPOT_SWAP",
    "ingest_citi_tot_history",
    "load_tot_panel",
    "load_relative_tot_panel",
]
