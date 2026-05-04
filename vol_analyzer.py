# -*- coding: utf-8 -*-
"""
VolAnalyzer — FX Volatility Analytics Engine
Vol Monitor, Curve Structure, Vol-Carry & Correlation analysis.
Uses api_bloomberg singleton for all data.
"""

from __future__ import annotations

import sys
sys.path.insert(0, 'U:/PythonN')

import pandas as pd
import numpy as np
import json
import datetime as _dt
from typing import Dict, List, Optional, Tuple

import api_bloomberg as bw

UNIVERSE_FILE = r"U:\pythonN\json\universes.json"

FX_VOL_TENORS = [1, 2, 3, 6, 9, 12]

CROSS_CCY = {"EUR", "GBP", "AUD", "NZD"}
COMMODITY_CCY = {"XAU", "XAG"}


def _ticker_to_pair(ticker: str) -> Optional[str]:
    """Convert a Bloomberg spot ticker to an FX pair name.
    'EUR Curncy' -> 'EURUSD', 'CNH Curncy' -> 'USDCNH', 'XAU Curncy' -> 'XAUUSD'
    """
    parts = ticker.strip().split()
    if not parts or len(parts) < 2 or parts[1] != "Curncy":
        return None
    ccy = parts[0].upper()
    if ccy in CROSS_CCY:
        return f"{ccy}USD"
    if ccy in COMMODITY_CCY:
        return f"{ccy}USD"
    return f"USD{ccy}"


def _pair_to_vol_ticker(pair: str, tenor: int) -> str:
    """e.g. ('USDCNH', 1) -> 'USDCNHV1M Curncy'"""
    if tenor == 12:
        return f"{pair}V1Y Curncy"
    return f"{pair}V{tenor}M Curncy"


def _pair_to_hist_ticker(pair: str, tenor: int) -> str:
    """e.g. ('USDCNH', 1) -> 'USDCNHH1M Curncy'"""
    if tenor == 12:
        return f"{pair}H1Y Curncy"
    return f"{pair}H{tenor}M Curncy"


def _pair_to_ndf_ticker(pair: str, tenor: int) -> str:
    """e.g. ('USDCNH', 1) -> 'CNH1M Curncy'"""
    ccy = pair[3:] if pair.startswith("USD") else pair[:3]
    return f"{ccy}{tenor}M Curncy"


def _pair_to_spot_ticker(pair: str) -> str:
    """e.g. 'USDCNH' -> 'CNH Curncy', 'EURUSD' -> 'EUR Curncy'"""
    if pair in ("XAUUSD", "XAGUSD"):
        return f"{pair[:3]} Curncy"
    if pair.startswith("USD"):
        return f"{pair[3:]} Curncy"
    return f"{pair[:3]} Curncy"


def load_fx_pairs_from_universes(uni_names: List[str] = None) -> List[str]:
    """Load FX pairs from universes.json, filtered by universe name(s)."""
    try:
        with open(UNIVERSE_FILE, "r") as f:
            data = json.load(f)
    except Exception:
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
    try:
        with open(UNIVERSE_FILE, "r") as f:
            data = json.load(f)
    except Exception:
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

    def fetch_implied_vol(self, pairs: List[str], tenors: List[int],
                          lookback: int = 370) -> Dict[int, pd.DataFrame]:
        """Fetch implied vol for each tenor. Returns {tenor: df}."""
        result = {}
        for tenor in tenors:
            tikers = [_pair_to_vol_ticker(p, tenor) for p in pairs]
            df = bw.bdh(tikers, ["PX_LAST"],
                        _dt.datetime.now() - _dt.timedelta(days=lookback),
                        _dt.datetime.now())
            if df is not None and not df.empty:
                returned = [t for t in tikers if t in df.columns]
                valid_pairs = [pairs[tikers.index(t)] for t in returned]
                df = df[returned]
                df.columns = valid_pairs
                result[tenor] = df
        return result

    def fetch_realized_vol(self, pairs: List[str], tenors: List[int],
                           lookback: int = 370) -> Dict[int, pd.DataFrame]:
        """Fetch realized/historical vol for each tenor."""
        result = {}
        for tenor in tenors:
            tikers = [_pair_to_hist_ticker(p, tenor) for p in pairs]
            df = bw.bdh(tikers, ["PX_LAST"],
                        _dt.datetime.now() - _dt.timedelta(days=lookback),
                        _dt.datetime.now())
            if df is not None and not df.empty:
                returned = [t for t in tikers if t in df.columns]
                valid_pairs = [pairs[tikers.index(t)] for t in returned]
                df = df[returned]
                df.columns = valid_pairs
                result[tenor] = df
        return result

    def fetch_spot(self, pairs: List[str], lookback: int = 370) -> pd.DataFrame:
        """Fetch spot prices for pairs."""
        tikers = [_pair_to_spot_ticker(p) for p in pairs]
        df = bw.bdh(tikers, ["PX_LAST"],
                    _dt.datetime.now() - _dt.timedelta(days=lookback),
                    _dt.datetime.now())
        if df is not None and not df.empty:
            df.columns = pairs
        return df

    def fetch_ndf_points(self, pairs: List[str], tenors: List[int],
                         lookback: int = 370) -> Dict[int, pd.DataFrame]:
        """Fetch NDF forward points for each tenor, properly scaled via FWD_SCALE."""
        # Get FWD_SCALE for all pairs
        spot_tickers = [_pair_to_spot_ticker(p) for p in pairs]
        try:
            scale_df = bw.bdp(spot_tickers, "FWD_SCALE")
            scaling = {}
            if scale_df is not None and "value" in scale_df.columns:
                for idx in scale_df.index:
                    scaling[idx.split()[0].upper()] = 10 ** float(scale_df.loc[idx, "value"])
            elif scale_df is not None and len(scale_df.columns) == 1:
                col = scale_df.columns[0]
                for idx in scale_df.index:
                    scaling[idx.split()[0].upper()] = 10 ** float(scale_df.loc[idx, col])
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
                    ccy = pair[3:] if pair.startswith("USD") else pair[:3]
                    s = scaling.get(ccy, 1.0)
                    if s != 1.0 and pair in df.columns:
                        df[pair] = df[pair] / s
                result[tenor] = df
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
            ma70 = diff.rolling(70).mean().iloc[-1] if len(diff) >= 70 else np.nan
            sd70 = diff.rolling(70).std().iloc[-1] if len(diff) >= 70 else np.nan
            ma252 = diff.rolling(252).mean().iloc[-1] if len(diff) >= 252 else np.nan
            sd252 = diff.rolling(252).std().iloc[-1] if len(diff) >= 252 else np.nan
            z70 = (latest_diff - ma70) / sd70 if sd70 and sd70 > 0 else np.nan
            z252 = (latest_diff - ma252) / sd252 if sd252 and sd252 > 0 else np.nan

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

            fva_1x2 = np.sqrt((2 * v2 ** 2 - 1 * v1 ** 2) / 1)
            fva_3x6 = np.sqrt((6 * v6 ** 2 - 3 * v3 ** 2) / 3)
            fva_3x9 = np.sqrt((9 * v9 ** 2 - 3 * v3 ** 2) / 6)
            fva_6x12 = np.sqrt((12 * v12 ** 2 - 6 * v6 ** 2) / 6)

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
                "FVA 3x6": _r(fva_3x6.iloc[-1]),
                "FVA 3x9": _r(fva_3x9.iloc[-1]),
                "FVA 6x12": _r(fva_6x12.iloc[-1]),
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

        if spot.empty or imp_df.empty or hist_df.empty or ndf_df.empty:
            return pd.DataFrame()

        rows = []
        for pair in pairs:
            if pair not in spot.columns or pair not in imp_df.columns:
                continue
            if pair not in hist_df.columns or pair not in ndf_df.columns:
                continue

            s = spot[pair].dropna()
            iv = imp_df[pair].dropna()
            hv = hist_df[pair].dropna()
            nd = ndf_df[pair].dropna()

            if any(x.empty for x in [s, iv, hv, nd]):
                continue

            align_idx = s.index.intersection(iv.index).intersection(hv.index).intersection(nd.index)
            if len(align_idx) < 10:
                continue

            s = s.loc[align_idx]; iv = iv.loc[align_idx]
            hv = hv.loc[align_idx]; nd = nd.loc[align_idx]

            static_carry = nd.abs() / s * 100 - 0.114 * np.sqrt(tenor) * iv
            vol_carry_ratio = (static_carry * 12 / tenor) / hv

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

    def compute_correlation(self, pairs: List[str], lookback: int = 252) -> pd.DataFrame:
        """Correlation analysis: cross-pair correlation matrix + per-pair stats."""
        spot = self.fetch_spot(pairs, lookback)
        if spot.empty or spot.shape[1] < 2:
            return pd.DataFrame()

        returns = spot.pct_change().dropna()
        if returns.empty or returns.shape[1] < 2:
            return pd.DataFrame()

        n = len(pairs)
        corr_matrix = returns.corr()

        rows = []
        for i, p1 in enumerate(pairs):
            for p2 in pairs[i + 1:]:
                if p1 not in corr_matrix.index or p2 not in corr_matrix.columns:
                    continue
                hist_corr = corr_matrix.loc[p1, p2]

                rolling_30 = returns[p1].rolling(30).corr(returns[p2])
                rolling_60 = returns[p1].rolling(60).corr(returns[p2])
                rolling_90 = returns[p1].rolling(90).corr(returns[p2])

                curr_30 = rolling_30.iloc[-1] if not rolling_30.empty else np.nan
                curr_60 = rolling_60.iloc[-1] if not rolling_60.empty else np.nan
                curr_90 = rolling_90.iloc[-1] if not rolling_90.empty else np.nan

                mean_90 = rolling_90.mean() if not rolling_90.empty else np.nan
                std_90 = rolling_90.std() if not rolling_90.empty else np.nan
                z_90 = (curr_90 - mean_90) / std_90 if std_90 and std_90 > 0 else np.nan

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


def get_vol_analyzer() -> VolAnalyzer:
    """Get singleton VolAnalyzer instance."""
    if not hasattr(get_vol_analyzer, '_instance'):
        get_vol_analyzer._instance = VolAnalyzer()
    return get_vol_analyzer._instance
