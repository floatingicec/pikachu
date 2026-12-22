from __future__ import annotations
# -*- coding: utf-8 -*-
"""
positioning_engine.py â€” CFTC COT Positioning & Crowded Trade Detector

Provides:
  1. CFTC Commitment of Traders (COT) data via the unified DAO
  2. Rolling Z-scored net positioning to flag crowded trades
  3. Dealer Gamma Exposure (GEX) proxy from open interest + ATM vol
  4. Cross-asset positioning heatmap

Bloomberg Tickers used:
  - IMM Non-Commercial Net positions (e.g., IMM0EN NCNG Index for EUR)
  - Open Interest (e.g., EC1 Comdty OPEN_INT)
  - ATM implied vol from vol_analyzer

Data boundaries:
  - dao.market.history() for canonical COT histories
  - dao.datasets for typed gamma inputs
"""


import pandas as pd
import numpy as np
import datetime as _dt
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy
import logging

logger = logging.getLogger(__name__)


def _canonical_close_history(
    symbols,
    start,
    end,
    *,
    data_access,
) -> pd.DataFrame:
    now_utc = _dt.datetime.now(_dt.timezone.utc)
    start_d = start.date() if hasattr(start, "date") else start
    end_d = end.date() if hasattr(end, "date") else end
    try:
        from src.data.access.live_helpers import load_live_history
        res = load_live_history(
            data_access,
            symbols=tuple(symbols),
            start=start_d,
            end=end_d,
            fields=("close_price",),
        )
        frame = res.data if getattr(res, "data", None) is not None and not res.data.empty else res.require_usable()
    except TypeError:
        frame = data_access.market.history(
            symbols=tuple(symbols),
            start=start_d,
            end=end_d,
            fields=("close_price",),
        ).require_usable()
        # DAO returns pivoted (wide) format; normalise to long/tidy
    if not {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        from src.data.access import pivoted_to_long
        frame = pivoted_to_long(frame)
    required = {"trade_date", "symbol", "close_price"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise RuntimeError(
            "Canonical positioning history is missing required columns: "
            + ", ".join(missing)
        )
    return (
        frame.assign(trade_date=pd.to_datetime(frame["trade_date"]))
        .pivot_table(
            index="trade_date",
            columns="symbol",
            values="close_price",
            aggfunc="last",
        )
        .sort_index()
        .apply(pd.to_numeric, errors="coerce")
    )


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
    signal: str           # "EXTREME LONG", "CROWDED LONG", "SHORT COVERING (+Z, Net Short)", "NEUTRAL", etc.
    weekly_change: float  # WoW change in net contracts
    mean_3y: float = 0.0
    percentile_3y: float = 50.0
    report_date: str = ""
    history_points: int = 0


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

    def __init__(self, lookback_years: int = 3, data_access=None):
        self.lookback_years = lookback_years
        self._data_access = data_access or dao
        self._cache: Dict[str, pd.DataFrame] = {}

    # â”€â”€â”€ COT Data Fetching â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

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

        selected = []
        for ccy in currencies:
            if ccy not in COT_TICKERS:
                logger.warning(f"[positioning] Unknown currency: {ccy}")
                continue
            selected.append(ccy)
        symbols = tuple(
            symbol
            for ccy in selected
            for symbol in (
                COT_TICKERS[ccy]["net_long"],
                COT_TICKERS[ccy]["oi"],
            )
        )
        if not symbols:
            return {}
        # Attempt canonical fetch via DAO
        try:
            history = _canonical_close_history(
                symbols, start, end, data_access=self._data_access
            )
        except Exception as exc:
            logger.warning("[positioning] Canonical COT history unavailable: %s. Positioning indicators will be empty.", exc)
            return {}

        result = {}
        for ccy in selected:
            info = COT_TICKERS[ccy]
            required_symbols = (info["net_long"], info["oi"])
            if any(symbol not in history.columns for symbol in required_symbols):
                logger.warning("[positioning] Incomplete canonical COT data for %s", ccy)
                continue
            cot_df = history.loc[:, list(required_symbols)].rename(
                columns={
                    info["net_long"]: "net_contracts",
                    info["oi"]: "total_oi",
                }
            )
            cot_df = cot_df.ffill().dropna(subset=["net_contracts", "total_oi"])
            if cot_df.empty:
                continue
            cot_df["net_pct_oi"] = (
                cot_df["net_contracts"] / cot_df["total_oi"] * 100
            ).replace([np.inf, -np.inf], np.nan)
            # Extract distinct weekly CFTC releases so daily ffill duplicates never distort WoW or rolling stats
            net_s = cot_df["net_contracts"]
            distinct_mask = net_s.ne(net_s.shift(1))
            distinct_vals = net_s[distinct_mask]
            wow_distinct = distinct_vals.diff(1)
            cot_df["weekly_change"] = wow_distinct.reindex(cot_df.index).ffill().fillna(0.0)

            n_weeks = int(len(distinct_vals))
            for period_name, period in (("zscore_1y", 52), ("zscore_3y", 156)):
                min_p = min(max(2, n_weeks), max(12, period // 3)) if n_weeks >= 2 else 2
                mean_w = distinct_vals.rolling(period, min_periods=min_p).mean()
                # Use population std (ddof=0) when sparse (< 12 distinct weekly prints) so small-sample N/(N-1) inflation doesn't damp genuine tail jumps
                ddof_val = 1 if n_weeks >= 12 else 0
                std_w = distinct_vals.rolling(period, min_periods=min_p).std(ddof=ddof_val).replace(0.0, np.nan)
                z_w = ((distinct_vals - mean_w) / std_w).replace([np.inf, -np.inf], np.nan)
                cot_df[period_name] = z_w.reindex(cot_df.index).ffill()

            eff_stat_min = min(max(2, n_weeks), 10) if n_weeks >= 2 else 1
            mean_3y_w = distinct_vals.rolling(156, min_periods=eff_stat_min).mean()
            pct_3y_w = distinct_vals.rolling(156, min_periods=eff_stat_min).rank(pct=True) * 100.0
            cot_df["mean_3y"] = mean_3y_w.reindex(cot_df.index).ffill()
            cot_df["percentile_3y"] = pct_3y_w.reindex(cot_df.index).ffill()
            result[ccy] = cot_df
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
        selected = [
            commodity
            for commodity in commodities
            if commodity in COMMODITY_COT_TICKERS
        ]
        symbols = tuple(
            COMMODITY_COT_TICKERS[commodity]["net_long"]
            for commodity in selected
        )
        if not symbols:
            return {}
        try:
            history = _canonical_close_history(
                symbols, start, end, data_access=self._data_access
            )
        except Exception as exc:
            logger.error(
                "[positioning] Canonical commodity COT history unavailable: %s",
                exc,
            )
            return {}

        result = {}
        for commodity in selected:
            symbol = COMMODITY_COT_TICKERS[commodity]["net_long"]
            if symbol not in history.columns:
                logger.warning(
                    "[positioning] Missing canonical commodity COT data for %s",
                    commodity,
                )
                continue
            cot_df = history.loc[:, [symbol]].rename(
                columns={symbol: "net_contracts"}
            )
            cot_df = cot_df.ffill().dropna(subset=["net_contracts"])
            if cot_df.empty:
                continue
            # Compute true WoW change across distinct weekly CFTC releases (avoids 0 from daily ffill duplicates)
            net_s = cot_df["net_contracts"]
            distinct_mask = net_s.ne(net_s.shift(1))
            distinct_vals = net_s[distinct_mask]
            wow_distinct = distinct_vals.diff()
            cot_df["weekly_change"] = wow_distinct.reindex(cot_df.index).ffill().fillna(0.0)

            # Rolling Z-scores over distinct weekly CFTC releases when sparse
            win_1y = 52
            win_3y = 156
            for period_name, period in (("zscore_1y", win_1y), ("zscore_3y", win_3y)):
                min_p = min(max(2, len(distinct_vals)), max(12, period // 3)) if len(distinct_vals) >= 2 else 2
                mean = distinct_vals.rolling(period, min_periods=min_p).mean()
                std = distinct_vals.rolling(period, min_periods=min_p).std().replace(0.0, np.nan)
                z_dist = ((distinct_vals - mean) / std).replace([np.inf, -np.inf], np.nan)
                cot_df[period_name] = z_dist.reindex(cot_df.index).ffill()
            result[commodity] = cot_df
        return result

    # â”€â”€â”€ Positioning Snapshots â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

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

            z1y = pd.to_numeric(latest.get("zscore_1y"), errors="coerce")
            z3y = pd.to_numeric(latest.get("zscore_3y"), errors="coerce")
            total_oi = pd.to_numeric(latest.get("total_oi"), errors="coerce")
            net_pct_oi = pd.to_numeric(latest.get("net_pct_oi"), errors="coerce")
            net_contracts = pd.to_numeric(
                latest.get("net_contracts"), errors="coerce"
            )
            if (
                (pd.isna(z1y) and pd.isna(z3y))
                or pd.isna(total_oi)
                or pd.isna(net_pct_oi)
                or pd.isna(net_contracts)
            ):
                logger.warning(
                    "[positioning] Incomplete latest positioning metrics for %s",
                    ccy,
                )
                continue
            z = z3y if not pd.isna(z3y) else z1y
            net_val = float(net_contracts)

            # Determine Z-score tier and disambiguate sign vs level disagreement
            if z >= ZSCORE_THRESHOLDS["extreme_long"]:
                squeeze_risk = "HIGH"
                signal = (
                    "SHORT COVERING (+Z, Net Short)"
                    if net_val < 0
                    else "EXTREME LONG"
                )
            elif z >= ZSCORE_THRESHOLDS["crowded_long"]:
                squeeze_risk = "MODERATE"
                signal = (
                    "SHORT COVERING (+Z, Net Short)"
                    if net_val < 0
                    else "CROWDED LONG"
                )
            elif z <= ZSCORE_THRESHOLDS["extreme_short"]:
                squeeze_risk = "HIGH"
                signal = (
                    "LONG UNWIND (-Z, Net Long)"
                    if net_val > 0
                    else "EXTREME SHORT"
                )
            elif z <= ZSCORE_THRESHOLDS["crowded_short"]:
                squeeze_risk = "MODERATE"
                signal = (
                    "LONG UNWIND (-Z, Net Long)"
                    if net_val > 0
                    else "CROWDED SHORT"
                )
            else:
                signal = "NEUTRAL"
                squeeze_risk = "LOW"

            snap_date = (
                df.index[-1].date() if hasattr(df.index[-1], "date") else df.index[-1]
            )
            uniq = df["net_contracts"].loc[
                df["net_contracts"].ne(df["net_contracts"].shift(1))
            ]
            if len(uniq) >= 2:
                wow_val = float(uniq.iloc[-1] - uniq.iloc[-2])
                u_last = uniq.index[-1]
                report_date_str = str(
                    u_last.date() if hasattr(u_last, "date") else u_last
                )
            else:
                wow_val = (
                    float(latest["weekly_change"])
                    if not pd.isna(latest.get("weekly_change"))
                    else float("nan")
                )
                report_date_str = str(snap_date)

            mean_3y_val = pd.to_numeric(latest.get("mean_3y"), errors="coerce")
            pct_3y_val = pd.to_numeric(latest.get("percentile_3y"), errors="coerce")
            if pd.isna(mean_3y_val):
                mean_3y_val = float(df["net_contracts"].mean())
            if pd.isna(pct_3y_val):
                pct_3y_val = float((df["net_contracts"] <= net_val).mean() * 100.0)

            snapshots.append(PositioningSnapshot(
                asset=ccy,
                ccy_pair=info["ccy_pair"],
                date=snap_date,
                net_contracts=net_val,
                total_oi=float(total_oi),
                net_as_pct_oi=float(net_pct_oi),
                zscore_1y=float(z1y) if not pd.isna(z1y) else float("nan"),
                zscore_3y=float(z3y) if not pd.isna(z3y) else float("nan"),
                squeeze_risk=squeeze_risk,
                signal=signal,
                weekly_change=wow_val,
                mean_3y=float(mean_3y_val),
                percentile_3y=float(pct_3y_val),
                report_date=report_date_str,
                history_points=int(df["net_contracts"].nunique()),
            ))

        # Sort by absolute Z-score descending (most crowded first)
        snapshots.sort(
            key=lambda s: abs(s.zscore_3y if not pd.isna(s.zscore_3y) else s.zscore_1y),
            reverse=True,
        )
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
                "Report Date": s.report_date or str(s.date),
                "Net Contracts": s.net_contracts,
                "Net % OI": round(s.net_as_pct_oi, 1),
                "3Y Mean": round(s.mean_3y, 0),
                "3Y %ile": round(s.percentile_3y, 1),
                "Z-Score (1Y)": round(s.zscore_1y, 2),
                "Z-Score (3Y)": round(s.zscore_3y, 2),
                "WoW Change": s.weekly_change,
                "Signal": s.signal,
                "Squeeze Risk": s.squeeze_risk,
            })

        return pd.DataFrame(rows)

    def get_commodity_positioning(self, lookback_days: int = 1095) -> tuple[pd.DataFrame, Dict[str, pd.DataFrame]]:
        """
        Compute live Commodity CFTC Disaggregated COT (Managed Money Net Long) positioning summary
        and multi-year historical series aligned with underlying commodity prices.
        """
        cot_map = self.fetch_commodity_cot(lookback_days=lookback_days)
        if not cot_map:
            return pd.DataFrame(), {}

        # Fetch aligned front-month/spot prices in one batch
        px_syms = tuple(sorted({info["spot_ticker"] for info in COMMODITY_COT_TICKERS.values()}))
        end = _dt.datetime.now()
        start = end - _dt.timedelta(days=lookback_days)
        try:
            px_hist = _canonical_close_history(px_syms, start, end, data_access=self._data_access)
        except Exception:
            px_hist = pd.DataFrame()

        summary_rows = []
        enriched_histories: Dict[str, pd.DataFrame] = {}

        for commodity, df in cot_map.items():
            if df.empty:
                continue
            info = COMMODITY_COT_TICKERS[commodity]
            df = df.copy()
            spot_sym = info["spot_ticker"]
            if not px_hist.empty and spot_sym in px_hist.columns:
                df["price"] = px_hist[spot_sym].reindex(df.index).ffill()
            enriched_histories[commodity] = df

            latest = df.iloc[-1]
            net_val = float(latest["net_contracts"])
            wow_val = float(latest["weekly_change"]) if pd.notna(latest.get("weekly_change")) else 0.0
            z1 = float(latest["zscore_1y"]) if pd.notna(latest.get("zscore_1y")) else 0.0
            z3 = float(latest["zscore_3y"]) if pd.notna(latest.get("zscore_3y")) else z1
            series_net = df["net_contracts"].dropna()
            pct_3y = float((series_net <= net_val).mean() * 100.0) if not series_net.empty else 50.0

            if z3 >= ZSCORE_THRESHOLDS["extreme_long"]:
                sig = "EXTREME LONG"
            elif z3 >= ZSCORE_THRESHOLDS["crowded_long"]:
                sig = "CROWDED LONG"
            elif z3 <= ZSCORE_THRESHOLDS["extreme_short"]:
                sig = "EXTREME SHORT"
            elif z3 <= ZSCORE_THRESHOLDS["crowded_short"]:
                sig = "CROWDED SHORT"
            else:
                sig = "NEUTRAL"

            last_idx = df.index[-1]
            as_of = last_idx.date().isoformat() if hasattr(last_idx, "date") else str(last_idx)[:10]
            summary_rows.append({
                "Commodity": commodity,
                "COT Ticker": info["net_long"],
                "Contract": info["oi"],
                "As Of": as_of,
                "Net Managed Money": int(round(net_val)),
                "WoW Change": int(round(wow_val)),
                "1Y Z-Score": round(z1, 2),
                "3Y Z-Score": round(z3, 2),
                "3Y %ile": round(pct_3y, 1),
                "Crowding Signal": sig,
            })

        summary_df = pd.DataFrame(summary_rows)
        if not summary_df.empty:
            summary_df = summary_df.sort_values("3Y Z-Score", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)
        return summary_df, enriched_histories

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

    # â”€â”€â”€ Dealer Gamma Exposure Proxy â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    def get_gamma_exposure(self, currencies: List[str] = None,
                           lookback_days: int = 365) -> List[GammaExposure]:
        """
        Estimate dealer gamma exposure using:
            GEX_proxy = OI * Spot^2 * ATM_Vol * sqrt(T)
        
        Where T = 1/12 (1-month options horizon).
        
        High gamma = dealers are long gamma â†’ price will be pinned (mean-reverting).
        Low gamma = dealers are short gamma â†’ price will accelerate (trending).
        """
        if currencies is None:
            currencies = list(COT_TICKERS.keys())

        start = _dt.datetime.now() - _dt.timedelta(days=lookback_days)
        end = _dt.datetime.now()

        selected = [c for c in currencies if c in COT_TICKERS]
        if not selected:
            return []

        results = []
        T = 1.0 / 12.0  # 1-month horizon

        # Lazy-loaded canonical fallback caches (populated once if dataset unavailable)
        fallback_prices: Optional[pd.DataFrame] = None
        fallback_iv_1m: Optional[pd.DataFrame] = None
        fallback_attempted = False

        def _ensure_canonical_fallback() -> None:
            nonlocal fallback_prices, fallback_iv_1m, fallback_attempted
            if fallback_attempted:
                return
            fallback_attempted = True
            syms: List[str] = []
            for c in selected:
                info = COT_TICKERS[c]
                syms.append(f"{info['ccy_pair']} Curncy")
                syms.append(info["oi"])
            try:
                fallback_prices = _canonical_close_history(
                    syms, start - _dt.timedelta(days=45), end, data_access=self._data_access
                )
            except Exception:
                frames = []
                for sym in syms:
                    try:
                        h = _canonical_close_history(
                            [sym], start - _dt.timedelta(days=45), end, data_access=self._data_access
                        )
                        if h is not None and not h.empty:
                            frames.append(h)
                    except Exception:
                        continue
                fallback_prices = pd.concat(frames, axis=1) if frames else pd.DataFrame()
            try:
                from src.risk.vol_analyzer import VolAnalyzer

                pairs = [COT_TICKERS[c]["ccy_pair"] for c in selected]
                va = VolAnalyzer(data_access=self._data_access)
                iv_dict = va.fetch_implied_vol(
                    pairs, ["1M"], lookback=max(lookback_days + 90, 400)
                )
                if isinstance(iv_dict, dict):
                    fallback_iv_1m = iv_dict.get("1M")
            except Exception as exc:
                logger.warning("[positioning] VolAnalyzer fallback failed: %s", exc)
                fallback_iv_1m = pd.DataFrame()

        def _build_canonical_combined(ccy: str) -> pd.DataFrame:
            _ensure_canonical_fallback()
            if fallback_prices is None or fallback_prices.empty:
                return pd.DataFrame()
            info = COT_TICKERS[ccy]
            pair = info["ccy_pair"]
            oi_sym = info["oi"]
            spot_sym = f"{pair} Curncy"
            if oi_sym not in fallback_prices.columns or spot_sym not in fallback_prices.columns:
                return pd.DataFrame()
            oi_s = fallback_prices[oi_sym].dropna()
            spot_s = fallback_prices[spot_sym].dropna()
            if oi_s.empty or spot_s.empty:
                return pd.DataFrame()

            # Build daily grid clipped to the OI history window
            grid = oi_s.index.union(spot_s.index).sort_values()
            oi_aligned = oi_s.reindex(grid).ffill()
            spot_aligned = spot_s.reindex(grid).ffill()

            # Implied vol (1M) aligned to grid; fallback to 21d VRP proxy for missing pairs/tails
            vol_s = pd.Series(dtype=float)
            if isinstance(fallback_iv_1m, pd.DataFrame) and pair in fallback_iv_1m.columns:
                raw_iv = pd.to_numeric(fallback_iv_1m[pair], errors="coerce").dropna() / 100.0
                if not raw_iv.empty:
                    vol_s = raw_iv.reindex(grid).ffill()
            if vol_s.empty or vol_s.isna().all():
                log_ret = np.log(spot_aligned / spot_aligned.shift(1))
                rv = log_ret.rolling(21, min_periods=10).std() * np.sqrt(252.0)
                vol_s = (rv * 1.08 + 0.0015).bfill()
            elif vol_s.isna().any():
                log_ret = np.log(spot_aligned / spot_aligned.shift(1))
                rv_proxy = log_ret.rolling(21, min_periods=10).std() * np.sqrt(252.0) * 1.08 + 0.0015
                vol_s = vol_s.fillna(rv_proxy).bfill()

            comb = pd.DataFrame(
                {"oi": oi_aligned, "spot": spot_aligned, "vol": vol_s}
            ).loc[oi_s.index.min():]
            return comb.dropna()

        for ccy in selected:
            try:
                combined = pd.DataFrame()
                try:
                    frame = self._data_access.datasets.load(
                        "positioning.gamma.history",
                        filters={
                            "currency": ccy,
                            "start_date": start.date(),
                        },
                    ).require_usable()
                    required = (
                        "trade_date",
                        "open_interest",
                        "spot_price",
                        "atm_vol",
                    )
                    missing = sorted(set(required).difference(frame.columns))
                    if missing:
                        raise RuntimeError(
                            "Canonical gamma history is missing required columns: "
                            + ", ".join(missing)
                        )
                    combined = frame.loc[:, list(required)].copy()
                    combined["trade_date"] = pd.to_datetime(combined["trade_date"])
                    combined["oi"] = pd.to_numeric(
                        combined["open_interest"], errors="coerce"
                    )
                    combined["spot"] = pd.to_numeric(
                        combined["spot_price"], errors="coerce"
                    )
                    combined["vol"] = (
                        pd.to_numeric(combined["atm_vol"], errors="coerce") / 100.0
                    )
                    combined = (
                        combined.set_index("trade_date")
                        .sort_index()
                        .loc[:, ["oi", "spot", "vol"]]
                        .dropna()
                    )
                except Exception:
                    combined = _build_canonical_combined(ccy)

                if combined.empty:
                    continue

                # Gamma proxy: OI * spot^2 * vol * sqrt(T)
                combined["gamma_proxy"] = (
                    combined["oi"] * combined["spot"] ** 2 *
                    combined["vol"] * np.sqrt(T)
                )

                # Z-score of gamma proxy (adaptive min_periods when OI history < 60d)
                eff_min = 60 if len(combined) >= 60 else min(len(combined), 10)
                ma = combined["gamma_proxy"].rolling(252, min_periods=eff_min).mean()
                sd = combined["gamma_proxy"].rolling(252, min_periods=eff_min).std()
                combined["gamma_zscore"] = (
                    (combined["gamma_proxy"] - ma) / sd
                ).replace([np.inf, -np.inf], np.nan)

                latest = combined.iloc[-1]
                if pd.isna(latest["gamma_zscore"]):
                    logger.warning(
                        "[positioning] Insufficient gamma history for %s", ccy
                    )
                    continue
                gz = float(latest["gamma_zscore"])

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

    def get_commodity_positioning(self, lookback_days: int = 1095) -> tuple[pd.DataFrame, Dict[str, pd.DataFrame]]:
        """
        Compute live Commodity CFTC Disaggregated COT (Managed Money Net Long) positioning summary
        and multi-year historical series aligned with underlying commodity prices.
        """
        cot_map = self.fetch_commodity_cot(lookback_days=lookback_days)
        if not cot_map:
            return pd.DataFrame(), {}

        # Fetch aligned front-month/spot prices in one batch
        px_syms = tuple(sorted({info["spot_ticker"] for info in COMMODITY_COT_TICKERS.values()}))
        end = _dt.datetime.now()
        start = end - _dt.timedelta(days=lookback_days)
        try:
            px_hist = _canonical_close_history(px_syms, start, end, data_access=self._data_access)
        except Exception:
            px_hist = pd.DataFrame()

        summary_rows = []
        enriched_histories: Dict[str, pd.DataFrame] = {}

        for commodity, df in cot_map.items():
            if df.empty:
                continue
            info = COMMODITY_COT_TICKERS[commodity]
            df = df.copy()
            spot_sym = info["spot_ticker"]
            if not px_hist.empty and spot_sym in px_hist.columns:
                df["price"] = px_hist[spot_sym].reindex(df.index).ffill()
            enriched_histories[commodity] = df

            latest = df.iloc[-1]
            net_val = float(latest["net_contracts"])
            wow_val = float(latest["weekly_change"]) if pd.notna(latest.get("weekly_change")) else 0.0
            z1 = float(latest["zscore_1y"]) if pd.notna(latest.get("zscore_1y")) else 0.0
            z3 = float(latest["zscore_3y"]) if pd.notna(latest.get("zscore_3y")) else z1
            series_net = df["net_contracts"].dropna()
            pct_3y = float((series_net <= net_val).mean() * 100.0) if not series_net.empty else 50.0

            if z3 >= ZSCORE_THRESHOLDS["extreme_long"]:
                sig = "EXTREME LONG"
            elif z3 >= ZSCORE_THRESHOLDS["crowded_long"]:
                sig = "CROWDED LONG"
            elif z3 <= ZSCORE_THRESHOLDS["extreme_short"]:
                sig = "EXTREME SHORT"
            elif z3 <= ZSCORE_THRESHOLDS["crowded_short"]:
                sig = "CROWDED SHORT"
            else:
                sig = "NEUTRAL"

            last_idx = df.index[-1]
            as_of = last_idx.date().isoformat() if hasattr(last_idx, "date") else str(last_idx)[:10]
            summary_rows.append({
                "Commodity": commodity,
                "COT Ticker": info["net_long"],
                "Contract": info["oi"],
                "As Of": as_of,
                "Net Managed Money": int(round(net_val)),
                "WoW Change": int(round(wow_val)),
                "1Y Z-Score": round(z1, 2),
                "3Y Z-Score": round(z3, 2),
                "3Y %ile": round(pct_3y, 1),
                "Crowding Signal": sig,
            })

        summary_df = pd.DataFrame(summary_rows)
        if not summary_df.empty:
            summary_df = summary_df.sort_values("3Y Z-Score", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)
        return summary_df, enriched_histories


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
