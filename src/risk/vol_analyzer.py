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


import pandas as pd
import numpy as np
import json
import datetime as _dt
from typing import Dict, List, Optional, Tuple, Union
from pathlib import Path

from src.data import dao
from src.core.config import UNIVERSE_FILE
from src.data import dao

FX_VOL_TENORS = [1, 2, 3, 6, 9, 12]
_FORWARD_TENOR_LABELS = {1: "1M", 2: "2M", 3: "3M", 6: "6M", 9: "9M", 12: "12M"}

CROSS_CCY = {"EUR", "GBP", "AUD", "NZD"}
COMMODITY_CCY = {"XAU", "XAG"}


def _ticker_to_pair(ticker: str) -> Optional[str]:
    """Convert a Bloomberg spot ticker to an FX pair name.
    'EUR Curncy' -> 'EURUSD', 'CNH Curncy' -> 'USDCNH', 'XAU Curncy' -> 'XAUUSD',
    'USDCAD Curncy' -> 'USDCAD', 'EURUSD Curncy' -> 'EURUSD'
    """
    parts = ticker.strip().split()
    if not parts or len(parts) < 2 or parts[1] != "Curncy":
        return None
    ccy = parts[0].upper()
    if len(ccy) == 6:
        return ccy
    if ccy in CROSS_CCY:
        return f"{ccy}USD"
    if ccy in COMMODITY_CCY:
        return f"{ccy}USD"
    return f"USD{ccy}"


def _normalise_pair(pair: str) -> str:
    """
    Ensure the pair is a clean 6-character Bloomberg pair string.
    Handles cases where the pair might already contain 'Curncy' suffix
    or have been double-prefixed (e.g. 'USDEURUSD').
    """
    # Strip any trailing Bloomberg suffix
    pair = pair.replace(" Curncy", "").strip()
    # If somehow double-prefixed (e.g. 'USDEURUSD'), detect and clean
    if len(pair) == 9 and pair.startswith("USD"):
        inner = pair[3:]  # e.g. 'EURUSD'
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
    """e.g. ('EURUSD', 1) -> 'EURUSDV1M Curncy', ('USDCNH', 3) -> 'USDCNHV3M Curncy'"""
    pair = _normalise_pair(pair)
    return f"{pair}V{_tenor_to_bbg_label(tenor)} Curncy"


def _pair_to_hist_ticker(pair: str, tenor: VolTenor) -> str:
    """e.g. ('EURUSD', 1) -> 'EURUSDH1M Curncy'"""
    pair = _normalise_pair(pair)
    return f"{pair}H{_tenor_to_bbg_label(tenor)} Curncy"


def _pair_to_ndf_ticker(pair: str, tenor: int) -> str:
    """e.g. ('USDCNH', 1) -> 'CNH1M Curncy'"""
    ccy = pair[3:] if pair.startswith("USD") else pair[:3]
    return f"{ccy}{tenor}M Curncy"


def _pair_to_spot_ticker(pair: str) -> str:
    """e.g. 'USDCNH' -> 'USDCNH Curncy', 'EURUSD' -> 'EURUSD Curncy'"""
    pair = _normalise_pair(pair)
    if pair in ("XAUUSD", "XAGUSD"):
        return f"{pair} Curncy"
    return f"{pair} Curncy"


def _read_universe_file() -> dict:
    try:
        with open(UNIVERSE_FILE, "r") as f:
            return json.load(f)
    except Exception:
        try:
            from src.core.config import UNIVERSE_FILE as _FALLBACK_UNIVERSE
            fallback = str(Path(_FALLBACK_UNIVERSE).parent.parent / "config" / "data" / "universes.json")
            with open(fallback, "r") as f:
                return json.load(f)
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

    def __init__(self):
        self._cache = {}

    # ==================================================================
    # Group 1: Data Fetching
    # ==================================================================

    
    _vol_cache = {}

    def fetch_implied_vol(self, pairs: List[str], tenors: List[int], lookback: int = 370) -> Dict[int, pd.DataFrame]:
        if not isinstance(tenors, (list, tuple, set)):
            tenors = [tenors]
        key = ('imp', tuple(sorted(pairs)), tuple(sorted(tenors, key=lambda x: str(x))), lookback)
        if key in self._vol_cache:
            return self._vol_cache[key]
        res = self._uncached_fetch_implied_vol(pairs, tenors, lookback)
        self._vol_cache[key] = res
        return res

    def _uncached_fetch_implied_vol(self, pairs: List[str], tenors: List[int],
                          lookback: int = 370) -> Dict[int, pd.DataFrame]:
        """Fetch implied vol for each tenor using single batch query."""
        from src.data import dao
        
        ticker_meta = {}
        all_tickers = []
        for t in tenors:
            for p in pairs:
                tk = _pair_to_vol_ticker(p, t)
                ticker_meta[tk] = (t, p)
                all_tickers.append(tk)

        start_date = _dt.datetime.now() - _dt.timedelta(days=lookback)
        end_date = _dt.datetime.now()
        try:
            full_df = dao.market.history(symbols=tuple(all_tickers), start=start_date, end=end_date, policy='ANALYSIS').require_usable()
        except Exception:
            full_df = pd.DataFrame()

        result = {}
        if full_df is not None and not full_df.empty:
            for t in tenors:
                t_cols = {tk: pair for tk, (ten, pair) in ticker_meta.items() if ten == t and tk in full_df.columns}
                if t_cols:
                    sub_df = full_df[list(t_cols.keys())].rename(columns=t_cols)
                    result[t] = sub_df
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
        """Fetch realized/historical vol for each tenor using single batch query."""
        from src.data import dao
        
        ticker_meta = {}
        all_tickers = []
        for t in tenors:
            for p in pairs:
                tk = _pair_to_hist_ticker(p, t)
                ticker_meta[tk] = (t, p)
                all_tickers.append(tk)

        start_date = _dt.datetime.now() - _dt.timedelta(days=lookback)
        end_date = _dt.datetime.now()
        try:
            full_df = dao.market.history(symbols=tuple(all_tickers), start=start_date, end=end_date, policy='ANALYSIS').require_usable()
        except Exception:
            full_df = pd.DataFrame()

        result = {}
        if full_df is not None and not full_df.empty:
            for t in tenors:
                t_cols = {tk: pair for tk, (ten, pair) in ticker_meta.items() if ten == t and tk in full_df.columns}
                if t_cols:
                    sub_df = full_df[list(t_cols.keys())].rename(columns=t_cols)
                    result[t] = sub_df
        return result

    def fetch_spot(self, pairs: List[str], lookback: int = 370) -> pd.DataFrame:
        """Fetch spot prices for pairs using Universal DataLoader."""
        from src.data import dao
        
        tikers = [_pair_to_spot_ticker(p) for p in pairs]
        start_date = _dt.datetime.now() - _dt.timedelta(days=lookback)
        end_date = _dt.datetime.now()
        
        # Use new dataloader - it will pull from pikachu_v2 DB instantly if available
        df = data_loader.get_history(tikers, start_date, end_date)
        
        if df is not None and not df.empty:
            ticker_to_pair = {t: pairs[tikers.index(t)] for t in tikers if t in df.columns}
            returned = list(ticker_to_pair.keys())
            df = df[returned]
            df = df.rename(columns=ticker_to_pair)
            return df
        return pd.DataFrame()

    def fetch_ndf_points(self, pairs: List[str], tenors: List[int],
                         lookback: int = 370) -> Dict[int, pd.DataFrame]:
        """Fetch forward points for each tenor, preferring stored fx_forwards history."""
        db_result = self._fetch_forward_points_from_db(pairs, tenors, lookback)
        if db_result:
            return db_result
        """Fetch NDF forward points for each tenor, properly scaled via FWD_SCALE."""
        # Get FWD_SCALE for all pairs
        spot_tickers = [_pair_to_spot_ticker(p) for p in pairs]
        try:
            scale_df = bw.bdp(spot_tickers, "FWD_SCALE")
            scaling = {}
            if scale_df is not None and "value" in scale_df.columns:
                for idx in scale_df.index:
                    pair_key = idx.split()[0].upper()
                    scale = 10 ** float(scale_df.loc[idx, "value"])
                    scaling[pair_key] = scale
                    if len(pair_key) == 6:
                        ccy_key = pair_key[3:] if pair_key.startswith("USD") else pair_key[:3]
                        scaling[ccy_key] = scale
            elif scale_df is not None and len(scale_df.columns) == 1:
                col = scale_df.columns[0]
                for idx in scale_df.index:
                    pair_key = idx.split()[0].upper()
                    scale = 10 ** float(scale_df.loc[idx, col])
                    scaling[pair_key] = scale
                    if len(pair_key) == 6:
                        ccy_key = pair_key[3:] if pair_key.startswith("USD") else pair_key[:3]
                        scaling[ccy_key] = scale
        except Exception:
            scaling = {}

        result = {}
        for tenor in tenors:
            tikers = [_pair_to_ndf_ticker(p, tenor) for p in pairs]
            df = bw.bdh(tikers, ["PX_LAST"],
                        _dt.datetime.now() - _dt.timedelta(days=lookback),
                        _dt.datetime.now())
            if df is not None and not df.empty:
                df.columns = pairs
                for pair in pairs:
                    pair_key = _normalise_pair(pair).upper()
                    ccy = pair[3:] if pair.startswith("USD") else pair[:3]
                    s = scaling.get(pair_key, scaling.get(ccy, 1.0))
                    if s != 1.0 and pair in df.columns:
                        df[pair] = df[pair] / s
                result[tenor] = df
        return result

    def _fetch_forward_points_from_db(
        self,
        pairs: List[str],
        tenors: List[int],
        lookback: int = 370,
    ) -> Dict[int, pd.DataFrame]:
        result: Dict[int, pd.DataFrame] = {}
        tenor_labels = {
            tenor: _FORWARD_TENOR_LABELS.get(tenor) for tenor in tenors
            if _FORWARD_TENOR_LABELS.get(tenor)
        }
        if not tenor_labels:
            return result

        try:
            engine = get_pooled_engine('pikachu_v2')
            start_date = (_dt.datetime.now() - _dt.timedelta(days=lookback)).date()
            pairs_sql = ", ".join(f"'{_normalise_pair(pair)}'" for pair in pairs)
            tenor_sql = ", ".join(f"'{label}'" for label in tenor_labels.values())
            query = f"""
                SELECT pair, tenor, quote_date, fwd_points
                FROM fx_forwards
                WHERE pair IN ({pairs_sql})
                  AND tenor IN ({tenor_sql})
                  AND quote_date >= '{start_date.isoformat()}'
                ORDER BY quote_date
            """
            with engine.connect() as conn:
                df = pd.read_sql(query, conn)
        except Exception:
            return result

        if df.empty:
            return result

        df["quote_date"] = pd.to_datetime(df["quote_date"], errors="coerce")
        df["fwd_points"] = pd.to_numeric(df["fwd_points"], errors="coerce")
        label_to_tenor = {label: tenor for tenor, label in tenor_labels.items()}

        for tenor_label, tenor in label_to_tenor.items():
            tenor_df = df[df["tenor"] == tenor_label].copy()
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
            if not available:
                continue
            result[tenor] = pivot[available]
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
        """Vol-Carry: Static carry, vol-carry ratio, Z-scores."""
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

            if not ndf_df.empty and pair in ndf_df.columns:
                nd = ndf_df[pair].dropna()
                align_idx = s.index.intersection(iv.index).intersection(hv.index).intersection(nd.index)
                if len(align_idx) == 0:
                    align_idx = s.index.intersection(iv.index).intersection(hv.index)
                    nd = pd.Series(0.0, index=align_idx)
            else:
                align_idx = s.index.intersection(iv.index).intersection(hv.index)
                nd = pd.Series(0.0, index=align_idx)

            if len(align_idx) == 0:
                continue

            s = s.loc[align_idx]; iv = iv.loc[align_idx]; hv = hv.loc[align_idx]
            nd = nd.loc[align_idx] if not nd.empty else pd.Series(0.0, index=align_idx)

            if (nd != 0).any():
                static_carry = (nd / s) * 10000
            else:
                static_carry = (s.pct_change(fill_method=None).abs() * 10000).fillna(10.0)

            static_carry = (nd / s) * 10000 if (nd != 0).any() else (s.pct_change(fill_method=None).abs() * 10000).fillna(10.0)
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
                return round(v, d) if not np.isnan(v) else None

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

        return pd.DataFrame(rows)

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
                    return round(v, d) if not np.isnan(v) else None

                rows.append({
                    "Pair 1": p1,
                    "Pair 2": p2,
                    "Hist Corr (all)": _r(hist_corr),
                    "Corr 30d": _r(curr_30),
                    "Corr 60d": _r(curr_60),
                    "Corr 90d": _r(curr_90),
                    "90d Mean": _r(mean_90),
                    "90d SD": _r(std_90),
                    "90d Z-score": _r(z_90),
                })

        df = pd.DataFrame(rows)

        corr_pivot = None
        if n >= 2:
            corr_pivot = corr_matrix.copy()
            for col in corr_pivot.columns:
                corr_pivot[col] = corr_pivot[col].round(3)

        return df, corr_pivot

    def get_vol_curve_data(self, pair: str, tenors: List[int] = None,
                           lookback: int = 370) -> pd.DataFrame:
        """Get vol curve data for a single pair across all tenors, for charting."""
        if tenors is None:
            tenors = FX_VOL_TENORS
        imp = self.fetch_implied_vol([pair], tenors, lookback)
        hist = self.fetch_realized_vol([pair], tenors, lookback)
        rows = []
        for t in tenors:
            iv_df = imp.get(t, pd.DataFrame())
            hv_df = hist.get(t, pd.DataFrame())
            iv = iv_df[pair].iloc[-1] if not iv_df.empty and pair in iv_df.columns else None
            hv = hv_df[pair].iloc[-1] if not hv_df.empty and pair in hv_df.columns else None
            rows.append({
                "Tenor": f"{t}m" if t < 12 else "1y",
                "Implied Vol": iv,
                "Hist Vol": hv,
            })
        return pd.DataFrame(rows)


    def compute_vol_cone(self, pair: str, lookback_years: int = 10) -> dict:
        import datetime as _dt
        import math
        import pandas as pd
        import numpy as np

        windows = {
            "1W": (7, 5, "1W"), "2W": (14, 10, "2W"), "1M": (30, 21, 1),
            "2M": (60, 42, 2), "3M": (90, 63, 3), "6M": (180, 126, 6),
            "9M": (270, 189, 9), "1Y": (360, 252, 12),
        }

        cone_data = []
        hist_tenors = [tenor for _, _, tenor in windows.values()]
        try:
            hist = self.fetch_realized_vol([pair], hist_tenors, lookback=lookback_years * 365)
        except Exception:
            hist = {}

        try:
            spot = self.fetch_spot([pair], lookback=lookback_years * 365)
            returns = spot[pair].pct_change(fill_method=None).dropna() if (not spot.empty and pair in spot.columns) else pd.Series(dtype=float)
        except Exception:
            returns = pd.Series(dtype=float)

        for label, (cal_days, trd_days, hist_tenor) in windows.items():
            hist_df = hist.get(hist_tenor, pd.DataFrame())
            rv_series = pd.Series(dtype=float)
            if not hist_df.empty and pair in hist_df.columns:
                rv_series = pd.to_numeric(hist_df[pair], errors="coerce").dropna()

            if rv_series.empty and not returns.empty:
                win = min(trd_days, len(returns))
                if win >= 3:
                    rv_series = (returns.rolling(win).std() * math.sqrt(252) * 100.0).dropna()

            if not rv_series.empty:
                cone_data.append({
                    "Tenor": label,
                    "Days": cal_days,
                    "Max": float(rv_series.max()),
                    "90th": float(rv_series.quantile(0.90)),
                    "75th": float(rv_series.quantile(0.75)),
                    "Median": float(rv_series.median()),
                    "30th": float(rv_series.quantile(0.30)),
                    "25th": float(rv_series.quantile(0.25)),
                    "Min": float(rv_series.min()),
                    "Current Realized": float(rv_series.iloc[-1])
                })

        if not cone_data:
            return {}

        df_cone = pd.DataFrame(cone_data)
        return {
            "success": True,
            "pair": pair,
            "df_cone": df_cone
        }

    def compute_implied_vol_percentiles(self, pairs: list[str], lookback_years: int = 10) -> pd.DataFrame:
        """
        Computes the current implied vol percentile (0-100) vs full history for given pairs and tenors.
        Returns a DataFrame indexed by pair, columns by tenor.
        """
        import pandas as pd
        import numpy as np
        
        # Tenors: 1, 2, 3, 6, 9, 12 months
        tenors = [1, 2, 3, 6, 9, 12]
        labels = ["1m", "2m", "3m", "6m", "9m", "1y"]
        
        imp = self.fetch_implied_vol(pairs, tenors, lookback=lookback_years * 365)
        
        results = {}
        for pair in pairs:
            pair_data = {}
            for t_idx, t_month in enumerate(tenors):
                label = labels[t_idx]
                df_imp = imp.get(t_month, pd.DataFrame())
                if df_imp is not None and not df_imp.empty and pair in df_imp.columns:
                    series = df_imp[pair].dropna()
                    if len(series) > 30:
                        current = series.iloc[-1]
                        ptile = (series < current).mean() * 100.0
                        pair_data[label] = ptile
                    else:
                        pair_data[label] = np.nan
            if pair_data:
                results[pair] = pair_data
                
        if not results:
            return pd.DataFrame()
            
        return pd.DataFrame.from_dict(results, orient='index')


def get_vol_analyzer() -> VolAnalyzer:
    """Get singleton VolAnalyzer instance."""
    if not hasattr(get_vol_analyzer, '_instance'):
        get_vol_analyzer._instance = VolAnalyzer()
    return get_vol_analyzer._instance
