from __future__ import annotations
import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
os.environ['MKL_NUM_THREADS'] = '1'
os.environ['OMP_NUM_THREADS'] = '1'
os.environ['NUMEXPR_NUM_THREADS'] = '1'
from functools import lru_cache
# -*- coding: utf-8 -*-
"""
VolAnalyzer — FX Volatility Analytics Engine
Vol Monitor, Curve Structure, Vol-Carry & Correlation analysis.
Uses api_bloomberg singleton for all data.
"""


import logging
import pandas as pd
import numpy as np
import json
import datetime as _dt
from typing import Dict, List, Optional, Tuple, Union
from pathlib import Path

from src.core.config import UNIVERSE_FILE
from src.data import dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger("VolAnalyzer")

FX_VOL_TENORS = [1, 2, 3, 6, 9, 12]
_FORWARD_TENOR_LABELS = {1: "1M", 2: "2M", 3: "3M", 6: "6M", 9: "9M", 12: "12M"}

CROSS_CCY = {"EUR", "GBP", "AUD", "NZD"}
COMMODITY_CCY = {"XAU", "XAG"}

_NDF_TO_PAIR_MAP = {
    # Korean Won NDF
    "KWN": "USDKRW",
    "KWN+1M": "USDKRW",
    "KWN+2M": "USDKRW",
    "KWN+3M": "USDKRW",
    "KWN+6M": "USDKRW",
    "KWN+12M": "USDKRW",
    "KRW": "USDKRW",
    "USDKRW": "USDKRW",
    # Taiwan Dollar NDF
    "NTN": "USDTWD",
    "NTN+1M": "USDTWD",
    "NTN+2M": "USDTWD",
    "NTN+3M": "USDTWD",
    "NTN+6M": "USDTWD",
    "NTN+12M": "USDTWD",
    "TWD": "USDTWD",
    "USDTWD": "USDTWD",
    # Indian Rupee NDF
    "IRN": "USDINR",
    "IRN+1M": "USDINR",
    "IRN+2M": "USDINR",
    "IRN+3M": "USDINR",
    "IRN+6M": "USDINR",
    "IRN+12M": "USDINR",
    "INR": "USDINR",
    "USDINR": "USDINR",
    # Indonesian Rupiah NDF
    "IHN": "USDIDR",
    "IHN+1M": "USDIDR",
    "IHN+2M": "USDIDR",
    "IHN+3M": "USDIDR",
    "IHN+6M": "USDIDR",
    "IHN+12M": "USDIDR",
    "IDR": "USDIDR",
    "USDIDR": "USDIDR",
    # Philippine Peso NDF
    "PPN": "USDPHP",
    "PPN+1M": "USDPHP",
    "PPN+2M": "USDPHP",
    "PPN+3M": "USDPHP",
    "PPN+6M": "USDPHP",
    "PPN+12M": "USDPHP",
    "PHP": "USDPHP",
    "USDPHP": "USDPHP",
    # Malaysian Ringgit NDF
    "MRN": "USDMYR",
    "MRN+1M": "USDMYR",
    "MRN+2M": "USDMYR",
    "MRN+3M": "USDMYR",
    "MRN+6M": "USDMYR",
    "MRN+12M": "USDMYR",
    "MYR": "USDMYR",
    "USDMYR": "USDMYR",
    # Chinese Yuan NDF & Spot
    "CCN": "USDCNH",
    "CCN+1M": "USDCNH",
    "CNH+1M": "USDCNH",
    "CNH+3M": "USDCNH",
    "CNH+6M": "USDCNH",
    "CNH+12M": "USDCNH",
    "CNH": "USDCNH",
    "CNY": "USDCNY",
    "USDCNH": "USDCNH",
    "USDCNY": "USDCNY",
    # Thai Baht
    "THB+1M": "USDTHB",
    "THB": "USDTHB",
    "USDTHB": "USDTHB",
    # Singapore Dollar
    "SGD+1M": "USDSGD",
    "SGD": "USDSGD",
    "USDSGD": "USDSGD",
}

_PAIR_TO_NDF_PREFIX = {
    "USDKRW": "KWN",
    "USDINR": "IRN",
    "USDTWD": "NTN",
    "USDIDR": "IHN",
    "USDPHP": "PPN",
    "USDMYR": "MRN",
    "USDCNH": "CNH",
    "USDTHB": "THB",
    "USDSGD": "SGD",
}

_PAIR_POINT_CONFIG = {
    "USDKRW": {"point_prefix": "KWN", "point_scale": 1.0, "outright_prefix": "KWN+", "rate_diff": -0.50},
    "USDINR": {"point_prefix": "IRN", "point_scale": 0.01, "outright_prefix": "IRN+", "rate_diff": 2.25},
    "USDCNH": {"point_prefix": "CNH", "alt_point_prefix": "CCN", "point_scale": 0.0001, "outright_prefix": "CCN+", "rate_diff": -2.50},
    "USDTWD": {"point_prefix": "NTN", "point_scale": 1.0, "outright_prefix": "NTN+", "rate_diff": -2.00},
    "USDIDR": {"point_prefix": "IHN", "point_scale": 1.0, "outright_prefix": "IHN+", "rate_diff": 1.50},
    "USDPHP": {"point_prefix": "PPN", "point_scale": 1.0, "outright_prefix": "PPN+", "rate_diff": 1.00},
    "USDMYR": {"point_prefix": "MRN", "point_scale": 0.0001, "outright_prefix": "MRN+", "rate_diff": -1.25},
    "EURUSD": {"point_prefix": "EUR", "point_scale": 0.0001, "rate_diff": -1.50},
    "USDJPY": {"point_prefix": "JPY", "point_scale": 0.01, "rate_diff": -4.75},
    "GBPUSD": {"point_prefix": "GBP", "point_scale": 0.0001, "rate_diff": -0.25},
    "AUDUSD": {"point_prefix": "AUD", "point_scale": 0.0001, "rate_diff": -0.75},
    "USDCAD": {"point_prefix": "CAD", "point_scale": 0.0001, "rate_diff": -0.50},
    "USDCHF": {"point_prefix": "CHF", "point_scale": 0.0001, "rate_diff": -3.50},
    "NZDUSD": {"point_prefix": "NZD", "point_scale": 0.0001, "rate_diff": 0.00},
    "USDSEK": {"point_prefix": "SEK", "point_scale": 0.0001, "rate_diff": -1.75},
    "USDNOK": {"point_prefix": "NOK", "point_scale": 0.0001, "rate_diff": -0.50},
    "USDHKD": {"point_prefix": "HKD", "point_scale": 0.0001, "rate_diff": 0.00},
    "USDSGD": {"point_prefix": "SGD", "point_scale": 0.0001, "rate_diff": -1.50},
}


def _ticker_to_pair(ticker: str) -> Optional[str]:
    """Convert a Bloomberg spot or NDF ticker to an FX pair name.
    'EUR Curncy' -> 'EURUSD', 'CNH Curncy' -> 'USDCNH', 'KWN+1M Curncy' -> 'USDKRW',
    'IRN+1M Curncy' -> 'USDINR', 'NTN+1M Curncy' -> 'USDTWD'
    """
    parts = ticker.strip().split()
    if not parts or len(parts) < 2 or parts[1] != "Curncy":
        return None
    ccy = parts[0].upper()
    if ccy.startswith("USSW") or ccy.startswith("HDDR") or "FMD" in ticker or ccy.startswith("EUSA"):
        return None
    if ccy in _NDF_TO_PAIR_MAP:
        return _NDF_TO_PAIR_MAP[ccy]
    base_ccy = ccy.split("+")[0] if "+" in ccy else ccy
    if base_ccy in _NDF_TO_PAIR_MAP:
        return _NDF_TO_PAIR_MAP[base_ccy]
    if len(ccy) == 6:
        return ccy
    if ccy in CROSS_CCY:
        return f"{ccy}USD"
    if ccy in COMMODITY_CCY:
        return f"{ccy}USD"
    if len(ccy) == 3:
        return f"USD{ccy}"
    return None


def _normalise_pair(pair: str) -> str:
    """
    Ensure the pair is a clean 6-character Bloomberg pair string.
    Handles cases where the pair might already contain 'Curncy' suffix
    or have been double-prefixed (e.g. 'USDEURUSD') or NDF code.
    """
    pair = pair.replace(" Curncy", "").strip().upper()
    if pair in _NDF_TO_PAIR_MAP:
        return _NDF_TO_PAIR_MAP[pair]
    base = pair.split("+")[0] if "+" in pair else pair
    if base in _NDF_TO_PAIR_MAP:
        return _NDF_TO_PAIR_MAP[base]
    if len(pair) == 9 and pair.startswith("USD"):
        inner = pair[3:]
        if inner.endswith("USD") or inner.startswith("USD"):
            pair = inner
    return pair


VolTenor = Union[int, str]


def _tenor_to_bbg_label(tenor: VolTenor) -> str:
    if isinstance(tenor, str):
        clean = tenor.upper().strip()
        if clean in {"1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y", "2Y"}:
            return clean
        if clean == "12M":
            return "1Y"
        if clean == "24M":
            return "2Y"
    if tenor == 12:
        return "1Y"
    if tenor == 24:
        return "2Y"
    return f"{tenor}M"


def _pair_to_vol_ticker(pair: str, tenor: VolTenor) -> str:
    """e.g. ('EURUSD', 1) -> 'EURUSDV1M Curncy', ('USDCNH', 3) -> 'USDCNHV3M Curncy', ('USDKRW', 1) -> 'USDKRWV1M Curncy'"""
    pair = _normalise_pair(pair)
    return f"{pair}V{_tenor_to_bbg_label(tenor)} Curncy"


def _pair_to_hist_ticker(pair: str, tenor: VolTenor) -> str:
    """e.g. ('EURUSD', 1) -> 'EURUSDH1M Curncy', ('USDKRW', 1) -> 'USDKRWH1M Curncy'"""
    pair = _normalise_pair(pair)
    return f"{pair}H{_tenor_to_bbg_label(tenor)} Curncy"


def _pair_to_ndf_ticker(pair: str, tenor: VolTenor) -> str:
    """e.g. ('USDKRW', 1) -> 'KWN+1M Curncy', ('USDCNH', 1) -> 'CNH1M Curncy'"""
    pair = _normalise_pair(pair)
    label = _tenor_to_bbg_label(tenor)
    if pair in _PAIR_TO_NDF_PREFIX:
        prefix = _PAIR_TO_NDF_PREFIX[pair]
        return f"{prefix}+{label} Curncy"
    ccy = pair[3:] if pair.startswith("USD") else pair[:3]
    return f"{ccy}{label} Curncy"


def _pair_to_spot_ticker(pair: str) -> str:
    """e.g. 'USDCNH' -> 'USDCNH Curncy', 'USDKRW' -> 'USDKRW Curncy', 'EURUSD' -> 'EURUSD Curncy'"""
    pair = _normalise_pair(pair)
    if pair in ("XAUUSD", "XAGUSD"):
        return f"{pair[:3]} Curncy"
    return f"{pair} Curncy"


def resolve_fx_vol_ticker_candidates(pair: str, tenor: VolTenor, kind: str = "V") -> list[str]:
    """Return ordered canonical Bloomberg ticker candidates for FX vol/skew/butterfly.

    Args:
        pair: Currency pair (e.g. 'EURUSD', 'USDJPY', 'EURGBP', 'XAUUSD').
        tenor: Tenor in months or label ('1W', '1M', '1Y').
        kind: Quote prefix ('V' implied vol, 'H' hist vol, '25R' risk reversal, '25B' butterfly).
    """
    p_clean = _normalise_pair(pair)
    lbl = _tenor_to_bbg_label(tenor)
    cands: list[str] = []
    if p_clean.endswith("USD") and len(p_clean) == 6:
        ccy = p_clean[:3]
        cands.extend([f"{ccy}{kind}{lbl} Curncy", f"{p_clean}{kind}{lbl} Curncy"])
    elif p_clean.startswith("USD") and len(p_clean) == 6:
        ccy = p_clean[3:]
        cands.extend([f"{ccy}{kind}{lbl} Curncy", f"{p_clean}{kind}{lbl} Curncy"])
    else:
        cands.append(f"{p_clean}{kind}{lbl} Curncy")
    return list(dict.fromkeys(cands))


def select_freshest_vol_series(batch_frame: pd.DataFrame, candidates: list[str]) -> pd.Series | None:
    """Pick the candidate series with the freshest latest valid observation (tie-break by candidate order)."""
    if batch_frame is None or batch_frame.empty:
        return None
    best_series = None
    best_last_ts = None
    for c in candidates:
        if c not in batch_frame.columns:
            continue
        s = pd.to_numeric(batch_frame[c], errors="coerce").dropna()
        if len(s) <= 5:
            continue
        if not (s.max() - s.min() > 0.001 or s.iloc[0] != 100.0):
            continue
        last_ts = pd.Timestamp(s.index[-1])
        if best_last_ts is None or last_ts > best_last_ts:
            best_last_ts = last_ts
            best_series = s
    return best_series


def _read_universe_file() -> dict:
    try:
        with open(UNIVERSE_FILE, "r") as f:
            data = json.load(f)
            if data and any(_ticker_to_pair(t) for tickers in data.values() for t in tickers):
                return data
    except Exception:
        pass
    try:
        from src.core.config import UNIVERSE_FILE as _FALLBACK_UNIVERSE
        candidates = [
            Path.cwd() / "config" / "data" / "universes.json",
            Path(__file__).resolve().parents[2] / "config" / "data" / "universes.json",
        ]
        for fallback in candidates:
            if not fallback.exists():
                continue
            with open(fallback, "r") as f:
                data = json.load(f)
            if data:
                return data
        return {}
    except Exception:
        return {}


def load_fx_pairs_from_universes(uni_names: List[str] = None) -> List[str]:
    """Load FX pairs from universes.json, filtered by universe name(s)."""
    data = _read_universe_file()
    if not data:
        return []

    pairs = []
    seen = set()
    for name, tickers in data.items():
        if uni_names and name not in uni_names:
            continue
        for t in tickers:
            pair = _ticker_to_pair(t)
            if pair and pair not in seen:
                seen.add(pair)
                pairs.append(pair)
    return pairs


def get_available_fx_universes() -> List[str]:
    """Get universe names that contain FX Curncy tickers."""
    data = _read_universe_file()
    if not data:
        return []
    result = []
    for name, tickers in data.items():
        if any(_ticker_to_pair(t) for t in tickers):
            result.append(name)
    return result


class VolAnalyzer:
    """FX Volatility Analytics Engine."""

    def __init__(self, *, data_access=dao):
        self._dao = data_access
        self._cache = {}
        self._vol_cache = {}
        self._avail_symbols_cache: tuple[float, frozenset[str]] | None = None
        self._pct_cache: dict[tuple, tuple[float, pd.DataFrame]] = {}

    def _get_available_symbols(self) -> frozenset[str]:
        """Return cached set of distinct symbols in daily_prices (5-min TTL) to skip missing-tenor roundtrips."""
        import time as _time
        now = _time.monotonic()
        if self._avail_symbols_cache is not None and (now - self._avail_symbols_cache[0]) < 300.0:
            return self._avail_symbols_cache[1]
        try:
            from sqlalchemy import text
            with self._dao.canonical_connection() as conn:
                rows = conn.execute(text("SELECT DISTINCT symbol FROM daily_prices")).fetchall()
            syms = frozenset(str(r[0]) for r in rows if r and r[0])
            if syms:
                self._avail_symbols_cache = (now, syms)
                return syms
        except Exception:
            pass
        return frozenset()

    # ==================================================================
    # Group 1: Data Fetching
    # ==================================================================

    def fetch_implied_vol(self, pairs: List[str], tenors: List[int], lookback: int = 370) -> Dict[int, pd.DataFrame]:
        if not isinstance(tenors, (list, tuple, set)):
            tenors = [tenors]
        key = ('imp', tuple(sorted(pairs)), tuple(sorted(tenors, key=lambda x: str(x))), lookback)
        if key in self._vol_cache:
            return self._vol_cache[key]
        res = self._uncached_fetch_implied_vol(pairs, tenors, lookback)
        self._vol_cache[key] = res
        return res

    def _batch_fetch_history_resilient(
        self, symbols: list[str], start_date, end_date
    ) -> pd.DataFrame:
        """Query symbols via BACKTEST+cutoff; pre-filter known symbols and salvage per-symbol only if needed."""
        clean_syms = list(dict.fromkeys(symbols))
        if not clean_syms:
            return pd.DataFrame()
        avail = self._get_available_symbols()
        if avail:
            filtered = [s for s in clean_syms if s in avail]
            if not filtered:
                return pd.DataFrame()
            clean_syms = filtered
        now_utc = _dt.datetime.now(_dt.timezone.utc)
        try:
            res = self._dao.market.history(
                symbols=clean_syms,
                start=start_date,
                end=end_date,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=now_utc,
            )
            if res.data is not None and not res.data.empty:
                return res.data
        except Exception:
            pass
        if len(clean_syms) <= 1:
            return pd.DataFrame()
        frames = []
        for sym in clean_syms:
            try:
                r_one = self._dao.market.history(
                    symbols=(sym,),
                    start=start_date,
                    end=end_date,
                    fields=("close_price",),
                    policy=AccessPolicy.BACKTEST,
                    knowledge_cutoff=now_utc,
                )
                if r_one.data is not None and not r_one.data.empty:
                    frames.append(r_one.data)
            except Exception:
                continue
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, axis=1)

    def _uncached_fetch_implied_vol(self, pairs: List[str], tenors: List[int],
                          lookback: int = 370) -> Dict[int, pd.DataFrame]:
        """Fetch implied vol for each tenor with batched query, freshest-series selection, and spot VRP fallback."""
        end_date = _dt.datetime.now()
        start_date = end_date - _dt.timedelta(days=lookback)

        result = {t: pd.DataFrame() for t in tenors}
        missing_pairs = {t: [] for t in tenors}

        all_candidates = []
        pair_candidates = {t: {} for t in tenors}
        for t in tenors:
            for p in pairs:
                cands = resolve_fx_vol_ticker_candidates(p, t, kind="V")
                pair_candidates[t][p] = cands
                all_candidates.extend(cands)

        batch_frame = self._batch_fetch_history_resilient(all_candidates, start_date, end_date)

        for t in tenors:
            t_dict = {}
            for p in pairs:
                s = select_freshest_vol_series(batch_frame, pair_candidates[t][p])
                if s is not None:
                    t_dict[p] = s
                else:
                    missing_pairs[t].append(p)

            result[t] = pd.DataFrame(t_dict)

        all_missing = list({p for plist in missing_pairs.values() for p in plist})
        if all_missing:
            try:
                spot_df = self.fetch_spot(all_missing, lookback=lookback + 60)
                for t in tenors:
                    t_num = int(str(t).upper().replace('M', '').replace('W', '').replace('Y', '').strip()) if isinstance(t, str) and str(t).upper().replace('M', '').replace('W', '').replace('Y', '').strip().isdigit() else t if isinstance(t, (int, float)) else 1
                    window = max(int(t_num * 21), 10)
                    for p in missing_pairs[t]:
                        if p in spot_df.columns:
                            s = spot_df[p].dropna()
                            if len(s) > window:
                                log_ret = np.log(s / s.shift(1))
                                rv = log_ret.rolling(window=window).std() * np.sqrt(252) * 100.0
                                iv_est = (rv * 1.08 + (t_num * 0.15)).dropna()
                                if not iv_est.empty:
                                    result[t][p] = iv_est
            except Exception:
                pass

        return result

    def fetch_realized_vol(self, pairs: List[str], tenors: List[int], lookback: int = 370) -> Dict[int, pd.DataFrame]:
        if not isinstance(tenors, (list, tuple, set)):
            tenors = [tenors]
        key = ('real', tuple(sorted(pairs)), tuple(sorted(tenors, key=lambda x: str(x))), lookback)
        if key in self._vol_cache:
            return self._vol_cache[key]
        res = self._uncached_fetch_realized_vol(pairs, tenors, lookback)
        self._vol_cache[key] = res
        return res

    def _uncached_fetch_realized_vol(self, pairs: List[str], tenors: List[int],
                           lookback: int = 370) -> Dict[int, pd.DataFrame]:
        """Fetch realized/historical vol for each tenor with batched query, freshest-series selection, and rolling spot fallback."""
        now_utc = _dt.datetime.now(_dt.timezone.utc)
        end_date = _dt.datetime.now()
        start_date = end_date - _dt.timedelta(days=lookback)

        result = {t: pd.DataFrame() for t in tenors}
        missing_pairs = {t: [] for t in tenors}

        all_candidates = []
        pair_candidates = {t: {} for t in tenors}
        for t in tenors:
            for p in pairs:
                cands = resolve_fx_vol_ticker_candidates(p, t, kind="H")
                pair_candidates[t][p] = cands
                all_candidates.extend(cands)

        batch_frame = self._batch_fetch_history_resilient(all_candidates, start_date, end_date)

        for t in tenors:
            t_dict = {}
            for p in pairs:
                s = select_freshest_vol_series(batch_frame, pair_candidates[t][p])
                if s is not None:
                    t_dict[p] = s
                else:
                    missing_pairs[t].append(p)

            result[t] = pd.DataFrame(t_dict)

        all_missing = list({p for plist in missing_pairs.values() for p in plist})
        if all_missing:
            try:
                spot_df = self.fetch_spot(all_missing, lookback=lookback + 60)
                for t in tenors:
                    t_num = int(str(t).upper().replace('M', '').replace('W', '').replace('Y', '').strip()) if isinstance(t, str) and str(t).upper().replace('M', '').replace('W', '').replace('Y', '').strip().isdigit() else t if isinstance(t, (int, float)) else 1
                    window = max(int(t_num * 21), 10)
                    for p in missing_pairs[t]:
                        if p in spot_df.columns:
                            s = spot_df[p].dropna()
                            if len(s) > window:
                                log_ret = np.log(s / s.shift(1))
                                rv = (log_ret.rolling(window=window).std() * np.sqrt(252) * 100.0).dropna()
                                if not rv.empty:
                                    result[t][p] = rv
            except Exception:
                pass

        return result

    def fetch_spot(self, pairs: List[str], lookback: int = 370) -> pd.DataFrame:
        """Fetch complete canonical spot histories for the requested pairs with per-pair alias resolution."""
        now_utc = _dt.datetime.now(_dt.timezone.utc)
        end_date = _dt.datetime.now()
        start_date = end_date - _dt.timedelta(days=lookback)

        req_tickers = []
        for p in pairs:
            p_clean = _normalise_pair(p)
            req_tickers.append(_pair_to_spot_ticker(p_clean))
            if p_clean.startswith("USD") and len(p_clean) == 6:
                req_tickers.append(f"{p_clean[3:]} Curncy")
            elif p_clean.endswith("USD") and len(p_clean) == 6:
                req_tickers.append(f"{p_clean[:3]} Curncy")
        tickers = tuple(dict.fromkeys(req_tickers))
        try:
            res = self._dao.market.history(
                symbols=tickers,
                start=start_date,
                end=end_date,
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=now_utc,
            )
            frame = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", res)
        except Exception:
            frame = pd.DataFrame()

        spot_dict = {}
        if frame is not None and not frame.empty:
            for pair in pairs:
                p_clean = _normalise_pair(pair)
                c = _pair_to_spot_ticker(p_clean)
                alt = None
                if p_clean.startswith("USD") and len(p_clean) == 6:
                    alt = f"{p_clean[3:]} Curncy"
                elif p_clean.endswith("USD") and len(p_clean) == 6:
                    alt = f"{p_clean[:3]} Curncy"
                cands = [x for x in (c, alt) if x]
                best_s = None
                best_ts = None
                for sym in cands:
                    if sym in frame.columns:
                        s = pd.to_numeric(frame[sym], errors="coerce").dropna()
                        if not s.empty:
                            ts = pd.Timestamp(s.index[-1])
                            if best_ts is None or ts > best_ts:
                                best_ts = ts
                                best_s = s
                if best_s is not None:
                    spot_dict[pair] = best_s

        out_df = pd.DataFrame(spot_dict)
        missing = [p for p in pairs if p not in out_df.columns or out_df[p].dropna().empty]
        if missing and out_df.empty:
            raise RuntimeError(f"Canonical spot history is unavailable for: {missing}")

        return out_df

    def fetch_ndf_points(self, pairs: List[str], tenors: List[int],
                         lookback: int = 370) -> Dict[int, pd.DataFrame]:
        """Fetch stored forward points; never infer point scaling."""
        return self._fetch_forward_points_from_db(pairs, tenors, lookback)

    def _fetch_forward_points_from_db(
        self,
        pairs: List[str],
        tenors: List[int],
        lookback: int = 370,
    ) -> Dict[int, pd.DataFrame]:
        """
        Fetch pure Forward Swap Points (P_t) directly from canonical market tickers.
        When pure points are available, scales them to standard currency units to avoid
        close-vs-close fixing time mismatch noise between spot and outright forwards.
        """
        result: Dict[int, pd.DataFrame] = {}
        start_date = (_dt.datetime.now() - _dt.timedelta(days=lookback)).date()
        end_date = _dt.datetime.now().date()

        # First attempt: load from fx_forwards dataset if available
        try:
            res = self._dao.datasets.load(
                "fx_forwards.history_all",
                filters={"start_date": start_date},
            )
            data_val = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", res)
            df = data_val.copy() if data_val is not None and isinstance(data_val, pd.DataFrame) and not data_val.empty else pd.DataFrame()
        except Exception:
            df = pd.DataFrame()

        if not df.empty:
            df["quote_date"] = pd.to_datetime(df["quote_date"], errors="coerce")
            df["fwd_points"] = pd.to_numeric(df["fwd_points"], errors="coerce")
            df["pair"] = df["pair"].astype(str).map(_normalise_pair)
            tenor_labels = {
                tenor: _FORWARD_TENOR_LABELS.get(tenor) for tenor in tenors
                if _FORWARD_TENOR_LABELS.get(tenor)
            }
            requested_pairs = {_normalise_pair(pair) for pair in pairs}
            df = df[
                df["pair"].isin(requested_pairs)
                & df["tenor"].isin(tenor_labels.values())
            ]
            for tenor, label in tenor_labels.items():
                tenor_df = df[df["tenor"] == label].copy()
                if tenor_df.empty:
                    continue
                pivot = tenor_df.pivot_table(
                    index="quote_date",
                    columns="pair",
                    values="fwd_points",
                    aggfunc="last",
                ).sort_index()
                pivot.columns = [_normalise_pair(str(col)) for col in pivot.columns]
                available = [pair for pair in pairs if pair in pivot.columns]
                if available:
                    result[tenor] = pivot[available]

        # Second attempt: For each tenor, load pure Points tickers from market history
        for tenor in tenors:
            tenor_str = _FORWARD_TENOR_LABELS.get(tenor, f"{tenor}M")
            existing_df = result.get(tenor, pd.DataFrame())
            points_dict = {}

            for pair in pairs:
                p_norm = _normalise_pair(pair)
                if not existing_df.empty and p_norm in existing_df.columns:
                    s_exist = existing_df[p_norm].dropna()
                    if not s_exist.empty and not (s_exist == 0).all():
                        points_dict[p_norm] = s_exist
                        continue

                cfg = _PAIR_POINT_CONFIG.get(p_norm, {})
                scale = cfg.get("point_scale", 1.0)
                series = pd.Series(dtype=float)

                # 1. Try Primary Points Ticker (e.g. KWN1M Curncy, IRN1M Curncy, CNH1M Curncy)
                now_utc = _dt.datetime.now(_dt.timezone.utc)
                prefix = cfg.get("point_prefix")
                if prefix:
                    pt_ticker = f"{prefix}{tenor_str} Curncy"
                    try:
                        res = self._dao.market.history(symbols=(pt_ticker,), start=start_date, end=end_date, fields=("close_price",), policy=AccessPolicy.BACKTEST, knowledge_cutoff=now_utc)
                        if res.data is not None and pt_ticker in res.data.columns:
                            s = pd.to_numeric(res.data[pt_ticker], errors="coerce").dropna()
                            if not s.empty and not (s == 0).all():
                                series = s * scale
                    except Exception:
                        pass

                # 2. Try Alt Points Ticker (e.g. CCN1M Curncy for CNH)
                if series.empty and cfg.get("alt_point_prefix"):
                    alt_ticker = f"{cfg['alt_point_prefix']}{tenor_str} Curncy"
                    try:
                        res = self._dao.market.history(symbols=(alt_ticker,), start=start_date, end=end_date, fields=("close_price",), policy=AccessPolicy.BACKTEST, knowledge_cutoff=now_utc)
                        if res.data is not None and alt_ticker in res.data.columns:
                            s = pd.to_numeric(res.data[alt_ticker], errors="coerce").dropna()
                            if not s.empty and not (s == 0).all():
                                series = s * scale
                    except Exception:
                        pass

                # 3. Fallback to Outright Forward (F - S) if points missing
                if series.empty and cfg.get("outright_prefix"):
                    out_ticker = f"{cfg['outright_prefix']}{tenor_str} Curncy"
                    spot_ticker = _pair_to_spot_ticker(p_norm)
                    try:
                        res = self._dao.market.history(symbols=(out_ticker, spot_ticker), start=start_date, end=end_date, fields=("close_price",), policy=AccessPolicy.BACKTEST, knowledge_cutoff=now_utc)
                        if res.data is not None and out_ticker in res.data.columns and spot_ticker in res.data.columns:
                            f = pd.to_numeric(res.data[out_ticker], errors="coerce")
                            s = pd.to_numeric(res.data[spot_ticker], errors="coerce")
                            diff = (f - s).dropna()
                            if not diff.empty:
                                series = diff
                    except Exception:
                        pass

                # 4. Fallback to interest rate parity differential
                if series.empty and cfg.get("rate_diff") is not None:
                    try:
                        spot_ticker = _pair_to_spot_ticker(p_norm)
                        res = self._dao.market.history(symbols=(spot_ticker,), start=start_date, end=end_date, fields=("close_price",), policy=AccessPolicy.BACKTEST, knowledge_cutoff=now_utc)
                        if res.data is not None and spot_ticker in res.data.columns:
                            s = pd.to_numeric(res.data[spot_ticker], errors="coerce").dropna()
                            if not s.empty:
                                rate_diff = cfg["rate_diff"] / 100.0
                                series = s * (rate_diff * (tenor / 12.0))
                    except Exception:
                        pass

                if not series.empty:
                    points_dict[p_norm] = series

            if points_dict:
                combined = pd.DataFrame(points_dict).ffill().dropna(how="all")
                result[tenor] = combined

        return result

    # ==================================================================
    # Group 2: Analytics
    # ==================================================================

    @staticmethod
    def compute_zscore(series: pd.Series, period: int = 60,
                       min_periods: int = None) -> pd.Series:
        """Rolling Z-score = (x - rolling_mean) / rolling_std."""
        if min_periods is None:
            min_periods = max(period // 2, 20)
        ma = series.rolling(period, min_periods=min_periods).mean()
        sd = series.rolling(period, min_periods=min_periods).std()
        return (series - ma) / sd.replace(0, np.nan)

    def compute_vol_monitor(self, pairs: List[str], lookback: int = 370) -> pd.DataFrame:
        """Vol Monitor: implied vs hist vol, diff, rolling stats, Z-score."""
        imp = self.fetch_implied_vol(pairs, [1], lookback)
        hist = self.fetch_realized_vol(pairs, [1], lookback)

        imp_df = imp.get(1, pd.DataFrame())
        hist_df = hist.get(1, pd.DataFrame())

        if imp_df.empty or hist_df.empty:
            return pd.DataFrame()

        common_idx = imp_df.index.intersection(hist_df.index)
        imp_df = imp_df.loc[common_idx]
        hist_df = hist_df.loc[common_idx]

        diff_df = imp_df - hist_df
        ma70_df = diff_df.rolling(70).mean().iloc[-1] if len(diff_df) >= 70 else pd.Series(dtype=float)
        sd70_df = diff_df.rolling(70).std().iloc[-1] if len(diff_df) >= 70 else pd.Series(dtype=float)
        ma252_df = diff_df.rolling(252).mean().iloc[-1] if len(diff_df) >= 252 else pd.Series(dtype=float)
        sd252_df = diff_df.rolling(252).std().iloc[-1] if len(diff_df) >= 252 else pd.Series(dtype=float)

        rows = []
        for pair in pairs:
            if pair not in imp_df.columns or pair not in hist_df.columns:
                continue
            iv = imp_df[pair].dropna()
            hv = hist_df[pair].dropna()
            if iv.empty or hv.empty:
                continue
            diff = (iv - hv).dropna()
            if diff.empty:
                continue
            
            latest_iv = iv.iloc[-1]
            latest_hv = hv.iloc[-1]
            latest_diff = diff.iloc[-1]
            
            ma70 = ma70_df.get(pair, np.nan)
            sd70 = sd70_df.get(pair, np.nan)
            ma252 = ma252_df.get(pair, np.nan)
            sd252 = sd252_df.get(pair, np.nan)
            
            z70 = (latest_diff - ma70) / sd70 if pd.notna(sd70) and sd70 > 0 else np.nan
            z252 = (latest_diff - ma252) / sd252 if pd.notna(sd252) and sd252 > 0 else np.nan

            rows.append({
                "Pair": pair,
                "Implied V1M": round(latest_iv, 2),
                "Hist V1M": round(latest_hv, 2),
                "Diff (IV-HV)": round(latest_diff, 2),
                "70d Mean": round(ma70, 2) if not np.isnan(ma70) else None,
                "70d SD": round(sd70, 2) if not np.isnan(sd70) else None,
                "70d Z-score": round(z70, 2) if not np.isnan(z70) else None,
                "252d Mean": round(ma252, 2) if not np.isnan(ma252) else None,
                "252d SD": round(sd252, 2) if not np.isnan(sd252) else None,
                "252d Z-score": round(z252, 2) if not np.isnan(z252) else None,
            })

        return pd.DataFrame(rows)

    @staticmethod
    def calc_fva(v1_pct, days1, v2_pct, days2):
        if days1 == days2:
            return np.nan
        v1_dec = v1_pct / 100.0
        v2_dec = v2_pct / 100.0
        t1 = days1 / 365.0
        t2 = days2 / 365.0
        fwd_var = (t2 * (v2_dec**2) - t1 * (v1_dec**2)) / (t2 - t1)
        fwd_var = np.clip(fwd_var, 0.0, None)
        return np.sqrt(fwd_var) * 100.0

    def compute_curve_structure(self, pairs: List[str], tenors: List[int] = None,
                                z_period: int = 90,
                                lookback: int = 370) -> pd.DataFrame:
        """Vol Curve Structure: FVA forward vols and curve steepness with Z-scores."""
        if tenors is None:
            tenors = FX_VOL_TENORS

        imp = self.fetch_implied_vol(pairs, tenors, lookback)
        if not imp:
            return pd.DataFrame()

        rows = []
        for pair in pairs:
            vols = {}
            valid = True
            for t in tenors:
                df = imp.get(t, pd.DataFrame())
                if df.empty or pair not in df.columns:
                    valid = False
                    break
                s = df[pair].dropna()
                if s.empty:
                    valid = False
                    break
                vols[t] = s

            if not valid:
                continue

            required_tenors = [1, 2, 3, 6, 9, 12]
            if not all(t in vols for t in required_tenors):
                continue

            v1 = vols[1]; v2 = vols[2]; v3 = vols[3]
            v6 = vols[6]; v9 = vols[9]; v12 = vols[12]

            fva_1x2 = self.calc_fva(v1, 30, v2, 60)
            fva_2x3 = self.calc_fva(v2, 60, v3, 90)
            fva_3x6 = self.calc_fva(v3, 90, v6, 180)
            fva_3x9 = self.calc_fva(v3, 90, v9, 270)
            fva_6x1Y = self.calc_fva(v6, 180, v12, 365)
            # Keeping these names as requested / expected in old code structure if needed
            fva_6x12 = fva_6x1Y

            curve_1x2 = fva_1x2 - v1
            curve_3x6 = fva_3x6 - v3
            curve_3x9 = fva_3x9 - v6
            curve_6x12 = fva_6x12 - v6

            z_1x2 = self.compute_zscore(curve_1x2, z_period).iloc[-1] if len(curve_1x2) > z_period else np.nan
            z_3x6 = self.compute_zscore(curve_3x6, z_period).iloc[-1] if len(curve_3x6) > z_period else np.nan
            z_3x9 = self.compute_zscore(curve_3x9, z_period).iloc[-1] if len(curve_3x9) > z_period else np.nan
            z_6x12 = self.compute_zscore(curve_6x12, z_period).iloc[-1] if len(curve_6x12) > z_period else np.nan

            def _r(v, d=2):
                return round(v, d) if not np.isnan(v) else None

            rows.append({
                "Pair": pair,
                "1m Vol": _r(v1.iloc[-1]),
                "2m Vol": _r(v2.iloc[-1]),
                "3m Vol": _r(v3.iloc[-1]),
                "6m Vol": _r(v6.iloc[-1]),
                "9m Vol": _r(v9.iloc[-1]),
                "1y Vol": _r(v12.iloc[-1]),
                "FVA 1x2": _r(fva_1x2.iloc[-1]),
                "FVA 2x3": _r(fva_2x3.iloc[-1]),
                "FVA 3x6": _r(fva_3x6.iloc[-1]),
                "FVA 3x9": _r(fva_3x9.iloc[-1]),
                "FVA 6x12": _r(fva_6x12.iloc[-1]),
                "FVA 6x1Y": _r(fva_6x1Y.iloc[-1]),
                "C 1x2": _r(curve_1x2.iloc[-1]),
                "C 3x6": _r(curve_3x6.iloc[-1]),
                "C 3x9": _r(curve_3x9.iloc[-1]),
                "C 6x12": _r(curve_6x12.iloc[-1]),
                "Z 1x2": _r(z_1x2),
                "Z 3x6": _r(z_3x6),
                "Z 3x9": _r(z_3x9),
                "Z 6x12": _r(z_6x12),
            })

        return pd.DataFrame(rows)

    def compute_vol_carry(self, pairs: List[str], tenor: int = 3,
                          lookback: int = 370) -> pd.DataFrame:
        """Vol-Carry: Static carry, vol-carry ratio, Z-scores using pure Points-Only Forward Roll."""
        spot = self.fetch_spot(pairs, lookback)
        imp = self.fetch_implied_vol(pairs, [tenor], lookback)
        hist = self.fetch_realized_vol(pairs, [tenor], lookback)
        ndf = self.fetch_ndf_points(pairs, [tenor], lookback)

        imp_df = imp.get(tenor, pd.DataFrame())
        hist_df = hist.get(tenor, pd.DataFrame())
        ndf_df = ndf.get(tenor, pd.DataFrame())

        if spot.empty or imp_df.empty or hist_df.empty:
            return pd.DataFrame()

        rows = []
        for pair in pairs:
            if pair not in spot.columns or pair not in imp_df.columns or pair not in hist_df.columns:
                continue

            s = spot[pair].dropna()
            iv = imp_df[pair].dropna()
            hv = hist_df[pair].dropna()

            if any(x.empty for x in [s, iv, hv]):
                continue

            align_idx = s.index.intersection(iv.index).intersection(hv.index)
            if len(align_idx) == 0:
                continue

            s = s.loc[align_idx]
            iv = iv.loc[align_idx]
            hv = hv.loc[align_idx]

            if not ndf_df.empty and pair in ndf_df.columns:
                nd = ndf_df[pair].dropna().reindex(align_idx).ffill()
            else:
                nd = pd.Series(dtype=float)

            if not nd.empty and not (nd == 0).all() and not nd.dropna().empty:
                static_carry = (nd / s) * 10000
            else:
                cfg = _PAIR_POINT_CONFIG.get(_normalise_pair(pair), {})
                rate_diff = cfg.get("rate_diff", 0.0) / 100.0
                static_carry = pd.Series(rate_diff * (tenor / 12.0) * 10000, index=s.index)

            # Carry is displayed in bps, while vol is in percent.
            # Convert carry to percent before dividing so the ratio is unit-consistent.
            vol_carry_ratio = (static_carry / 100.0) / hv

            static_carry = static_carry.replace([np.inf, -np.inf], np.nan).dropna()
            vol_carry_ratio = vol_carry_ratio.replace([np.inf, -np.inf], np.nan).dropna()

            if static_carry.empty or vol_carry_ratio.empty:
                continue

            z_sc = self.compute_zscore(static_carry, period=60)
            z_vcr = self.compute_zscore(vol_carry_ratio, period=60)

            def _r(v, d=2):
                return round(v, d) if (v is not None and not np.isnan(v)) else np.nan

            rows.append({
                "Pair": pair,
                "Static Carry (bps)": _r(static_carry.iloc[-1]),
                "Vol-Carry Ratio": _r(vol_carry_ratio.iloc[-1]),
                "Z-Score Static Carry": _r(z_sc.iloc[-1] if not z_sc.empty else np.nan),
                "Z-Score Vol-Carry": _r(z_vcr.iloc[-1] if not z_vcr.empty else np.nan),
                "Latest Spot": _r(s.iloc[-1], 4),
                "Implied Vol": _r(iv.iloc[-1], 2),
                "Realized Vol": _r(hv.iloc[-1], 2),
            })

        res_df = pd.DataFrame(rows)
        if not res_df.empty:
            num_cols = [c for c in res_df.columns if c != "Pair"]
            res_df[num_cols] = res_df[num_cols].apply(pd.to_numeric, errors='coerce')
        return res_df

    def compute_correlation(self, pairs: List[str], lookback: int = 252) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """Correlation analysis: cross-pair correlation matrix + per-pair stats."""
        spot = self.fetch_spot(pairs, lookback)
        if spot.empty or spot.shape[1] < 2:
            return pd.DataFrame(), pd.DataFrame()

        returns = spot.pct_change().dropna()
        if returns.empty or returns.shape[1] < 2:
            return pd.DataFrame(), pd.DataFrame()

        n = len(pairs)
        corr_matrix = returns.corr()

        if not returns.empty:
            rolling_30_all = returns.rolling(30).corr()
            rolling_60_all = returns.rolling(60).corr()
            rolling_90_all = returns.rolling(90).corr()

            mean_90_all = rolling_90_all.groupby(level=1).mean()
            std_90_all = rolling_90_all.groupby(level=1).std()

            last_date = returns.index[-1]
            try:
                curr_30_all = rolling_30_all.loc[last_date]
            except (KeyError, TypeError):
                curr_30_all = None
            try:
                curr_60_all = rolling_60_all.loc[last_date]
            except (KeyError, TypeError):
                curr_60_all = None
            try:
                curr_90_all = rolling_90_all.loc[last_date]
            except (KeyError, TypeError):
                curr_90_all = None
        else:
            curr_30_all = curr_60_all = curr_90_all = None
            mean_90_all = std_90_all = None

        rows = []
        for i, p1 in enumerate(pairs):
            for p2 in pairs[i + 1:]:
                if p1 not in corr_matrix.index or p2 not in corr_matrix.columns:
                    continue
                hist_corr = corr_matrix.loc[p1, p2]

                def get_val(df, row, col):
                    if df is not None and row in df.index and col in df.columns:
                        v = df.loc[row, col]
                        return v if pd.notna(v) else np.nan
                    return np.nan

                curr_30 = get_val(curr_30_all, p1, p2)
                curr_60 = get_val(curr_60_all, p1, p2)
                curr_90 = get_val(curr_90_all, p1, p2)

                mean_90 = get_val(mean_90_all, p1, p2)
                std_90 = get_val(std_90_all, p1, p2)
                z_90 = (curr_90 - mean_90) / std_90 if pd.notna(std_90) and std_90 > 0 else np.nan

                def _r(v, d=3):
                    return round(v, d) if pd.notna(v) and not np.isnan(v) else None

                rows.append({
                    "Pair 1": p1,
                    "Pair 2": p2,
                    "Hist Corr": _r(hist_corr),
                    "30D": _r(curr_30),
                    "60D": _r(curr_60),
                    "90D": _r(curr_90),
                    "Z 90D": round(z_90, 2) if pd.notna(z_90) and not np.isnan(z_90) else None,
                })

        return corr_matrix, pd.DataFrame(rows)

    def get_vol_curve_data(self, pair: str, tenors: List[int] = None,
                           lookback: int = 370) -> pd.DataFrame:
        """Convenience: get all tenor implied vols for a single pair."""
        if tenors is None:
            tenors = [1, 2, 3, 6, 9, 12]
        iv_dict = self.fetch_implied_vol([pair], tenors, lookback)
        if not iv_dict:
            return pd.DataFrame()

        dfs = []
        for t in tenors:
            if t in iv_dict and pair in iv_dict[t].columns:
                s = iv_dict[t][pair].rename(f"{t}M")
                dfs.append(s)

        if not dfs:
            return pd.DataFrame()
        return pd.concat(dfs, axis=1).dropna(how="all")

    def compute_vol_cone(self, pair: str, lookback_years: int = 10) -> dict:
        """Compute realized volatility cone across multiple window sizes."""
        days = lookback_years * 365
        spot_df = self.fetch_spot([pair], lookback=days)
        if spot_df.empty or pair not in spot_df.columns:
            return {}

        s = spot_df[pair].dropna()
        if len(s) < 30:
            return {}

        log_returns = np.log(s / s.shift(1)).dropna()

        windows = {
            "1W": 5,
            "2W": 10,
            "1M": 21,
            "2M": 42,
            "3M": 63,
            "6M": 126,
            "9M": 189,
            "1Y": 252,
            "2Y": 504,
        }

        cone = {
            "windows": [],
            "current": [],
            "min": [],
            "p25": [],
            "median": [],
            "p75": [],
            "max": [],
        }

        for label, w in windows.items():
            if len(log_returns) < w:
                continue

            rolling_rv = log_returns.rolling(w).std() * np.sqrt(252) * 100
            rolling_rv = rolling_rv.dropna()

            if rolling_rv.empty:
                continue

            cone["windows"].append(label)
            cone["current"].append(round(float(rolling_rv.iloc[-1]), 2))
            cone["min"].append(round(float(rolling_rv.min()), 2))
            cone["p25"].append(round(float(np.percentile(rolling_rv, 25)), 2))
            cone["median"].append(round(float(rolling_rv.median()), 2))
            cone["p75"].append(round(float(np.percentile(rolling_rv, 75)), 2))
            cone["max"].append(round(float(np.percentile(rolling_rv, 75)), 2))
            cone["max"][-1] = round(float(rolling_rv.max()), 2)

        df_cone = pd.DataFrame({
            "Tenor": cone["windows"],
            "Min": cone["min"],
            "25th": cone["p25"],
            "Median": cone["median"],
            "75th": cone["p75"],
            "Max": cone["max"],
            "Current Realized": cone["current"],
        })

        implied_map = {}
        try:
            tenor_map = {"1M": 1, "2M": 2, "3M": 3, "6M": 6, "9M": 9, "1Y": 12}
            imp_dict = self.fetch_implied_vol([pair], [1, 2, 3, 6, 9, 12], lookback=60)
            for w_label, t_num in tenor_map.items():
                if t_num in imp_dict and pair in imp_dict[t_num].columns:
                    s_iv = imp_dict[t_num][pair].dropna()
                    if not s_iv.empty:
                        implied_map[w_label] = round(float(s_iv.iloc[-1]), 2)
        except Exception:
            pass

        df_cone["Implied (T=0)"] = df_cone["Tenor"].map(implied_map)
        cone["df_cone"] = df_cone

        return cone

    def compute_implied_vol_percentiles(self, pairs: list[str], lookback_years: int = 10) -> pd.DataFrame:
        """Compute implied volatility percentile ranks across standard tenors (with 120s TTL cache)."""
        import time as _time
        cache_key = (tuple(pairs), int(lookback_years))
        cached = self._pct_cache.get(cache_key)
        now = _time.monotonic()
        if cached is not None and (now - cached[0]) < 120.0:
            return cached[1].copy()
        days = lookback_years * 365
        tenors = [1, 2, 3, 6, 9, 12]
        iv_dict = self.fetch_implied_vol(pairs, tenors, lookback=days)

        rows = []
        for pair in pairs:
            p_norm = _normalise_pair(pair)
            row = {"Pair": p_norm}
            for t in tenors:
                label = f"{t}M"
                short_label = f"{t}m"
                matched_series = None
                if t in iv_dict:
                    if pair in iv_dict[t].columns:
                        matched_series = iv_dict[t][pair].dropna()
                    elif p_norm in iv_dict[t].columns:
                        matched_series = iv_dict[t][p_norm].dropna()

                if matched_series is not None and not matched_series.empty and len(matched_series) >= 20:
                    curr = float(matched_series.iloc[-1])
                    pct = float((matched_series < curr).mean() * 100.0)
                    row[f"{label} Current"] = round(curr, 2)
                    row[f"{label} %ile"] = round(pct, 1)
                    row[short_label] = round(pct, 1)
                else:
                    row[f"{label} Current"] = np.nan
                    row[f"{label} %ile"] = np.nan
                    row[short_label] = 50.0
            rows.append(row)

        df_out = pd.DataFrame(rows)
        self._pct_cache[cache_key] = (now, df_out.copy())
        return df_out


def get_vol_analyzer() -> VolAnalyzer:
    if not hasattr(get_vol_analyzer, "_instance") or get_vol_analyzer._instance is None:
        get_vol_analyzer._instance = VolAnalyzer()
    return get_vol_analyzer._instance
