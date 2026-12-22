"""Real Equity Implied Volatility Surface & Variance Risk Premium (VRP) service.

Queries live Bloomberg moneyness-by-tenor implied volatility surfaces
(``<TENOR>_IMPVOL_<MNY>MNY_DF``) with a fast Last-Known-Good (LKG) parquet
cache under ``data/cache/vol/`` and computes 1M Variance Risk Premium (VRP) from
canonical MariaDB ``daily_prices`` via UnifiedDAO.

Strictly Zero-Mock: never fabricates linear skew or fake surface points when
neither live Bloomberg nor a real LKG snapshot is available.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import os
import re
from typing import Any

import numpy as np
import pandas as pd

from src.data import dao

logger = logging.getLogger(__name__)

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_VOL_CACHE_DIR = os.path.join(_PROJECT_ROOT, "data", "cache", "vol")

_EQUITY_TENORS: tuple[tuple[str, str], ...] = (
    ("30DAY", "1M"),
    ("60DAY", "2M"),
    ("3MTH", "3M"),
    ("6MTH", "6M"),
    ("12MTH", "1Y"),
    ("18MTH", "18M"),
    ("24MTH", "2Y"),
)

_EQUITY_MONEYNESS: tuple[tuple[str, str], ...] = (
    ("90.0%", "90%"),
    ("95.0%", "95%"),
    ("97.5%", "97.5%"),
    ("100.0%", "100%"),
    ("102.5%", "102.5%"),
    ("105.0%", "105%"),
    ("110.0%", "110%"),
)

_VOL_INDEX_MAP: dict[str, str] = {
    "SPX Index": "VIX Index",
    "NDX Index": "VXN Index",
    "RTY Index": "RVX Index",
    "SX5E Index": "V2X Index",
}


def _safe_ticker_slug(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", str(ticker or "").strip()).strip("_")


def _surface_cache_paths(ticker: str) -> tuple[str, str]:
    slug = _safe_ticker_slug(ticker)
    pq_path = os.path.join(_VOL_CACHE_DIR, f"equity_vol_surface_{slug}.parquet")
    meta_path = os.path.join(_VOL_CACHE_DIR, f"equity_vol_surface_{slug}.meta.json")
    return pq_path, meta_path


def _is_bloomberg_ready() -> bool:
    try:
        from src.data.fx_vol_cuts import is_bloomberg_online

        return bool(is_bloomberg_online())
    except Exception:
        return False


def _load_lkg_surface(ticker: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    pq_path, meta_path = _surface_cache_paths(ticker)
    if not os.path.exists(pq_path):
        return pd.DataFrame(), {}
    try:
        df = pd.read_parquet(pq_path)
        meta: dict[str, Any] = {}
        if os.path.exists(meta_path):
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
        if df is not None and not df.empty:
            df = df.apply(pd.to_numeric, errors="coerce")
            df.index.name = "Tenor"
            df.attrs["ticker"] = ticker
            df.attrs["as_of"] = meta.get("as_of")
            df.attrs["source"] = meta.get("source", "LKG Parquet Cache")
            df.attrs["data_status"] = "VALID"
            return df, meta
    except Exception as exc:
        logger.warning("Failed reading LKG equity vol surface for %s: %s", ticker, exc)
    return pd.DataFrame(), {}


def _save_lkg_surface(ticker: str, df: pd.DataFrame, as_of_iso: str, source: str) -> None:
    os.makedirs(_VOL_CACHE_DIR, exist_ok=True)
    pq_path, meta_path = _surface_cache_paths(ticker)
    df.to_parquet(pq_path)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "ticker": ticker,
                "as_of": as_of_iso,
                "source": source,
                "shape": [int(df.shape[0]), int(df.shape[1])],
            },
            f,
            indent=2,
        )


def _fetch_live_bbg_surface(ticker: str, *, data_access=None) -> pd.DataFrame:
    if data_access is None:
        from src.data import unified_dao as data_access

    fields = [f"{t_bbg}_IMPVOL_{m_bbg}MNY_DF" for t_bbg, _ in _EQUITY_TENORS for m_bbg, _ in _EQUITY_MONEYNESS]
    res = data_access.reference.snapshot([ticker], fields, allow_ingest=True, cache_ttl=3600)
    raw = res.data if res is not None else None
    if raw is None or raw.empty or ticker not in raw.index:
        return pd.DataFrame()

    row = raw.loc[ticker]
    matrix: dict[str, list[float]] = {m_lbl: [] for _, m_lbl in _EQUITY_MONEYNESS}
    tenor_labels: list[str] = []

    for t_bbg, t_lbl in _EQUITY_TENORS:
        tenor_labels.append(t_lbl)
        for m_bbg, m_lbl in _EQUITY_MONEYNESS:
            fld = f"{t_bbg}_IMPVOL_{m_bbg}MNY_DF"
            val = row.get(fld)
            try:
                fval = float(val) if val is not None and pd.notna(val) else np.nan
            except (TypeError, ValueError):
                fval = np.nan
            matrix[m_lbl].append(fval if (np.isfinite(fval) and fval > 0.0) else np.nan)

    df = pd.DataFrame(matrix, index=tenor_labels)
    df.index.name = "Tenor"
    df = df.dropna(axis=0, how="all").dropna(axis=1, how="all")
    if df.empty or df.shape[0] < 2 or df.shape[1] < 2:
        return pd.DataFrame()

    as_of_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    source = "Bloomberg Live Moneyness-by-Tenor IV Surface"
    df.attrs["ticker"] = ticker
    df.attrs["as_of"] = as_of_iso
    df.attrs["source"] = source
    df.attrs["data_status"] = "VALID"
    _save_lkg_surface(ticker, df, as_of_iso, source)
    return df


class EquityVolSurface:
    """Equity implied volatility surface, skew term structure, and VRP analytics."""

    def get_vol_surface(
        self,
        ticker: str = "SPX Index",
        *,
        force_refresh: bool = False,
        max_cache_age_hours: float = 24.0,
    ) -> pd.DataFrame:
        """Return real moneyness-by-tenor implied volatility surface (%).

        Checks the local LKG parquet cache first (unless ``force_refresh=True``
        or older than ``max_cache_age_hours`` while Bloomberg is online) so UI
        loads finish in < 10 ms. Fails closed with empty DataFrame and
        ``df.attrs['data_status'] = 'UNAVAILABLE'`` when neither live Bloomberg
        nor a real cached surface exists.
        """
        clean_ticker = str(ticker or "SPX Index").strip()
        cached_df, meta = _load_lkg_surface(clean_ticker)

        cache_fresh = False
        if not cached_df.empty and not force_refresh:
            _, meta_path = _surface_cache_paths(clean_ticker)
            if os.path.exists(meta_path):
                age_hours = (datetime.now().timestamp() - os.path.getmtime(meta_path)) / 3600.0
                cache_fresh = age_hours <= float(max_cache_age_hours)

        if not cached_df.empty and (cache_fresh or not _is_bloomberg_ready()):
            return cached_df

        if _is_bloomberg_ready():
            try:
                live_df = _fetch_live_bbg_surface(clean_ticker)
                if not live_df.empty:
                    return live_df
            except Exception as exc:
                logger.warning("Live Bloomberg IV surface fetch failed for %s: %s", clean_ticker, exc)

        if not cached_df.empty:
            cached_df.attrs["data_status"] = "DEGRADED"
            return cached_df

        # Strictly secondary backup: derive IV surface from sandboxed LSE Data 3.0 option chain
        # only when both live Bloomberg and LKG Parquet cache are unavailable.
        try:
            from src.data.access.free_sources.lse_options import (
                build_iv_surface_from_lse_chain,
                normalize_option_underlying,
            )

            if hasattr(dao, "free") and callable(getattr(dao.free, "options_chain_backup", None)):
                root = normalize_option_underlying(clean_ticker)
                if root:
                    chain_res = dao.free.options_chain_backup(underlying=root, latest_only=True, limit=5_000)
                    chain_df = getattr(chain_res, "data", None)
                    if isinstance(chain_df, pd.DataFrame) and not chain_df.empty:
                        backup_surf = build_iv_surface_from_lse_chain(chain_df, ticker=clean_ticker)
                        if not backup_surf.empty:
                            logger.info(
                                "Serving secondary LSE Data 3.0 backup option-chain IV surface for %s (%s)",
                                clean_ticker,
                                backup_surf.attrs.get("as_of"),
                            )
                            return backup_surf
        except Exception as exc:
            logger.debug("LSE backup option-chain surface fallback skipped for %s: %s", clean_ticker, exc)

        empty = pd.DataFrame()
        empty.attrs["ticker"] = clean_ticker
        empty.attrs["data_status"] = "UNAVAILABLE"
        empty.attrs["source"] = "Unavailable (No live Bloomberg, LKG cache, or LSE backup option chain)"
        return empty

    def get_skew_term_structure(self, ticker: str = "SPX Index") -> pd.DataFrame:
        """Compute real 95%-105% (or widest available) put-call skew term structure."""
        surf = self.get_vol_surface(ticker)
        if surf.empty:
            return pd.DataFrame()

        cols = list(surf.columns)
        put_col = "95%" if "95%" in cols else cols[0]
        call_col = "105%" if "105%" in cols else cols[-1]
        skew_vals = (pd.to_numeric(surf[put_col], errors="coerce") - pd.to_numeric(surf[call_col], errors="coerce")).dropna()
        if skew_vals.empty:
            return pd.DataFrame()

        atm_col = "100%" if "100%" in cols else cols[len(cols) // 2]
        out = pd.DataFrame(
            {
                "Tenor": skew_vals.index.astype(str),
                f"Skew ({put_col}-{call_col})": skew_vals.round(2).values,
                "ATM Vol (%)": pd.to_numeric(surf.loc[skew_vals.index, atm_col], errors="coerce").round(2).values,
            }
        )
        out.attrs["data_status"] = surf.attrs.get("data_status", "VALID")
        return out

    def get_vrp(self, ticker: str = "SPX Index") -> pd.DataFrame:
        """Compute 1M Variance Risk Premium (IV - 21D Realized Vol) from canonical DAO."""
        clean_ticker = str(ticker or "SPX Index").strip()
        vol_ticker = _VOL_INDEX_MAP.get(clean_ticker, "VIX Index")
        end_dt = datetime.now().date()
        start_dt = end_dt - timedelta(days=420)

        try:
            ensure_fn = getattr(dao.market, "ensure_history", None)
            if callable(ensure_fn):
                res = ensure_fn(
                    (clean_ticker, vol_ticker),
                    start=start_dt,
                    end=end_dt,
                    fields=("close_price",),
                    allow_ingest=False,
                )
            else:
                res = dao.market.history(
                    symbols=(clean_ticker, vol_ticker),
                    start=start_dt,
                    end=end_dt,
                    fields=("close_price",),
                )
            frame = getattr(res, "data", None)
            if frame is None or frame.empty:
                return pd.DataFrame()

            if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
                work = frame.copy()
                work["trade_date"] = pd.to_datetime(work["trade_date"], errors="coerce")
                work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
                piv = work.pivot_table(
                    index="trade_date", columns="symbol", values="close_price", aggfunc="last"
                ).sort_index()
            else:
                piv = frame.apply(pd.to_numeric, errors="coerce").sort_index()

            if clean_ticker not in piv.columns or vol_ticker not in piv.columns:
                return pd.DataFrame()

            px = piv[clean_ticker].dropna()
            iv = piv[vol_ticker].dropna()
            if px.empty or iv.empty:
                return pd.DataFrame()

            ret = np.log(px / px.shift(1))
            rv_1m = ret.rolling(21).std() * np.sqrt(252.0) * 100.0

            df = pd.DataFrame(
                {
                    "Implied Vol (1M)": iv,
                    "Realized Vol (1M)": rv_1m,
                }
            ).dropna()
            if df.empty:
                return pd.DataFrame()

            df["VRP"] = df["Implied Vol (1M)"] - df["Realized Vol (1M)"]
            df = df.tail(252)
            df.index.name = "Date"
            df.attrs["data_status"] = "VALID"
            df.attrs["vol_ticker"] = vol_ticker
            return df
        except Exception as exc:
            logger.warning("Failed to compute VRP for %s: %s", clean_ticker, exc)
            return pd.DataFrame()


def get_equity_vol_surface() -> EquityVolSurface:
    return EquityVolSurface()


__all__ = [
    "EquityVolSurface",
    "get_equity_vol_surface",
]
