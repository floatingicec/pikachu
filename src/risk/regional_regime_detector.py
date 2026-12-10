"""
Regional Market Regime & ETF Style Rotation Engine (Real Database Data)
Calculates country-specific market regimes (USA, China, Korea), ETF sector rotations,
and style factor shifts directly from database prices (pikachu_v2 daily_prices).
"""

import logging
import numpy as np
import pandas as pd
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

from src.data import dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)

# Regional Assets Setup
REGIONAL_UNIVERSES: Dict[str, Dict[str, Any]] = {
    "USA": {
        "symbols": ["SPX Index", "RTY Index", "TLT US Equity", "HYG US Equity", "VIX Index", "MOVE Index", "DXY Curncy"],
        "invert": ["VIX Index", "MOVE Index", "DXY Curncy"]
    },
    "China": {
        "symbols": ["510300 CH Equity", "510050 CH Equity", "513000 CH Equity", "513180 CH Equity", "USDCNH Curncy"],
        "invert": ["USDCNH Curncy"]
    },
    "Korea": {
        "symbols": ["EWY US Equity", "USDKRW Curncy", "TLT US Equity", "HYG US Equity", "SPX Index"],
        "invert": ["USDKRW Curncy"]
    }
}

SECTOR_ETFS = {
    'XLK US Equity': 'Technology',
    'XLF US Equity': 'Financials',
    'XLE US Equity': 'Energy',
    'XLV US Equity': 'Healthcare',
    'XLI US Equity': 'Industrials',
    'XLY US Equity': 'Consumer Disc',
    'XLP US Equity': 'Consumer Staples',
    'XLU US Equity': 'Utilities',
    'XLB US Equity': 'Materials'
}

_REGION_PCA_ANCHORS: Dict[str, str] = {
    "USA": "SPX Index",
    "Korea": "SPX Index",
    "China": "510300 CH Equity",
}


def _anchor_pc1_loadings(
    loadings: np.ndarray,
    cols: List[str],
    region: str,
) -> np.ndarray:
    """Deterministically orient PC1 loadings positively toward the regional equity anchor."""
    vec = np.asarray(loadings, dtype=float).copy()
    anchor_sym = _REGION_PCA_ANCHORS.get(region)
    if anchor_sym and anchor_sym in cols:
        anchor_val = float(vec[cols.index(anchor_sym)])
        if anchor_val < 0.0 or (abs(anchor_val) < 1e-8 and float(np.sum(vec)) < 0.0):
            return -vec
        return vec
    if float(np.sum(vec)) < 0.0:
        return -vec
    return vec


def _insufficient_regime_result(
    region: str,
    symbols: List[str],
    df_prices: Optional[pd.DataFrame],
) -> Dict[str, Any]:
    """Return a structured insufficient-data regional regime dictionary."""
    asset_count = len(df_prices.columns) if df_prices is not None and not df_prices.empty else 0
    return {
        "region": region,
        "regime_label": "Data Insufficient",
        "pc1_score": 0.0,
        "explained_variance": 0.0,
        "conviction": 0.0,
        "asset_count": asset_count,
        "has_sufficient_data": False,
        "warning": f"Insufficient price data in daily_prices for {region} symbols: {symbols}",
    }


class RegionalRegimeDetector:
    def __init__(self, window: int = 63, *, data_access=dao):
        self.window = window
        self._dao = data_access
        self._query_cache: Dict[tuple, pd.DataFrame] = {}
        self._prefetched_lookback: Optional[int] = None
        self._prefetched_df: Optional[pd.DataFrame] = None

    def prefetch_all(self, lookback_days: int = 365) -> None:
        """Load the union of regional, sector, and style symbols in one batched DAO call."""
        all_syms: List[str] = []
        for cfg in REGIONAL_UNIVERSES.values():
            all_syms.extend(cfg["symbols"])
        all_syms.extend(SECTOR_ETFS.keys())
        all_syms.extend(['SPX Index', 'NDX Index', 'RTY Index', 'XLK US Equity', 'XLF US Equity', 'TLT US Equity', 'HYG US Equity'])
        unique_syms = tuple(dict.fromkeys(all_syms))
        try:
            res = self._dao.market.history(
                symbols=unique_syms,
                start=(datetime.today() - timedelta(days=lookback_days)).date(),
                end=datetime.today().date(),
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=datetime.now(timezone.utc),
            )
            df = res.data if (res is not None and isinstance(res.data, pd.DataFrame)) else pd.DataFrame()
            if not df.empty:
                self._prefetched_df = df
                self._prefetched_lookback = lookback_days
        except Exception as exc:
            logger.debug("RegionalRegimeDetector prefetch_all skipped: %s", exc)

    def _fetch_prices_from_db(
        self,
        symbols: List[str],
        lookback_days: int = 365,
    ) -> pd.DataFrame:
        """Fetch complete canonical daily price histories through the DAO."""
        if not symbols:
            return pd.DataFrame()
        requested = tuple(symbols)
        cache_key = (requested, int(lookback_days))
        if cache_key in self._query_cache:
            return self._query_cache[cache_key]
        if self._prefetched_df is not None and self._prefetched_lookback == lookback_days:
            cols = [s for s in requested if s in self._prefetched_df.columns]
            df = self._prefetched_df[cols].dropna(how="all") if cols else pd.DataFrame()
        else:
            res = self._dao.market.history(
                symbols=requested,
                start=(datetime.today() - timedelta(days=lookback_days)).date(),
                end=datetime.today().date(),
                fields=("close_price",),
                policy=AccessPolicy.ANALYSIS,
            )
            df = res.data if res.data is not None else pd.DataFrame()
            if not isinstance(df, pd.DataFrame):
                df = pd.DataFrame()
        missing = [symbol for symbol in requested if symbol not in df.columns]
        if missing:
            logger.warning(f"Market history incomplete for: {missing}")
        self._query_cache[cache_key] = df
        return df

    def compute_region_regime(self, region: str) -> Dict[str, Any]:
        """Compute sign-anchored PCA regime using real database prices."""
        config = REGIONAL_UNIVERSES.get(region, REGIONAL_UNIVERSES["USA"])
        symbols = config["symbols"]
        invert_symbols = config["invert"]

        try:
            df_prices = self._fetch_prices_from_db(symbols)
        except Exception as e:
            logger.warning(f"Regional Regime DB fetch failed: {e}")
            df_prices = pd.DataFrame()
        if df_prices is None or df_prices.empty or len(df_prices) < 20:
            return _insufficient_regime_result(region, symbols, df_prices)

        returns_df = df_prices.pct_change(fill_method=None).dropna(how="all").tail(self.window).fillna(0.0)
        for col in invert_symbols:
            if col in returns_df.columns:
                returns_df[col] = -returns_df[col]

        valid_cols = list(returns_df.columns)
        scaled = StandardScaler().fit_transform(returns_df.values)
        pca = PCA(n_components=min(2, len(valid_cols)))
        pca.fit(scaled)

        pc1_var = float(pca.explained_variance_ratio_[0])
        pc1_loadings = _anchor_pc1_loadings(pca.components_[0], valid_cols, region)
        pc1_val = float((scaled @ pc1_loadings)[-1])

        aligned_ratio = float(np.mean(pc1_loadings > 0))
        label = "Risk-On" if (pc1_val > 0 and aligned_ratio >= 0.45) else "Risk-Off"
        conviction = min(1.0, abs(pc1_val) / 3.0)

        return {
            "region": region,
            "regime_label": label,
            "pc1_score": round(pc1_val, 4),
            "explained_variance": round(pc1_var * 100, 2),
            "conviction": round(conviction * 100, 1),
            "asset_count": len(valid_cols),
            "has_sufficient_data": True,
            "warning": None,
        }

    def compute_etf_rotations(self) -> Dict[str, Any]:
        """Compute real ETF sector rotation returns from database."""
        symbols = list(SECTOR_ETFS.keys())
        try:
            df_prices = self._fetch_prices_from_db(symbols)
        except Exception as e:
            logger.warning(f"Regional Regime DB fetch failed: {e}")
            df_prices = pd.DataFrame()
        if (df_prices is None or df_prices.empty) or len(df_prices) < 126:
            return {
                "df": pd.DataFrame(),
                "has_sufficient_data": False,
                "warning": "Insufficient ETF price data in database daily_prices table."
            }

        ret_1m = ((df_prices.iloc[-1] / df_prices.iloc[-21]) - 1) * 100
        ret_3m = ((df_prices.iloc[-1] / df_prices.iloc[-63]) - 1) * 100
        ret_6m = ((df_prices.iloc[-1] / df_prices.iloc[-126]) - 1) * 100

        data = []
        for sym, sector in SECTOR_ETFS.items():
            if sym in df_prices.columns:
                r1 = float(ret_1m[sym])
                r3 = float(ret_3m[sym])
                r6 = float(ret_6m[sym])
                score = r1 * 0.4 + r3 * 0.4 + r6 * 0.2
                trend = "Inflow (Leading)" if r1 > 3.0 else ("Inflow (Improving)" if r1 > 0 else ("Outflow (Lagging)" if r1 < -2.0 else "Neutral"))
                data.append({
                    "Ticker": sym.split()[0],
                    "Sector": sector,
                    "1M Return (%)": round(r1, 2),
                    "3M Return (%)": round(r3, 2),
                    "6M Return (%)": round(r6, 2),
                    "Rotation Trend": trend,
                    "Score": round(score, 2)
                })

        res_df = pd.DataFrame(data).sort_values("Score", ascending=False)
        return {"df": res_df, "has_sufficient_data": True, "warning": None}

    def compute_style_shifts(self) -> Dict[str, Any]:
        """Compute real Style Factor Shifts from database."""
        symbols = ['SPX Index', 'NDX Index', 'RTY Index', 'XLK US Equity', 'XLF US Equity', 'TLT US Equity', 'HYG US Equity']
        try:
            df_prices = self._fetch_prices_from_db(symbols)
        except Exception as e:
            logger.warning(f"Regional Regime DB fetch failed: {e}")
            df_prices = pd.DataFrame()
        if (df_prices is None or df_prices.empty) or len(df_prices) < 63:
            return {
                "df": pd.DataFrame(),
                "has_sufficient_data": False,
                "warning": "Insufficient factor price data in database daily_prices table."
            }

        ret_1m = ((df_prices.iloc[-1] / df_prices.iloc[-21]) - 1) * 100
        ret_3m = ((df_prices.iloc[-1] / df_prices.iloc[-63]) - 1) * 100

        style_data = [
            {
                "Factor Pair": "Tech vs Financials (XLK / XLF)",
                "Spread 1M (%)": round(float(ret_1m['XLK US Equity'] - ret_1m['XLF US Equity']), 2),
                "Spread 3M (%)": round(float(ret_3m['XLK US Equity'] - ret_3m['XLF US Equity']), 2),
                "Current State": "Tech Outperforming" if ret_1m['XLK US Equity'] > ret_1m['XLF US Equity'] else "Financials Outperforming",
                "PM Signal": "Overweight Tech" if ret_1m['XLK US Equity'] > ret_1m['XLF US Equity'] else "Overweight Financials"
            },
            {
                "Factor Pair": "Large vs Small Cap (SPX / RTY)",
                "Spread 1M (%)": round(float(ret_1m['SPX Index'] - ret_1m['RTY Index']), 2),
                "Spread 3M (%)": round(float(ret_3m['SPX Index'] - ret_3m['RTY Index']), 2),
                "Current State": "Large Cap Leadership" if ret_1m['SPX Index'] > ret_1m['RTY Index'] else "Small Cap Leadership",
                "PM Signal": "Overweight SPX" if ret_1m['SPX Index'] > ret_1m['RTY Index'] else "Overweight RTY"
            },
            {
                "Factor Pair": "High Yield vs Treasuries (HYG / TLT)",
                "Spread 1M (%)": round(float(ret_1m['HYG US Equity'] - ret_1m['TLT US Equity']), 2),
                "Spread 3M (%)": round(float(ret_3m['HYG US Equity'] - ret_3m['TLT US Equity']), 2),
                "Current State": "Credit Outperforming" if ret_1m['HYG US Equity'] > ret_1m['TLT US Equity'] else "Duration Preference",
                "PM Signal": "Overweight Credit" if ret_1m['HYG US Equity'] > ret_1m['TLT US Equity'] else "Overweight Duration"
            }
        ]
        return {"df": pd.DataFrame(style_data), "has_sufficient_data": True, "warning": None}

    def generate_pm_trade_ideas(self) -> List[Dict[str, Any]]:
        """Synthesizes PM actionable trade ideas from real database calculations."""
        rot_res = self.compute_etf_rotations()
        style_res = self.compute_style_shifts()
        usa_res = self.compute_region_regime("USA")

        ideas = []
        if rot_res["has_sufficient_data"] and not rot_res["df"].empty:
            top_sector = rot_res["df"].iloc[0]["Sector"]
            top_ticker = rot_res["df"].iloc[0]["Ticker"]
            ideas.append({
                "Idea ID": "IDEA-US-001",
                "Theme": f"US Real Data Sector Momentum ({top_sector})",
                "Target Asset": f"{top_ticker} US Equity",
                "Direction": "Long",
                "Expression": f"Long {top_ticker} Call Spread (1M)",
                "Rationale": f"Real Database Calculation: {top_sector} ({top_ticker}) leads 1M returns at {rot_res['df'].iloc[0]['1M Return (%)']}%. US Regime: {usa_res['regime_label']}.",
                "Risk Review": f"Stop Loss if {top_ticker} drops -2.5% below 20D Moving Average.",
                "Priority": "High"
            })

        if style_res["has_sufficient_data"] and not style_res["df"].empty:
            top_pair = style_res["df"].iloc[0]
            ideas.append({
                "Idea ID": "IDEA-US-002",
                "Theme": f"Factor Shift: {top_pair['Factor Pair']}",
                "Target Asset": top_pair['Factor Pair'],
                "Direction": "Relative Value",
                "Expression": top_pair['PM Signal'],
                "Rationale": f"Real Database Calculation: 1M spread is {top_pair['Spread 1M (%)']}% ({top_pair['Current State']}).",
                "Risk Review": "Rebalance if 1M factor spread reverses by more than 1.5%.",
                "Priority": "High"
            })

        return ideas






