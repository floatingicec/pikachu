from __future__ import annotations
# -*- coding: utf-8 -*-
"""
positioning_engine.py — CFTC COT Positioning & Crowded Trade Detector

Provides:
  1. CFTC Commitment of Traders (COT) data via Bloomberg
  2. Rolling Z-scored net positioning to flag crowded trades
  3. Dealer Gamma Exposure (GEX) proxy from open interest + ATM vol
  4. Cross-asset positioning heatmap

Bloomberg Tickers used:
  - IMM Non-Commercial Net positions (e.g., IMM0EN NCNG Index for EUR)
  - Open Interest (e.g., EC1 Comdty OPEN_INT)
  - ATM implied vol from vol_analyzer

Reuses:
  - api_bloomberg.py: bdh(), bdp() for all data fetching
  - vol_analyzer.py: ATM vol data for gamma proxy
"""


import pandas as pd
import numpy as np
import datetime as _dt
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

import src.core.api_bloomberg as bw
import logging

logger = logging.getLogger(__name__)

# =============================================================================
# COT Ticker Mappings
# =============================================================================

# Bloomberg tickers for CFTC IMM Non-Commercial Net Long positions
# These are weekly series (released every Friday for prior Tuesday's data)
COT_TICKERS: Dict[str, Dict[str, str]] = {
    "EUR": {
        "net_long":   "IMM0EN NCNG Index",   # Non-Commercial Net Long
        "net_short":  "IMM0EN NCGS Index",   # Non-Commercial Gross Short
        "oi":         "IMM0EN TOTI Index",   # Total Open Interest
        "ccy_pair":   "EURUSD",
        "spot_ticker": "EUR Curncy",
        "futures":    "EC1 Comdty",
    },
    "JPY": {
        "net_long":   "IMM0JY NCNG Index",
        "net_short":  "IMM0JY NCGS Index",
        "oi":         "IMM0JY TOTI Index",
        "ccy_pair":   "USDJPY",
        "spot_ticker": "JPY Curncy",
        "futures":    "JY1 Comdty",
    },
    "GBP": {
        "net_long":   "IMM0BP NCNG Index",
        "net_short":  "IMM0BP NCGS Index",
        "oi":         "IMM0BP TOTI Index",
        "ccy_pair":   "GBPUSD",
        "spot_ticker": "GBP Curncy",
        "futures":    "BP1 Comdty",
    },
    "AUD": {
        "net_long":   "IMM0AD NCNG Index",
        "net_short":  "IMM0AD NCGS Index",
        "oi":         "IMM0AD TOTI Index",
        "ccy_pair":   "AUDUSD",
        "spot_ticker": "AUD Curncy",
        "futures":    "AD1 Comdty",
    },
    "CAD": {
        "net_long":   "IMM0CD NCNG Index",
        "net_short":  "IMM0CD NCGS Index",
        "oi":         "IMM0CD TOTI Index",
        "ccy_pair":   "USDCAD",
        "spot_ticker": "CAD Curncy",
        "futures":    "CD1 Comdty",
    },
    "CHF": {
        "net_long":   "IMM0SF NCNG Index",
        "net_short":  "IMM0SF NCGS Index",
        "oi":         "IMM0SF TOTI Index",
        "ccy_pair":   "USDCHF",
        "spot_ticker": "CHF Curncy",
        "futures":    "SF1 Comdty",
    },
    "NZD": {
        "net_long":   "IMM0NE NCNG Index",
        "net_short":  "IMM0NE NCGS Index",
        "oi":         "IMM0NE TOTI Index",
        "ccy_pair":   "NZDUSD",
        "spot_ticker": "NZD Curncy",
        "futures":    "NE1 Comdty",
    },
    "MXN": {
        "net_long":   "IMM0MP NCNG Index",
        "net_short":  "IMM0MP NCGS Index",
        "oi":         "IMM0MP TOTI Index",
        "ccy_pair":   "USDMXN",
        "spot_ticker": "MXN Curncy",
        "futures":    "MP1 Comdty",
    },
}

# Commodity COT tickers (Managed Money net)
COMMODITY_COT_TICKERS: Dict[str, Dict[str, str]] = {
    "Gold": {
        "net_long":  "CFTCGCNL Index",
        "oi":        "GC1 Comdty",
        "spot_ticker": "XAU Curncy",
    },
    "Silver": {
        "net_long":  "CFTCSINL Index",
        "oi":        "SI1 Comdty",
        "spot_ticker": "XAG Curncy",
    },
    "Crude Oil": {
        "net_long":  "CFTCCLNL Index",
        "oi":        "CL1 Comdty",
        "spot_ticker": "CL1 Comdty",
    },
    "Copper": {
        "net_long":  "CFTCHGNL Index",
        "oi":        "HG1 Comdty",
        "spot_ticker": "HG1 Comdty",
    },
}

# Squeeze risk thresholds
ZSCORE_THRESHOLDS = {
    "extreme_long":  2.0,
    "crowded_long":  1.5,
    "crowded_short": -1.5,
    "extreme_short": -2.0,
}


# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class PositioningSnapshot:
    """Single point-in-time positioning data for an asset."""
    asset: str
    ccy_pair: str
    date: _dt.date
    net_contracts: float
    total_oi: float
    net_as_pct_oi: float  # net / OI * 100
    zscore_1y: float      # 52-week rolling Z-score
    zscore_3y: float      # 3-year rolling Z-score
    squeeze_risk: str     # "HIGH", "MODERATE", "LOW"
    signal: str           # "EXTREME LONG", "CROWDED LONG", "NEUTRAL", "CROWDED SHORT", "EXTREME SHORT"
    weekly_change: float  # WoW change in net contracts


@dataclass
class GammaExposure:
    """Dealer Gamma Exposure proxy for a single asset."""
    asset: str
    date: _dt.date
    atm_vol: float
    open_interest: float
    spot_price: float
    gamma_proxy: float     # OI * spot^2 * vol * sqrt(T)
    gamma_zscore: float    # Rolling Z-score of gamma proxy
    pin_risk: str          # "HIGH", "MODERATE", "LOW"


# =============================================================================
# Positioning Engine
# =============================================================================

class PositioningEngine:
    """
    CFTC COT Positioning & Crowded Trade Detection Engine.

    Usage:
        engine = PositioningEngine()
        
        # Get positioning snapshot for all G10 FX
        snapshots = engine.get_fx_positioning()
        
        # Get positioning heatmap data
        heatmap = engine.get_positioning_heatmap()
        
        # Get dealer gamma exposure
        gamma = engine.get_gamma_exposure(["EUR", "JPY", "GBP"])
    """

    def __init__(self, lookback_years: int = 3):
        self.lookback_years = lookback_years
        self._cache: Dict[str, pd.DataFrame] = {}

    # ─── COT Data Fetching ───────────────────────────────────────────────

    def fetch_cot_data(self, currencies: List[str] = None,
                       lookback_days: int = None) -> Dict[str, pd.DataFrame]:
        """
        Fetch CFTC COT positioning data from Bloomberg.
        
        Args:
            currencies: List of currency codes (e.g., ["EUR", "JPY", "GBP"]).
                        Defaults to all G10 in COT_TICKERS.
            lookback_days: Number of days of history. Defaults to lookback_years * 365.
        
        Returns:
            Dict mapping currency code to DataFrame with columns:
            [net_long, oi, net_pct_oi]
        """
        if currencies is None:
            currencies = list(COT_TICKERS.keys())
        if lookback_days is None:
            lookback_days = self.lookback_years * 365

        start = _dt.datetime.now() - _dt.timedelta(days=lookback_days)
        end = _dt.datetime.now()

        result = {}

        for ccy in currencies:
            if ccy not in COT_TICKERS:
                logger.warning(f"[positioning] Unknown currency: {ccy}")
                continue

            info = COT_TICKERS[ccy]
            tickers = [info["net_long"], info["oi"]]

            try:
                # Cache lookup
                cached_df = None
                try:
                    import duckdb
                    con = duckdb.connect("U:/pythonN/data/db/riskv.duckdb")
                    con.execute("CREATE TABLE IF NOT EXISTS cot_cache (ccy VARCHAR, date DATE, net_contracts DOUBLE, total_oi DOUBLE, net_pct_oi DOUBLE, weekly_change DOUBLE, zscore_1y DOUBLE, zscore_3y DOUBLE)")
                    q = f"SELECT * FROM cot_cache WHERE ccy = ? AND date >= ? ORDER BY date"
                    cached_df = con.sql(q, [ccy, start.strftime('%Y-%m-%d')]).df().set_index('date')
                    if not cached_df.empty and (end.date() - cached_df.index[-1].date()).days <= 3:
                        cached_df.index = pd.to_datetime(cached_df.index)
                        result[ccy] = cached_df
                        continue
                except Exception as e:
                    pass

                df = bw.bdh(tickers, "PX_LAST", start, end)
                if df is None or df.empty:
                    logger.info(f"[positioning] No COT data for {ccy}")
                    continue

                # Build clean DataFrame
                cot_df = pd.DataFrame(index=df.index)

                if info["net_long"] in df.columns:
                    cot_df["net_contracts"] = df[info["net_long"]].astype(float)
                if info["oi"] in df.columns:
                    cot_df["total_oi"] = df[info["oi"]].astype(float)

                # Forward-fill weekly data to daily
                cot_df = cot_df.ffill()

                # Net as % of OI
                if "total_oi" in cot_df.columns:
                    cot_df["net_pct_oi"] = (
                        cot_df["net_contracts"] / cot_df["total_oi"] * 100
                    ).replace([np.inf, -np.inf], np.nan)

                # Weekly change
                cot_df["weekly_change"] = cot_df["net_contracts"].diff(5)

                # Rolling Z-scores (52-week ≈ 252 bdays, 3-year ≈ 756 bdays)
                for period_name, period in [("zscore_1y", 252), ("zscore_3y", 756)]:
                    col = "net_contracts"
                    ma = cot_df[col].rolling(period, min_periods=max(period // 2, 50)).mean()
                    sd = cot_df[col].rolling(period, min_periods=max(period // 2, 50)).std()
                    cot_df[period_name] = ((cot_df[col] - ma) / sd).replace(
                        [np.inf, -np.inf], np.nan
                    )

                cot_df.dropna(subset=["net_contracts"], inplace=True)
                
                # Update Cache
                try:
                    import duckdb
                    con = duckdb.connect("U:/pythonN/data/db/riskv.duckdb")
                    con.execute("DELETE FROM cot_cache WHERE ccy = ?", [ccy])
                    cache_insert_df = cot_df.copy()
                    cache_insert_df['ccy'] = ccy
                    cache_insert_df['date'] = cache_insert_df.index.date
                    
                    # Ensure columns match for insert
                    cols_to_keep = ['ccy', 'date', 'net_contracts', 'total_oi', 'net_pct_oi', 'weekly_change', 'zscore_1y', 'zscore_3y']
                    for col in cols_to_keep:
                        if col not in cache_insert_df.columns:
                            cache_insert_df[col] = np.nan
                            
                    con.execute("INSERT INTO cot_cache SELECT ccy, date, net_contracts, total_oi, net_pct_oi, weekly_change, zscore_1y, zscore_3y FROM cache_insert_df")
                except Exception as e:
                    logger.error(f"[positioning] Cache update failed for {ccy}: {e}")

                result[ccy] = cot_df

            except Exception as e:
                logger.error(f"[positioning] Error fetching COT for {ccy}: {e}")

        return result

    def fetch_commodity_cot(self, commodities: List[str] = None,
                            lookback_days: int = None) -> Dict[str, pd.DataFrame]:
        """Fetch commodity COT data (Managed Money net long)."""
        if commodities is None:
            commodities = list(COMMODITY_COT_TICKERS.keys())
        if lookback_days is None:
            lookback_days = self.lookback_years * 365

        start = _dt.datetime.now() - _dt.timedelta(days=lookback_days)
        end = _dt.datetime.now()
        result = {}

        for commodity in commodities:
            if commodity not in COMMODITY_COT_TICKERS:
                continue
            info = COMMODITY_COT_TICKERS[commodity]
            try:
                df = bw.bdh([info["net_long"]], "PX_LAST", start, end)
                if df is None or df.empty:
                    continue
                cot_df = pd.DataFrame(index=df.index)
                cot_df["net_contracts"] = df[info["net_long"]].astype(float)
                cot_df = cot_df.ffill()
                cot_df["weekly_change"] = cot_df["net_contracts"].diff(5)

                for pn, p in [("zscore_1y", 252), ("zscore_3y", 756)]:
                    col = "net_contracts"
                    ma = cot_df[col].rolling(p, min_periods=max(p // 2, 50)).mean()
                    sd = cot_df[col].rolling(p, min_periods=max(p // 2, 50)).std()
                    cot_df[pn] = ((cot_df[col] - ma) / sd).replace(
                        [np.inf, -np.inf], np.nan
                    )
                result[commodity] = cot_df
            except Exception as e:
                logger.error(f"[positioning] Error fetching commodity COT for {commodity}: {e}")

        return result

    # ─── Positioning Snapshots ───────────────────────────────────────────

    def get_fx_positioning(self, currencies: List[str] = None) -> List[PositioningSnapshot]:
        """
        Get current positioning snapshots for FX currencies.
        Returns list of PositioningSnapshot objects, sorted by |Z-score|.
        """
        cot_data = self.fetch_cot_data(currencies)
        snapshots = []

        for ccy, df in cot_data.items():
            if df.empty:
                continue
            latest = df.iloc[-1]
            info = COT_TICKERS[ccy]

            z1y = latest.get("zscore_1y", 0)
            z3y = latest.get("zscore_3y", 0)
            z = z3y if not np.isnan(z3y) else z1y

            # Determine signal
            if z >= ZSCORE_THRESHOLDS["extreme_long"]:
                signal = "EXTREME LONG"
                squeeze_risk = "HIGH"
            elif z >= ZSCORE_THRESHOLDS["crowded_long"]:
                signal = "CROWDED LONG"
                squeeze_risk = "MODERATE"
            elif z <= ZSCORE_THRESHOLDS["extreme_short"]:
                signal = "EXTREME SHORT"
                squeeze_risk = "HIGH"
            elif z <= ZSCORE_THRESHOLDS["crowded_short"]:
                signal = "CROWDED SHORT"
                squeeze_risk = "MODERATE"
            else:
                signal = "NEUTRAL"
                squeeze_risk = "LOW"

            snapshots.append(PositioningSnapshot(
                asset=ccy,
                ccy_pair=info["ccy_pair"],
                date=df.index[-1].date() if hasattr(df.index[-1], 'date') else df.index[-1],
                net_contracts=float(latest.get("net_contracts", 0)),
                total_oi=float(latest.get("total_oi", 0)) if not np.isnan(latest.get("total_oi", 0)) else 0,
                net_as_pct_oi=float(latest.get("net_pct_oi", 0)) if not np.isnan(latest.get("net_pct_oi", 0)) else 0,
                zscore_1y=float(z1y) if not np.isnan(z1y) else 0,
                zscore_3y=float(z3y) if not np.isnan(z3y) else 0,
                squeeze_risk=squeeze_risk,
                signal=signal,
                weekly_change=float(latest.get("weekly_change", 0)) if not np.isnan(latest.get("weekly_change", 0)) else 0,
            ))

        # Sort by absolute Z-score descending (most crowded first)
        snapshots.sort(key=lambda s: abs(s.zscore_3y), reverse=True)
        return snapshots

    def get_positioning_heatmap(self, currencies: List[str] = None) -> pd.DataFrame:
        """
        Get positioning data formatted for a heatmap visualization.
        Rows = currencies, columns = metrics.
        """
        snapshots = self.get_fx_positioning(currencies)
        if not snapshots:
            return pd.DataFrame()

        rows = []
        for s in snapshots:
            rows.append({
                "Currency": s.asset,
                "Pair": s.ccy_pair,
                "Net Contracts": s.net_contracts,
                "Net % OI": round(s.net_as_pct_oi, 1),
                "Z-Score (1Y)": round(s.zscore_1y, 2),
                "Z-Score (3Y)": round(s.zscore_3y, 2),
                "WoW Change": s.weekly_change,
                "Signal": s.signal,
                "Squeeze Risk": s.squeeze_risk,
            })

        return pd.DataFrame(rows)

    def get_positioning_timeseries(self, ccy: str,
                                   lookback_days: int = None) -> pd.DataFrame:
        """
        Get historical positioning time series for a single currency.
        Useful for charting net positioning + Z-score over time.
        """
        data = self.fetch_cot_data([ccy], lookback_days)
        if ccy not in data:
            return pd.DataFrame()
        return data[ccy]

    # ─── Dealer Gamma Exposure Proxy ─────────────────────────────────────

    def get_gamma_exposure(self, currencies: List[str] = None,
                           lookback_days: int = 365) -> List[GammaExposure]:
        """
        Estimate dealer gamma exposure using:
            GEX_proxy = OI * Spot^2 * ATM_Vol * sqrt(T)
        
        Where T = 1/12 (1-month options horizon).
        
        High gamma = dealers are long gamma → price will be pinned (mean-reverting).
        Low gamma = dealers are short gamma → price will accelerate (trending).
        """
        if currencies is None:
            currencies = list(COT_TICKERS.keys())

        start = _dt.datetime.now() - _dt.timedelta(days=lookback_days)
        end = _dt.datetime.now()

        results = []
        T = 1.0 / 12.0  # 1-month horizon

        for ccy in currencies:
            if ccy not in COT_TICKERS:
                continue
            info = COT_TICKERS[ccy]

            try:
                # Fetch OI from futures contract
                oi_df = bw.bdh([info["futures"]], "OPEN_INT", start, end)
                spot_df = bw.bdh([info["spot_ticker"]], "PX_LAST", start, end)

                # Fetch ATM vol (1M implied)
                vol_ticker = f"{info['ccy_pair']}V1M Curncy"
                vol_df = bw.bdh([vol_ticker], "PX_LAST", start, end)

                if any(d is None or d.empty for d in [oi_df, spot_df, vol_df]):
                    continue

                # Align indices
                combined = pd.DataFrame(index=oi_df.index)
                combined["oi"] = oi_df.iloc[:, 0].astype(float)
                combined["spot"] = spot_df.reindex(combined.index).iloc[:, 0].astype(float)
                combined["vol"] = vol_df.reindex(combined.index).iloc[:, 0].astype(float) / 100.0
                combined = combined.ffill().dropna()

                if combined.empty:
                    continue

                # Gamma proxy: OI * spot^2 * vol * sqrt(T)
                combined["gamma_proxy"] = (
                    combined["oi"] * combined["spot"] ** 2 *
                    combined["vol"] * np.sqrt(T)
                )

                # Z-score of gamma proxy
                ma = combined["gamma_proxy"].rolling(252, min_periods=60).mean()
                sd = combined["gamma_proxy"].rolling(252, min_periods=60).std()
                combined["gamma_zscore"] = (
                    (combined["gamma_proxy"] - ma) / sd
                ).replace([np.inf, -np.inf], np.nan)

                latest = combined.iloc[-1]
                gz = float(latest["gamma_zscore"]) if not np.isnan(latest["gamma_zscore"]) else 0

                if abs(gz) > 2.0:
                    pin_risk = "HIGH"
                elif abs(gz) > 1.0:
                    pin_risk = "MODERATE"
                else:
                    pin_risk = "LOW"

                results.append(GammaExposure(
                    asset=ccy,
                    date=combined.index[-1].date() if hasattr(combined.index[-1], 'date') else combined.index[-1],
                    atm_vol=float(latest["vol"]) * 100,
                    open_interest=float(latest["oi"]),
                    spot_price=float(latest["spot"]),
                    gamma_proxy=float(latest["gamma_proxy"]),
                    gamma_zscore=gz,
                    pin_risk=pin_risk,
                ))

            except Exception as e:
                logger.error(f"[positioning] Gamma error for {ccy}: {e}")

        results.sort(key=lambda g: abs(g.gamma_zscore), reverse=True)
        return results

    def get_gamma_dataframe(self, currencies: List[str] = None) -> pd.DataFrame:
        """Get gamma exposure data as a DataFrame for display."""
        gamma_list = self.get_gamma_exposure(currencies)
        if not gamma_list:
            return pd.DataFrame()

        rows = []
        for g in gamma_list:
            rows.append({
                "Currency": g.asset,
                "Spot": round(g.spot_price, 4),
                "ATM Vol (%)": round(g.atm_vol, 2),
                "Open Interest": int(g.open_interest),
                "Gamma Proxy": round(g.gamma_proxy, 0),
                "Gamma Z-Score": round(g.gamma_zscore, 2),
                "Pin Risk": g.pin_risk,
            })

        return pd.DataFrame(rows)


# =============================================================================
# Singleton
# =============================================================================

def get_positioning_engine() -> PositioningEngine:
    """Get singleton PositioningEngine instance."""
    if not hasattr(get_positioning_engine, '_instance'):
        get_positioning_engine._instance = PositioningEngine()
    return get_positioning_engine._instance


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    print("=== Positioning Engine Test ===")
    engine = PositioningEngine()

    print("\n1. FX Positioning Snapshots:")
    snapshots = engine.get_fx_positioning(["EUR", "JPY", "GBP"])
    for s in snapshots:
        print(f"  {s.asset}: Net={s.net_contracts:+,.0f}  Z(3Y)={s.zscore_3y:+.2f}  "
              f"Signal={s.signal}  Squeeze={s.squeeze_risk}")

    print("\n2. Positioning Heatmap:")
    heatmap = engine.get_positioning_heatmap()
    print(heatmap)

    print("\n3. Gamma Exposure:")
    gamma_df = engine.get_gamma_dataframe(["EUR", "JPY"])
    print(gamma_df)

    print("\n=== Test Complete ===")
