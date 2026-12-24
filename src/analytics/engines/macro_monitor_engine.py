
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'data') and res.data is not None and not getattr(res.data, 'empty', True):
        return res.data
    if hasattr(res, 'require_usable'):
        try:
            return res.require_usable()
        except Exception:
            pass
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import pandas as pd
import numpy as np
import datetime as _dt
from typing import Any
from src.data import dao, unified_dao
from src.data.access import AccessPolicy
from src.risk.market_driver_engine import MarketDriverEngine

_CLOSE_HISTORY_CACHE: dict[tuple, tuple[float, pd.DataFrame]] = {}

def _load_close_history(
    symbols,
    start,
    end,
    *,
    data_access=None,
    policy=None,
    allow_ingest: bool = False,
) -> pd.DataFrame:
    """Load and pivot canonical close history via delta-first ensure_history (or explicit PIT policy)."""
    import time as _t
    _now = _t.time()
    cache_key = (tuple(sorted(symbols)), str(start), str(end))
    if data_access is None and cache_key in _CLOSE_HISTORY_CACHE:
        _ts, _cached_df = _CLOSE_HISTORY_CACHE[cache_key]
        if _now - _ts < 600:
            return _cached_df.copy()

    now_utc = _dt.datetime.now(_dt.timezone.utc)
    if data_access is not None:
        try:
            frame = _safe_data(data_access.market.history(symbols=tuple(symbols), start=start, end=end, fields=('close_price',), policy=policy, knowledge_cutoff=now_utc))
        except TypeError:
            frame = _safe_data(data_access.market.history(symbols=tuple(symbols), start=start, end=end, fields=('close_price',), policy=policy))
    else:
        frame = None
        try:
            from src.data.access.live_helpers import load_live_history
            dao_obj = data_access if data_access is not None else unified_dao
            if policy == AccessPolicy.BACKTEST:
                res = dao_obj.market.history(
                    symbols=tuple(symbols),
                    start=start,
                    end=end,
                    fields=('close_price',),
                    policy=AccessPolicy.BACKTEST,
                    knowledge_cutoff=now_utc,
                )
            else:
                res = load_live_history(
                    dao_obj,
                    symbols=tuple(symbols),
                    start=start,
                    end=end,
                    fields=('close_price',),
                    allow_ingest=allow_ingest,
                )
            frame = _safe_data(res)
        except Exception:
            frame = None

        # Fallback to local parquet only if DAO is completely unreachable
        if frame is None or frame.empty:
            from pathlib import Path
            p = Path("data/parquet/daily_prices.parquet")
            if p.exists():
                try:
                    start_d = start.date() if hasattr(start, "date") else (pd.to_datetime(start).date() if start is not None else None)
                    end_d = end.date() if hasattr(end, "date") else (pd.to_datetime(end).date() if end is not None else None)
                    parquet_filters = [("symbol", "in", list(symbols))]
                    if start_d is not None:
                        parquet_filters.append(("trade_date", ">=", start_d))
                    if end_d is not None:
                        parquet_filters.append(("trade_date", "<=", end_d))
                    frame = pd.read_parquet(
                        p,
                        columns=["trade_date", "symbol", "close_price"],
                        filters=parquet_filters,
                    )
                except Exception:
                    frame = None

    if frame is None or frame.empty:
        return pd.DataFrame()
    prices = pd.DataFrame()
    avail_cols = [s for s in symbols if s in frame.columns]
    if avail_cols:
        prices = frame.copy()
        prices.index = pd.to_datetime(prices.index)
        prices = prices.loc[:, avail_cols].apply(pd.to_numeric, errors='coerce').sort_index()
    else:
        from src.data.access.frame_utils import pivoted_to_long
        long_df = pivoted_to_long(frame)
        if not long_df.empty and {'trade_date', 'symbol', 'close_price'}.issubset(long_df.columns):
            piv = long_df.assign(trade_date=pd.to_datetime(long_df['trade_date'])).pivot_table(index='trade_date', columns='symbol', values='close_price', aggfunc='last').sort_index()
            avail = [s for s in symbols if s in piv.columns]
            if avail:
                prices = piv.loc[:, avail].apply(pd.to_numeric, errors='coerce')

    if data_access is None and not prices.empty:
        _CLOSE_HISTORY_CACHE[cache_key] = (_now, prices)
    return prices

class MacroMonitorEngine:
    CYCLE_COUNTRY_CONTEXT = {'US': {'label': 'United States', 'policy_label': 'Fed funds futures', 'proxy_prefix': 'US/global'}, 'CN': {'label': 'China', 'policy_label': 'China proxy policy', 'proxy_prefix': 'China proxy'}, 'EZ': {'label': 'Eurozone', 'policy_label': 'Eurozone proxy policy', 'proxy_prefix': 'Eurozone proxy'}, 'JP': {'label': 'Japan', 'policy_label': 'Japan proxy policy', 'proxy_prefix': 'Japan proxy'}, 'UK': {'label': 'United Kingdom', 'policy_label': 'UK proxy policy', 'proxy_prefix': 'UK proxy'}, 'HK': {'label': 'Hong Kong', 'policy_label': 'Hong Kong proxy policy', 'proxy_prefix': 'Hong Kong proxy'}, 'GLOBAL': {'label': 'Global', 'policy_label': 'Global proxy policy', 'proxy_prefix': 'Global proxy'}}
    CYCLE_SUMMARY_COLUMNS = ['Country', 'Cycle', 'Score', 'Phase', 'Direction', 'Key Evidence', 'Market Bias', 'Confidence']

    @staticmethod
    def get_cycle_country_options() -> list[dict[str, str]]:
        return [{'label': 'United States', 'value': 'US'}, {'label': 'China', 'value': 'CN'}, {'label': 'Eurozone', 'value': 'EZ'}, {'label': 'Japan', 'value': 'JP'}, {'label': 'United Kingdom', 'value': 'UK'}, {'label': 'Hong Kong', 'value': 'HK'}, {'label': 'Global', 'value': 'GLOBAL'}]

    @staticmethod
    def _country_context(country_code: str | None) -> dict[str, str]:
        code = (country_code or 'US').upper()
        return MacroMonitorEngine.CYCLE_COUNTRY_CONTEXT.get(code, MacroMonitorEngine.CYCLE_COUNTRY_CONTEXT['US'])

    _cached_ff: pd.DataFrame | None = None
    _cached_inf: pd.DataFrame | None = None
    _cached_dislocations: list[dict[str, Any]] | None = None
    _cached_regime: dict[int, pd.DataFrame] = {}
    _cached_fci: dict[int, pd.DataFrame] = {}
    _cached_cycle: dict[tuple, dict[str, pd.DataFrame]] = {}

    @classmethod
    def compute_cross_asset_dislocations(cls, lookback_days: int = 180, *, data_access=None) -> list[dict[str, Any]]:
        """
        Scan cross-asset market factors (Rates 2s10s, 10Y Breakeven, Copper/Gold ratio,
        Global PMI nowcast, HY credit spreads, DXY FX, VIX, and Asian forward baskets)
        to detect top statistical dislocations across 8 key institutional pillars.
        """
        if data_access is None and cls._cached_dislocations is not None:
            return list(cls._cached_dislocations)

        end_date = _dt.date.today()
        start_date = end_date - _dt.timedelta(days=lookback_days + 60)
        symbols = ['USGG2YR Index', 'USGG10YR Index', 'HYG US Equity', 'SPX Index', 'DXY Curncy', 'VIX Index', 'HG1 Comdty', 'XAU Curncy', 'USGGBE10 Index']

        dislocations = []
        try:
            prices = _load_close_history(symbols, start_date, end_date, data_access=data_access)
            if not prices.empty and len(prices) >= 10:
                # 1. US 2s10s Yield Curve Slope
                col_2y = 'USGG2YR Index' if 'USGG2YR Index' in prices.columns else ('USGG2YR Curncy' if 'USGG2YR Curncy' in prices.columns else None)
                col_10y = 'USGG10YR Index' if 'USGG10YR Index' in prices.columns else ('USGG10YR Curncy' if 'USGG10YR Curncy' in prices.columns else None)
                if col_2y and col_10y:
                    s2 = prices[col_2y].dropna()
                    s10 = prices[col_10y].dropna()
                    if not s2.empty and not s10.empty:
                        comb = pd.DataFrame({'2y': s2, '10y': s10}).ffill().dropna()
                        if not comb.empty:
                            curve_slope = (comb['10y'] - comb['2y']) * 100.0  # in bps
                            curr_slope = float(curve_slope.iloc[-1])
                            roll_mean = curve_slope.rolling(120, min_periods=min(30, len(curve_slope))).mean().dropna()
                            roll_std = curve_slope.rolling(120, min_periods=min(30, len(curve_slope))).std().dropna()
                            mean_s = float(roll_mean.iloc[-1]) if not roll_mean.empty else float(curve_slope.mean())
                            std_s = float(roll_std.iloc[-1]) if not roll_std.empty else float(curve_slope.std())
                            z_slope = (curr_slope - mean_s) / std_s if std_s > 1e-4 else 0.0

                            if not np.isnan(curr_slope) and not np.isnan(z_slope):
                                dislocations.append({
                                    "theme": "Rates Curve",
                                    "asset": "US 2s10s Spread",
                                    "current_val": f"{curr_slope:+.1f} bps",
                                    "z_score": round(z_slope, 2),
                                    "direction": "Steepening" if z_slope > 0 else "Flattening / Inversion",
                                    "status": "Extended Steepener" if z_slope >= 1.5 else ("Inversion Extreme" if z_slope <= -1.5 else "Normal Drift"),
                                    "catalyst": "Fed easing expectations vs long-end term premium supply absorption."
                                })

                # 2. US 10Y Breakeven Inflation Rate
                col_be = 'USGGBE10 Index' if 'USGGBE10 Index' in prices.columns else ('USGGBE10' if 'USGGBE10' in prices.columns else None)
                if col_be:
                    be = prices[col_be].dropna()
                    if not be.empty:
                        curr_be = float(be.iloc[-1])
                        roll_mean = be.rolling(120, min_periods=min(30, len(be))).mean().dropna()
                        roll_std = be.rolling(120, min_periods=min(30, len(be))).std().dropna()
                        mean_be = float(roll_mean.iloc[-1]) if not roll_mean.empty else float(be.mean())
                        std_be = float(roll_std.iloc[-1]) if not roll_std.empty else float(be.std())
                        z_be = (curr_be - mean_be) / std_be if std_be > 1e-4 else 0.0

                        if not np.isnan(curr_be) and not np.isnan(z_be):
                            dislocations.append({
                                "theme": "Inflation",
                                "asset": "US 10Y Breakeven",
                                "current_val": f"{curr_be:.2f}%",
                                "z_score": round(z_be, 2),
                                "direction": "Inflation Re-acceleration" if z_be > 0 else "Disinflationary Drift",
                                "status": "Inflation Unanchoring Risk" if z_be >= 1.5 else (
                                    "Deflationary Drag" if z_be <= -1.5 else (
                                        "Elevated Pricing Pressures" if z_be >= 0.8 else (
                                            "Sub-Target Softening" if z_be <= -0.8 else "Well-Anchored"
                                        )
                                    )
                                ),
                                "catalyst": "Fed 2% inflation target credibility, energy commodity pass-through, and fiscal term premium."
                            })

                # 3. Copper / Gold Ratio (Growth Proxy)
                col_hg = 'HG1 Comdty' if 'HG1 Comdty' in prices.columns else ('HG1' if 'HG1' in prices.columns else None)
                col_xau = 'XAU Curncy' if 'XAU Curncy' in prices.columns else ('XAU' if 'XAU' in prices.columns else ('GOLD' if 'GOLD' in prices.columns else None))
                z_cg = 0.0
                if col_hg and col_xau:
                    hg = prices[col_hg].dropna()
                    xau = prices[col_xau].dropna()
                    if not hg.empty and not xau.empty:
                        cg_comb = pd.DataFrame({'hg': hg, 'xau': xau}).ffill().dropna()
                        if not cg_comb.empty:
                            cg_ratio = (cg_comb['hg'] / cg_comb['xau']) * 1000.0
                            curr_cg = float(cg_ratio.iloc[-1])
                            roll_mean = cg_ratio.rolling(120, min_periods=min(30, len(cg_ratio))).mean().dropna()
                            roll_std = cg_ratio.rolling(120, min_periods=min(30, len(cg_ratio))).std().dropna()
                            mean_cg = float(roll_mean.iloc[-1]) if not roll_mean.empty else float(cg_ratio.mean())
                            std_cg = float(roll_std.iloc[-1]) if not roll_std.empty else float(cg_ratio.std())
                            z_cg = (curr_cg - mean_cg) / std_cg if std_cg > 1e-4 else 0.0

                            if not np.isnan(curr_cg) and not np.isnan(z_cg):
                                dislocations.append({
                                    "theme": "Growth Proxy",
                                    "asset": "Copper / Gold Ratio",
                                    "current_val": f"{curr_cg:.2f}",
                                    "z_score": round(z_cg, 2),
                                    "direction": "Reflation / Cyclical Expansion" if z_cg > 0 else "Growth Slowdown / Safe Haven Demand",
                                    "status": "Reflation Momentum" if z_cg >= 1.5 else (
                                        "Growth Contraction Alert" if z_cg <= -1.5 else (
                                            "Cyclical Expansion" if z_cg >= 0.8 else (
                                                "Defensive Rotation" if z_cg <= -0.8 else "Balanced Growth"
                                            )
                                        )
                                    ),
                                    "catalyst": "Global manufacturing PMIs and copper supply vs real-rate-driven gold positioning."
                                })

                # 4. High Yield Credit Risk Premium (HYG proxy)
                col_hyg = 'HYG US Equity' if 'HYG US Equity' in prices.columns else ('HYG' if 'HYG' in prices.columns else None)
                z_hyg = 0.0
                if col_hyg:
                    hyg = prices[col_hyg].dropna()
                    if not hyg.empty:
                        curr_hyg = float(hyg.iloc[-1])
                        roll_mean = hyg.rolling(120, min_periods=min(30, len(hyg))).mean().dropna()
                        roll_std = hyg.rolling(120, min_periods=min(30, len(hyg))).std().dropna()
                        mean_h = float(roll_mean.iloc[-1]) if not roll_mean.empty else float(hyg.mean())
                        std_h = float(roll_std.iloc[-1]) if not roll_std.empty else float(hyg.std())
                        z_hyg = (curr_hyg - mean_h) / std_h if std_h > 1e-4 else 0.0

                        if not np.isnan(curr_hyg) and not np.isnan(z_hyg):
                            dislocations.append({
                                "theme": "Credit Spread",
                                "asset": "HY Corporate Credit (HYG)",
                                "current_val": f"${curr_hyg:.2f}",
                                "z_score": round(z_hyg, 2),
                                "direction": "Spread Tightening" if z_hyg > 0 else "Spread Widening",
                                "status": "Rich Valuations" if z_hyg >= 1.5 else ("Distress Widening" if z_hyg <= -1.5 else "Fair Value"),
                                "catalyst": "Corporate refinancing window and liquid default rate expectations."
                            })

                # 5. Market-Implied Global Manufacturing PMI Nowcast
                col_spx = 'SPX Index' if 'SPX Index' in prices.columns else ('SPX' if 'SPX' in prices.columns else ('.SPX' if '.SPX' in prices.columns else None))
                z_spx = 0.0
                if col_spx:
                    spx = prices[col_spx].dropna()
                    if len(spx) >= 20:
                        lookback_ret = min(63, len(spx) - 1)
                        spx_ret = spx.pct_change(lookback_ret).dropna()
                        if not spx_ret.empty:
                            curr_spx_ret = float(spx_ret.iloc[-1])
                            roll_mean_spx = spx_ret.rolling(120, min_periods=min(10, len(spx_ret))).mean().dropna()
                            roll_std_spx = spx_ret.rolling(120, min_periods=min(10, len(spx_ret))).std().dropna()
                            mean_spx = float(roll_mean_spx.iloc[-1]) if not roll_mean_spx.empty else float(spx_ret.mean())
                            std_spx = float(roll_std_spx.iloc[-1]) if not roll_std_spx.empty else float(spx_ret.std())
                            z_spx = (curr_spx_ret - mean_spx) / std_spx if std_spx > 1e-4 else 0.0

                z_credit = z_hyg if not np.isnan(z_hyg) else 0.0
                z_growth = 0.5 * z_cg + 0.3 * z_spx + 0.2 * z_credit
                curr_pmi = min(65.0, max(35.0, 50.0 + 3.2 * z_growth))

                if not np.isnan(curr_pmi) and not np.isnan(z_growth):
                    dislocations.append({
                        "theme": "Global PMI",
                        "asset": "Market-Implied Growth Proxy (PMI-eq.)",
                        "current_val": f"{curr_pmi:.1f}",
                        "z_score": round(z_growth, 2),
                        "direction": "Expansionary Tailwind" if curr_pmi >= 50.0 else "Contractionary Headwind",
                        "status": "Accelerating Expansion" if curr_pmi >= 53.0 else (
                            "Industrial Recession Alert" if curr_pmi <= 47.0 else (
                                "Moderate Expansion" if curr_pmi >= 50.0 else "Mild Contraction"
                            )
                        ),
                        "catalyst": "Cyclical manufacturing new orders, global supply chain lead times, and industrial trade velocity."
                    })

                # 6. Trade-Weighted US Dollar Index (DXY)
                col_dxy = 'DXY Curncy' if 'DXY Curncy' in prices.columns else ('DXY Index' if 'DXY Index' in prices.columns else ('DXY' if 'DXY' in prices.columns else None))
                if col_dxy:
                    dxy = prices[col_dxy].dropna()
                    if not dxy.empty:
                        curr_dxy = float(dxy.iloc[-1])
                        roll_mean = dxy.rolling(120, min_periods=min(30, len(dxy))).mean().dropna()
                        roll_std = dxy.rolling(120, min_periods=min(30, len(dxy))).std().dropna()
                        mean_d = float(roll_mean.iloc[-1]) if not roll_mean.empty else float(dxy.mean())
                        std_d = float(roll_std.iloc[-1]) if not roll_std.empty else float(dxy.std())
                        z_dxy = (curr_dxy - mean_d) / std_d if std_d > 1e-4 else 0.0

                        if not np.isnan(curr_dxy) and not np.isnan(z_dxy):
                            dislocations.append({
                                "theme": "Macro FX",
                                "asset": "US Dollar Index (DXY)",
                                "current_val": f"{curr_dxy:.2f}",
                                "z_score": round(z_dxy, 2),
                                "direction": "Dollar Strengthening" if z_dxy > 0 else "Dollar Softening",
                                "status": "Overbought Dollar" if z_dxy >= 1.5 else ("Undervalued Dollar" if z_dxy <= -1.5 else "Rangebound"),
                                "catalyst": "US-G10 growth differential and global safe-haven liquidity demand."
                            })

                # 7. Volatility Regime (VIX Index)
                col_vix = 'VIX Index' if 'VIX Index' in prices.columns else ('.VIX' if '.VIX' in prices.columns else ('VIX' if 'VIX' in prices.columns else None))
                if col_vix:
                    vix = prices[col_vix].dropna()
                    if not vix.empty:
                        curr_vix = float(vix.iloc[-1])
                        roll_mean = vix.rolling(120, min_periods=min(30, len(vix))).mean().dropna()
                        roll_std = vix.rolling(120, min_periods=min(30, len(vix))).std().dropna()
                        mean_v = float(roll_mean.iloc[-1]) if not roll_mean.empty else float(vix.mean())
                        std_v = float(roll_std.iloc[-1]) if not roll_std.empty else float(vix.std())
                        z_vix = (curr_vix - mean_v) / std_v if std_v > 1e-4 else 0.0

                        if not np.isnan(curr_vix) and not np.isnan(z_vix):
                            dislocations.append({
                                "theme": "Equity Volatility",
                                "asset": "CBOE VIX Index",
                                "current_val": f"{curr_vix:.2f}",
                                "z_score": round(z_vix, 2),
                                "direction": "Vol Spike" if z_vix > 0 else "Vol Compression",
                                "status": "Elevated Fear" if z_vix >= 1.5 else ("Complacency" if z_vix <= -1.5 else "Neutral"),
                                "catalyst": "Systematic gamma hedging and event risk hedging ahead of FOMC."
                            })

            # 8. Asian FX Geometric Forward Basket (Top Dislocation between THB & SGD)
            from src.analytics.engines.currency_basket_engine import CurrencyBasketEngine
            asian_candidates = []
            for b_key in ['THB', 'SGD']:
                try:
                    ts = CurrencyBasketEngine.compute_forward_basket_timeseries(basket_key=b_key, tenor='6M', lookback_days=180)
                    if ts and 'range_stats' in ts:
                        r_stats = ts['range_stats']
                        z_b = float(r_stats.get('z_score', 0.0))
                        curr_b = float(r_stats.get('current', 0.0))
                        if not np.isnan(z_b) and not np.isnan(curr_b):
                            asian_candidates.append({
                                "theme": "Asian Basket",
                                "asset": f"{b_key} 6M Forward Basket",
                                "current_val": f"{curr_b:.2f}",
                                "z_score": round(z_b, 2),
                                "direction": "Undervalued / Oversold" if z_b < 0 else "Overbought / Extended",
                                "status": "Deep Value Reversal" if z_b <= -1.2 else ("Overextended" if z_b >= 1.2 else "Fair Value"),
                                "catalyst": f"Trade-weighted basket divergence and {b_key} central bank policy stance."
                            })
                except Exception:
                    pass
            if asian_candidates:
                top_basket = max(asian_candidates, key=lambda x: abs(x["z_score"]))
                dislocations.append(top_basket)

        except Exception:
            pass

        # Defensive cleanup: exclude any item with NaN z_score or containing 'nan'
        clean_dislocations = []
        for d in dislocations:
            z = d.get("z_score")
            val_str = str(d.get("current_val", "")).lower()
            if z is not None and not np.isnan(z) and "nan" not in val_str and val_str != "":
                clean_dislocations.append(d)

        clean_dislocations.sort(key=lambda item: abs(item["z_score"]), reverse=True)
        if data_access is None and clean_dislocations:
            cls._cached_dislocations = clean_dislocations
        return clean_dislocations

    @staticmethod
    def _clip_score(value: float) -> float:
        try:
            return round(max(-2.0, min(2.0, float(value))), 2)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _direction(series: pd.Series) -> str:
        clean = pd.to_numeric(series, errors='coerce').dropna()
        if len(clean) < 2:
            return 'Stable'
        change = clean.iloc[-1] - clean.iloc[max(0, len(clean) - 21)]
        if change > 0.1:
            return 'Easing'
        if change < -0.1:
            return 'Tightening'
        return 'Stable'

    @staticmethod
    def _score_phase(score: float) -> str:
        if score >= 0.75:
            return 'Supportive'
        if score <= -0.75:
            return 'Tightening'
        return 'Neutral'

    @staticmethod
    def _market_bias(score: float) -> str:
        if score >= 0.75:
            return 'Risk-on tailwind'
        if score <= -0.75:
            return 'Risk-off headwind'
        return 'Mixed / watch transitions'

    @staticmethod
    def _empty_cycle_map() -> dict[str, pd.DataFrame]:
        return {'summary': pd.DataFrame(columns=MacroMonitorEngine.CYCLE_SUMMARY_COLUMNS), 'history': pd.DataFrame()}

    @staticmethod
    def _rolling_series_z(series: pd.Series, window: int = 252) -> pd.Series:
        s = pd.to_numeric(series, errors='coerce')
        min_p = min(30, max(10, int(s.notna().sum()) // 4))
        mu = s.rolling(window, min_periods=min_p).mean()
        sd = s.rolling(window, min_periods=min_p).std().replace(0.0, np.nan)
        return ((s - mu) / sd).replace([np.inf, -np.inf], np.nan).clip(-3.0, 3.0).fillna(0.0)

    @staticmethod
    def _valid_col_series(mkt: pd.DataFrame, col: str, min_obs: int = 10) -> pd.Series | None:
        if mkt is None or mkt.empty or col not in mkt.columns:
            return None
        s = pd.to_numeric(mkt[col], errors='coerce').replace([np.inf, -np.inf], np.nan)
        if int(s.notna().sum()) < min_obs:
            return None
        return s

    @staticmethod
    def _align_z_level(
        series: pd.Series | None,
        target_index: pd.Index,
        *,
        window: int = 252,
        sign: float = 1.0,
    ) -> pd.Series | None:
        if series is None or int(series.notna().sum()) < 10:
            return None
        z = sign * MacroMonitorEngine._rolling_series_z(series, window=window)
        return z.reindex(target_index).ffill().fillna(0.0)

    @staticmethod
    def _align_z_pct_change(
        series: pd.Series | None,
        periods: int,
        target_index: pd.Index,
        *,
        window: int = 252,
        sign: float = 1.0,
    ) -> pd.Series | None:
        if series is None or int(series.notna().sum()) < max(10, periods + 5):
            return None
        chg = series.ffill().pct_change(periods, fill_method=None).replace([np.inf, -np.inf], np.nan)
        if int(chg.notna().sum()) < 10:
            return None
        z = sign * MacroMonitorEngine._rolling_series_z(chg, window=window)
        return z.reindex(target_index).ffill().fillna(0.0)

    @staticmethod
    def _align_z_diff(
        series: pd.Series | None,
        periods: int,
        target_index: pd.Index,
        *,
        window: int = 252,
        sign: float = 1.0,
    ) -> pd.Series | None:
        if series is None or int(series.notna().sum()) < max(10, periods + 5):
            return None
        diff = series.ffill().diff(periods).replace([np.inf, -np.inf], np.nan)
        if int(diff.notna().sum()) < 10:
            return None
        z = sign * MacroMonitorEngine._rolling_series_z(diff, window=window)
        return z.reindex(target_index).ffill().fillna(0.0)

    @staticmethod
    def _align_nfci_score(series: pd.Series | None, target_index: pd.Index) -> pd.Series | None:
        """Standardize Chicago Fed NFCI / subindex (already mean-0/std-1 where positive = tighter)."""
        if series is None or int(series.notna().sum()) < 10:
            return None
        lvl = (-series.ffill()).clip(-2.5, 2.5).reindex(target_index).ffill().fillna(0.0)
        z = MacroMonitorEngine._align_z_level(series, target_index, sign=-1.0)
        if z is None:
            return lvl.clip(-2.0, 2.0)
        return (0.5 * lvl + 0.5 * z).clip(-2.0, 2.0)

    @staticmethod
    def _blend_weighted_signals(
        components: list[tuple[str, float, pd.Series | None]],
        target_index: pd.Index,
    ) -> tuple[pd.Series | None, list[str]]:
        active = [
            (label, float(weight), ser.reindex(target_index).ffill().fillna(0.0))
            for label, weight, ser in components
            if ser is not None and weight > 0.0
        ]
        if not active:
            return None, []
        total_w = sum(w for _, w, _ in active)
        blended = pd.Series(0.0, index=target_index, dtype=float)
        for _, w, ser in active:
            blended = blended + (w / total_w) * ser
        return blended.clip(-2.0, 2.0), [label for label, _, _ in active]

    @staticmethod
    def _fmt_latest(series: pd.Series | None, fmt: str = '{:.2f}') -> str:
        if series is None:
            return ''
        clean = pd.to_numeric(series, errors='coerce').dropna()
        if clean.empty:
            return ''
        try:
            return fmt.format(float(clean.iloc[-1]))
        except Exception:
            return ''

    @staticmethod
    def _confidence_from_count(primary_count: int, *, has_secondary: bool = False) -> str:
        if primary_count >= 2:
            return 'High'
        if primary_count == 1 or has_secondary:
            return 'Medium'
        return 'Low'

    @staticmethod
    def build_cycle_map(
        fci_df: pd.DataFrame,
        regime_df: pd.DataFrame,
        ff_df: pd.DataFrame | None = None,
        country_code: str = 'US',
        country_market_df: pd.DataFrame | None = None,
    ) -> dict[str, pd.DataFrame]:
        """Build an orthogonal Howard Marks-style 7-pillar cycle map grounded in macro, rates, credit, liquidity, valuation, and multi-asset vol/breadth."""
        if fci_df is None or fci_df.empty:
            return MacroMonitorEngine._empty_cycle_map()

        country = MacroMonitorEngine._country_context(country_code)
        cc = (country_code or 'US').upper()
        fci = fci_df.copy()
        for col in ['FCI', 'Short_Rates_Contrib', 'Long_Rates_Contrib', 'Credit_Contrib', 'Equity_Contrib', 'FX_Contrib']:
            if col not in fci:
                fci[col] = 0.0
            fci[col] = pd.to_numeric(fci[col], errors='coerce').fillna(0.0)

        idx = fci.index
        history = pd.DataFrame(index=idx)

        # ---- FCI-only baseline fallbacks (used strictly when orthogonal inputs are absent) ----
        fci_credit = (-2.0 * fci['Credit_Contrib']).clip(-2.0, 2.0)
        fci_liquidity = (-1.5 * fci[['FCI', 'FX_Contrib']].mean(axis=1)).clip(-2.0, 2.0)
        # Fixed Valuation fallback sign: Equity_Contrib = -0.15*z(SPX), Long_Rates_Contrib = +0.25*z(10Y).
        # Higher SPX -> more negative Equity_Contrib -> lower (more expensive) Valuation score.
        # Higher 10Y yield -> more positive Long_Rates_Contrib -> lower (more expensive) Valuation score.
        fci_valuation = (1.5 * (fci['Equity_Contrib'] - fci['Long_Rates_Contrib']) / 2.0).clip(-2.0, 2.0)
        fci_risk_appetite = (-2.0 * fci['Equity_Contrib']).clip(-2.0, 2.0)
        fci_capital_markets = (-1.25 * fci[['Credit_Contrib', 'Equity_Contrib', 'FCI']].mean(axis=1)).clip(-2.0, 2.0)
        fci_policy = (-(fci['Short_Rates_Contrib'] + fci['Long_Rates_Contrib'])).clip(-2.0, 2.0)

        if regime_df is not None and not regime_df.empty:
            regime = regime_df.reindex(idx).ffill()
            growth_score = (
                pd.to_numeric(regime.get('Expansion', 0.0), errors='coerce').fillna(0.0)
                + 0.5 * pd.to_numeric(regime.get('Recovery', 0.0), errors='coerce').fillna(0.0)
                - pd.to_numeric(regime.get('Slowdown', 0.0), errors='coerce').fillna(0.0)
                - 1.5 * pd.to_numeric(regime.get('Contraction', 0.0), errors='coerce').fillna(0.0)
            ).clip(-2.0, 2.0)
            dominant_regime = str(regime_df['Dominant_Regime'].iloc[-1]) if 'Dominant_Regime' in regime_df else 'Unknown'
        else:
            growth_score = pd.Series(0.0, index=idx, dtype=float)
            dominant_regime = 'Unknown'

        # Parse Fed Funds futures curve slope (US only)
        ff_slope: float | None = None
        ff_score_series: pd.Series | None = None
        if cc == 'US' and ff_df is not None and not ff_df.empty and 'Implied Rate' in ff_df:
            rates = pd.to_numeric(ff_df['Implied Rate'], errors='coerce').dropna()
            if len(rates) >= 2:
                ff_slope = float(rates.iloc[-1] - rates.iloc[0])
                # Negative slope (cuts priced) -> supportive (+); positive slope (hikes priced) -> tightening (-)
                ff_val = float(np.clip(-ff_slope / 0.75, -2.0, 2.0))
                ff_score_series = pd.Series(ff_val, index=idx, dtype=float)

        # ---- Prepare full-history market/FRED frame WITHOUT truncating pre-history warm-up ----
        mkt: pd.DataFrame | None = None
        if country_market_df is not None and not country_market_df.empty:
            mkt = country_market_df.copy()
            mkt.index = pd.to_datetime(mkt.index, errors='coerce')
            mkt = mkt.loc[mkt.index.notna()].sort_index()
            # Compute derived orthogonal ratios on the fly if caller supplied raw columns directly
            if 'fed_net_liquidity' not in mkt.columns and {'WALCL', 'WTREGEN', 'RRPONTSYD'}.issubset(mkt.columns):
                mkt['fed_net_liquidity'] = (
                    pd.to_numeric(mkt['WALCL'], errors='coerce') / 1000.0
                    - pd.to_numeric(mkt['WTREGEN'], errors='coerce') / 1000.0
                    - pd.to_numeric(mkt['RRPONTSYD'], errors='coerce')
                )
            if 'hy_ig_spread' not in mkt.columns and {'BAMLH0A0HYM2', 'BAMLC0A0CM'}.issubset(mkt.columns):
                mkt['hy_ig_spread'] = (
                    pd.to_numeric(mkt['BAMLH0A0HYM2'], errors='coerce')
                    - pd.to_numeric(mkt['BAMLC0A0CM'], errors='coerce')
                )
            if 'copper_gold_ratio' not in mkt.columns and {'HG1 Comdty', 'XAU Curncy'}.issubset(mkt.columns):
                mkt['copper_gold_ratio'] = (
                    pd.to_numeric(mkt['HG1 Comdty'], errors='coerce')
                    / pd.to_numeric(mkt['XAU Curncy'], errors='coerce').replace(0.0, np.nan)
                )
            if 'breadth_rsp_spx' not in mkt.columns and {'RSP US Equity', 'SPX Index'}.issubset(mkt.columns):
                mkt['breadth_rsp_spx'] = (
                    pd.to_numeric(mkt['RSP US Equity'], errors='coerce')
                    / pd.to_numeric(mkt['SPX Index'], errors='coerce').replace(0.0, np.nan)
                )
            if 'breadth_iwm_spx' not in mkt.columns and {'IWM US Equity', 'SPX Index'}.issubset(mkt.columns):
                mkt['breadth_iwm_spx'] = (
                    pd.to_numeric(mkt['IWM US Equity'], errors='coerce')
                    / pd.to_numeric(mkt['SPX Index'], errors='coerce').replace(0.0, np.nan)
                )
            if 'vix_term_ratio' not in mkt.columns and {'VIX Index', 'VIX3M Index'}.issubset(mkt.columns):
                mkt['vix_term_ratio'] = (
                    pd.to_numeric(mkt['VIX Index'], errors='coerce')
                    / pd.to_numeric(mkt['VIX3M Index'], errors='coerce').replace(0.0, np.nan)
                )
            if 'hyg_lqd_ratio' not in mkt.columns and {'HYG US Equity', 'LQD US Equity'}.issubset(mkt.columns):
                mkt['hyg_lqd_ratio'] = (
                    pd.to_numeric(mkt['HYG US Equity'], errors='coerce')
                    / pd.to_numeric(mkt['LQD US Equity'], errors='coerce').replace(0.0, np.nan)
                )
            if 'ir_2s10s' not in mkt.columns and {'ir_2y', 'ir_10y'}.issubset(mkt.columns):
                mkt['ir_2s10s'] = (
                    pd.to_numeric(mkt['ir_10y'], errors='coerce')
                    - pd.to_numeric(mkt['ir_2y'], errors='coerce')
                )

        eq_col_map = {
            'US': 'SPX Index', 'CN': 'SHCOMP Index', 'EZ': 'SX5E Index',
            'JP': 'NKY Index', 'UK': 'UKX Index', 'HK': 'HSI Index',
        }
        fx_col_map = {
            'US': ('DXY Curncy', -1.0),
            'CN': ('USDCNH Curncy', -1.0),
            'EZ': ('EURUSD Curncy', 1.0),
            'JP': ('USDJPY Curncy', -1.0),
            'UK': ('GBPUSD Curncy', 1.0),
            'HK': ('USDCNH Curncy', -1.0),
            'GLOBAL': ('DXY Curncy', -1.0),
        }
        short_rate_map = {
            'CN': ('CNH3M Curncy', -1.0, 'pts'),
            'EZ': ('EUR3M Curncy', 1.0, 'pts'),
            'JP': ('JPY3M Curncy', -1.0, 'pts'),
            'UK': ('GBP3M Curncy', 1.0, 'pts'),
            'HK': ('HDSW2 Curncy', -1.0, '%'),
            'US': ('USGG3M Index', -1.0, '%'),
            'GLOBAL': ('USGG3M Index', -1.0, '%'),
        }
        swap_2y_map = {'EZ': 'EUSA2 Curncy', 'JP': 'JYSO2 Curncy', 'HK': 'HDSW2 Curncy', 'US': 'USGG2YR Index'}
        swap_10y_map = {'EZ': 'EUSA10 Curncy', 'JP': 'JYSO10 Curncy', 'HK': 'HDSW10 Curncy', 'US': 'USGG10YR Index'}

        def _get(col: str, min_obs: int = 10) -> pd.Series | None:
            return MacroMonitorEngine._valid_col_series(mkt, col, min_obs=min_obs)

        def _first_valid(*candidates: pd.Series | None) -> pd.Series | None:
            for item in candidates:
                if item is not None:
                    return item
            return None

        # Resolve local equity series (strictly isolated so Policy/Credit/Liquidity NEVER touch it)
        local_eq_sym = eq_col_map.get(cc, 'SPX Index')
        local_eq_s: pd.Series | None = None
        if mkt is not None:
            if cc == 'GLOBAL':
                g_cols = [c for c in ('SPX Index', 'SX5E Index', 'NKY Index', 'HSI Index') if c in mkt.columns]
                if g_cols:
                    g_ret = mkt[g_cols].apply(pd.to_numeric, errors='coerce').ffill().pct_change(fill_method=None).mean(axis=1)
                    cand = g_ret.fillna(0.0).add(1.0).cumprod()
                    if int(cand.notna().sum()) >= 30:
                        local_eq_s = cand
                        local_eq_sym = 'Global Eq'
            else:
                local_eq_s = _get(local_eq_sym, min_obs=20)

        # Resolve local FX series
        fx_sym, fx_sign = fx_col_map.get(cc, ('DXY Curncy', -1.0))
        fx_s = _get(fx_sym)
        if fx_s is None and fx_sym == 'DXY Curncy':
            fx_s = _get('DXY Index')
            if fx_s is not None:
                fx_sym = 'DXY Index'

        # Resolve local 2Y, 10Y, 2s10s, and 3M rates
        ir_2y_s = _get('ir_2y')
        if ir_2y_s is None and cc in swap_2y_map:
            ir_2y_s = _get(swap_2y_map[cc])
        ir_10y_s = _get('ir_10y')
        if ir_10y_s is None and cc in swap_10y_map:
            ir_10y_s = _get(swap_10y_map[cc])
        ir_2s10s_s = _get('ir_2s10s')
        if ir_2s10s_s is None and ir_10y_s is not None and ir_2y_s is not None:
            ir_2s10s_s = ir_10y_s - ir_2y_s
        local_3m_sym, local_3m_sign, local_3m_unit = short_rate_map.get(cc, ('USGG3M Index', -1.0, '%'))
        local_3m_s = _get(local_3m_sym)

        # Resolve US real yield (DFII10 or USGG10YR - USGGBE10) and 2Y real policy yield
        dfii10_s = _get('DFII10')
        us10y_s = _get('USGG10YR Index')
        us2y_s = _get('USGG2YR Index')
        be10_s = _first_valid(_get('USGGBE10 Index'), _get('T10YIE'))
        real_10y_s = dfii10_s
        real_10y_label = 'DFII10'
        if real_10y_s is None and us10y_s is not None and be10_s is not None:
            real_10y_s = us10y_s - be10_s
            real_10y_label = '10Y Real'
        real_2y_s = (us2y_s - be10_s) if (us2y_s is not None and be10_s is not None) else dfii10_s
        real_2y_label = '2Y Real Policy' if (us2y_s is not None and be10_s is not None) else 'DFII10'

        # Resolve HY OAS (FRED BAMLH0A0HYM2 primary, Bloomberg LF98OAS fallback)
        hy_oas_s = _get('BAMLH0A0HYM2')
        hy_oas_label = 'HY OAS'
        if hy_oas_s is None:
            hy_oas_s = _get('LF98OAS Index')
            hy_oas_label = 'LF98OAS'

        evidence: dict[str, str] = {}
        confidence: dict[str, str] = {}

        # =====================================================================
        # 1. BUSINESS CYCLE (Estrella-Mishkin curve + Real Labor/Activity + Cu/Au)
        # =====================================================================
        biz_comps: list[tuple[str, float, pd.Series | None]] = []
        biz_primary = 0

        if cc in ('US', 'GLOBAL'):
            t10y3m_s = _get('T10Y3M')
            t10y2y_s = _first_valid(_get('T10Y2Y'), ir_2s10s_s)
            if t10y3m_s is not None:
                z_curve = MacroMonitorEngine._align_z_level(t10y3m_s, idx, sign=1.0)
                if z_curve is not None:
                    biz_comps.append((f"T10Y3M {MacroMonitorEngine._fmt_latest(t10y3m_s, '{:+.2f}%')}", 0.30, z_curve))
                    biz_primary += 1
            elif t10y2y_s is not None:
                z_curve = MacroMonitorEngine._align_z_level(t10y2y_s, idx, sign=1.0)
                if z_curve is not None:
                    biz_comps.append((f"2s10s {MacroMonitorEngine._fmt_latest(t10y2y_s, '{:+.2f}%')}", 0.30, z_curve))
                    biz_primary += 1

            icsa_s = _get('ICSA')
            if icsa_s is not None:
                z_icsa = MacroMonitorEngine._align_z_level(icsa_s, idx, sign=-1.0)
                if z_icsa is not None:
                    biz_comps.append((f"ICSA {MacroMonitorEngine._fmt_latest(icsa_s / 1000.0, '{:.0f}k')}", 0.14, z_icsa))
                    biz_primary += 1

            payems_s = _get('PAYEMS')
            if payems_s is not None:
                z_pay = MacroMonitorEngine._align_z_pct_change(payems_s, 63, idx, sign=1.0)
                if z_pay is not None:
                    biz_comps.append(('PAYEMS 3M', 0.10, z_pay))
                    biz_primary += 1

            indpro_s = _get('INDPRO')
            if indpro_s is not None:
                z_ind = MacroMonitorEngine._align_z_pct_change(indpro_s, 63, idx, sign=1.0)
                if z_ind is not None:
                    biz_comps.append(('INDPRO 3M', 0.10, z_ind))
                    biz_primary += 1

            cg_s = _get('copper_gold_ratio')
            if cg_s is not None:
                z_cg = MacroMonitorEngine._align_z_pct_change(cg_s, 63, idx, sign=1.0)
                if z_cg is not None:
                    biz_comps.append(('Cu/Au 63D', 0.18, z_cg))
                    biz_primary += 1

            if regime_df is not None and not regime_df.empty:
                biz_comps.append((f"Regime ({dominant_regime})", 0.10, growth_score))

            # Cap SPX momentum strictly <= 5% (clipped to [-2, 2]) so max SPX perturbation <= 0.20
            if local_eq_s is not None:
                eq_w = 0.05 if biz_primary >= 2 else 0.12
                z_eq63 = MacroMonitorEngine._align_z_pct_change(local_eq_s, 63, idx, sign=1.0)
                if z_eq63 is not None:
                    biz_comps.append((f"{local_eq_sym} 63D", eq_w, z_eq63.clip(-2.0, 2.0)))
        else:
            # Non-US Business Cycle: local 2s10s curve + Cu/Au cyclicality + global IP/claims + local equity trend
            if ir_2s10s_s is not None:
                z_curve = MacroMonitorEngine._align_z_level(ir_2s10s_s, idx, sign=1.0)
                if z_curve is not None:
                    biz_comps.append((f"{cc} 2s10s {MacroMonitorEngine._fmt_latest(ir_2s10s_s, '{:+.2f}%')}", 0.35, z_curve))
                    biz_primary += 1

            cg_s = _get('copper_gold_ratio')
            if cg_s is not None:
                z_cg = MacroMonitorEngine._align_z_pct_change(cg_s, 63, idx, sign=1.0)
                if z_cg is not None:
                    biz_comps.append(('Cu/Au 63D', 0.25 if cc == 'CN' else 0.20, z_cg))
                    biz_primary += 1

            indpro_s = _get('INDPRO')
            if indpro_s is not None:
                z_ind = MacroMonitorEngine._align_z_pct_change(indpro_s, 63, idx, sign=1.0)
                if z_ind is not None:
                    biz_comps.append(('Global IP 3M', 0.15, z_ind))
                    biz_primary += 1

            if local_eq_s is not None:
                z_eq63 = MacroMonitorEngine._align_z_pct_change(local_eq_s, 63, idx, sign=1.0)
                if z_eq63 is not None:
                    biz_comps.append((f"{local_eq_sym} 63D", 0.20, z_eq63))
                    biz_primary += 1

            if regime_df is not None and not regime_df.empty:
                biz_comps.append((f"Regime ({dominant_regime})", 0.10, growth_score))

        biz_ser, biz_labels = MacroMonitorEngine._blend_weighted_signals(biz_comps, idx)
        if biz_ser is not None and biz_primary > 0:
            history['Business Cycle'] = biz_ser
            evidence['Business Cycle'] = ' + '.join(biz_labels[:4])
            confidence['Business Cycle'] = MacroMonitorEngine._confidence_from_count(biz_primary)
        else:
            history['Business Cycle'] = growth_score
            evidence['Business Cycle'] = f"{country['proxy_prefix']} macro regime ({dominant_regime})"
            confidence['Business Cycle'] = 'Medium' if (regime_df is not None and not regime_df.empty) else 'Low'

        # =====================================================================
        # 2. POLICY CYCLE (0.0 SPX sensitivity! Real policy stance + FF/local curve)
        # =====================================================================
        pol_comps: list[tuple[str, float, pd.Series | None]] = []
        pol_primary = 0
        if cc == 'US':
            if real_2y_s is not None:
                z_r2 = MacroMonitorEngine._align_z_level(real_2y_s, idx, sign=-1.0)
                if z_r2 is not None:
                    pol_comps.append((f"{real_2y_label} {MacroMonitorEngine._fmt_latest(real_2y_s, '{:.2f}%')}", 0.40, z_r2))
                    pol_primary += 1

            effr_raw = _get('EFFR')
            effr_s = _first_valid(effr_raw, local_3m_s, us2y_s)
            effr_lbl = 'EFFR' if effr_raw is not None else ('US 3M' if local_3m_s is not None else 'US 2Y')
            if effr_s is not None:
                z_effr = MacroMonitorEngine._align_z_level(effr_s, idx, sign=-1.0)
                if z_effr is not None:
                    pol_comps.append((f"{effr_lbl} {MacroMonitorEngine._fmt_latest(effr_s, '{:.2f}%')}", 0.25, z_effr))
                    pol_primary += 1

            if ff_score_series is not None and ff_slope is not None:
                pol_comps.append((f"FF curve {ff_slope:+.2f}pp", 0.35, ff_score_series))
                pol_primary += 1
        else:
            # Non-US Policy: strictly local rates & yield curve (ZERO equity vol!)
            if ir_2y_s is not None:
                z_ir2 = MacroMonitorEngine._align_z_level(ir_2y_s, idx, sign=-1.0)
                if z_ir2 is not None:
                    pol_comps.append((f"{cc} 2Y {MacroMonitorEngine._fmt_latest(ir_2y_s, '{:.2f}%')}", 0.45, z_ir2))
                    pol_primary += 1

            if local_3m_s is not None:
                z_3m = MacroMonitorEngine._align_z_level(local_3m_s, idx, sign=local_3m_sign)
                if z_3m is not None:
                    fmt_3m = '{:+.0f}pts' if local_3m_unit == 'pts' else '{:.2f}%'
                    pol_comps.append((f"{local_3m_sym.split()[0]} {MacroMonitorEngine._fmt_latest(local_3m_s, fmt_3m)}", 0.30, z_3m))
                    pol_primary += 1

            if ir_2s10s_s is not None:
                z_slope = MacroMonitorEngine._align_z_level(ir_2s10s_s, idx, sign=1.0)
                if z_slope is not None:
                    pol_comps.append((f"{cc} 2s10s {MacroMonitorEngine._fmt_latest(ir_2s10s_s, '{:+.2f}%')}", 0.25, z_slope))
                    pol_primary += 1

        pol_ser, pol_labels = MacroMonitorEngine._blend_weighted_signals(pol_comps, idx)
        if pol_ser is not None and pol_primary > 0:
            # If only FF curve slope was supplied without country_market_df (FCI fallback + FF curve)
            if mkt is None and cc == 'US' and ff_score_series is not None:
                history['Policy Cycle'] = (0.65 * fci_policy + 0.35 * ff_score_series).clip(-2.0, 2.0)
                evidence['Policy Cycle'] = f"Fed funds curve slope {ff_slope:+.2f} pp + FCI rates"
                confidence['Policy Cycle'] = 'Medium'
            else:
                history['Policy Cycle'] = pol_ser
                evidence['Policy Cycle'] = ' + '.join(pol_labels[:4])
                confidence['Policy Cycle'] = MacroMonitorEngine._confidence_from_count(pol_primary)
        else:
            history['Policy Cycle'] = fci_policy
            evidence['Policy Cycle'] = f"{country['proxy_prefix']} policy: FCI rates contribution"
            confidence['Policy Cycle'] = 'Low'

        if cc == 'US' and ff_slope is not None:
            policy_direction = 'Easing' if ff_slope < -0.05 else ('Tightening' if ff_slope > 0.05 else 'Stable')
        else:
            policy_direction = MacroMonitorEngine._direction(history['Policy Cycle'])

        # =====================================================================
        # 3. CREDIT CYCLE (0.0 SPX sensitivity! OAS + HY-IG + SLOOS + NFCI Credit)
        # =====================================================================
        cred_comps: list[tuple[str, float, pd.Series | None]] = []
        cred_primary = 0

        if hy_oas_s is not None:
            z_oas = MacroMonitorEngine._align_z_level(hy_oas_s, idx, sign=-1.0)
            if z_oas is not None:
                cred_comps.append((f"{hy_oas_label} {MacroMonitorEngine._fmt_latest(hy_oas_s, '{:.2f}%')}", 0.35 if cc in ('US', 'GLOBAL') else 0.28, z_oas))
                cred_primary += 1

        hy_ig_s = _get('hy_ig_spread')
        if hy_ig_s is not None:
            z_hyig = MacroMonitorEngine._align_z_level(hy_ig_s, idx, sign=-1.0)
            if z_hyig is not None:
                cred_comps.append((f"HY-IG {MacroMonitorEngine._fmt_latest(hy_ig_s, '{:.2f}%')}", 0.20 if cc in ('US', 'GLOBAL') else 0.14, z_hyig))
                cred_primary += 1

        sloos_s = _get('DRTSCILM', min_obs=2)
        if sloos_s is not None:
            # Economic scale: +25% net tightening banks -> -1.0; -25% net easing -> +1.0
            sloos_aligned = (-sloos_s.ffill() / 25.0).clip(-2.0, 2.0).reindex(idx).ffill().fillna(0.0)
            cred_comps.append((f"SLOOS {MacroMonitorEngine._fmt_latest(sloos_s, '{:+.1f}%')}", 0.25 if cc in ('US', 'GLOBAL') else 0.13, sloos_aligned))
            cred_primary += 1

        nfci_cred_s = _get('NFCICREDIT')
        if nfci_cred_s is not None:
            s_nfci_c = MacroMonitorEngine._align_nfci_score(nfci_cred_s, idx)
            if s_nfci_c is not None:
                cred_comps.append((f"NFCI-Credit {MacroMonitorEngine._fmt_latest(nfci_cred_s, '{:+.2f}')}", 0.20 if cc in ('US', 'GLOBAL') else 0.15, s_nfci_c))
                cred_primary += 1

        if cc not in ('US', 'GLOBAL'):
            # Local credit/funding transmission: local short-rate impulse + cross-border FX stress (ZERO equity vol)
            rate_for_cred = local_3m_s if local_3m_s is not None else ir_2y_s
            rate_cred_sign = local_3m_sign if local_3m_s is not None else -1.0
            rate_lbl = local_3m_sym.split()[0] if local_3m_s is not None else f"{cc} 2Y"
            if rate_for_cred is not None:
                z_rc = MacroMonitorEngine._align_z_diff(rate_for_cred, 63, idx, sign=rate_cred_sign)
                if z_rc is not None:
                    cred_comps.append((f"{rate_lbl} 63D", 0.18, z_rc))
                    cred_primary += 1
            if fx_s is not None:
                z_fxc = MacroMonitorEngine._align_z_pct_change(fx_s, 63, idx, sign=fx_sign)
                if z_fxc is not None:
                    cred_comps.append((f"{fx_sym.split()[0]} 63D", 0.12, z_fxc))
                    cred_primary += 1

        cred_ser, cred_labels = MacroMonitorEngine._blend_weighted_signals(cred_comps, idx)
        if cred_ser is not None and cred_primary > 0:
            history['Credit Cycle'] = cred_ser
            evidence['Credit Cycle'] = ' + '.join(cred_labels[:4])
            confidence['Credit Cycle'] = MacroMonitorEngine._confidence_from_count(cred_primary)
        else:
            history['Credit Cycle'] = fci_credit
            evidence['Credit Cycle'] = f"{country['proxy_prefix']} credit: FCI credit contribution"
            confidence['Credit Cycle'] = 'Low'

        # =====================================================================
        # 4. LIQUIDITY CYCLE (0.0 SPX sensitivity! Fed Net Liquidity + NFCI + FX)
        # =====================================================================
        liq_comps: list[tuple[str, float, pd.Series | None]] = []
        liq_primary = 0

        nl_s = _get('fed_net_liquidity')
        if nl_s is not None:
            z_nl13 = MacroMonitorEngine._align_z_diff(nl_s, 65, idx, sign=1.0)
            z_nl26 = MacroMonitorEngine._align_z_diff(nl_s, 130, idx, sign=1.0)
            if z_nl13 is not None and z_nl26 is not None:
                z_nl = 0.5 * z_nl13 + 0.5 * z_nl26
            else:
                z_nl = z_nl13 if z_nl13 is not None else z_nl26
            if z_nl is not None:
                liq_comps.append((f"Fed Net Liq ${MacroMonitorEngine._fmt_latest(nl_s, '{:,.0f}B')}", 0.35 if cc in ('US', 'GLOBAL') else 0.20, z_nl))
                liq_primary += 1

        nfci_s = _get('NFCI')
        if nfci_s is not None:
            s_nfci = MacroMonitorEngine._align_nfci_score(nfci_s, idx)
            if s_nfci is not None:
                liq_comps.append((f"NFCI {MacroMonitorEngine._fmt_latest(nfci_s, '{:+.2f}')}", 0.20 if cc in ('US', 'GLOBAL') else 0.15, s_nfci))
                liq_primary += 1

        nfci_lev_s = _get('NFCILEVERAGE')
        if nfci_lev_s is not None:
            s_lev = MacroMonitorEngine._align_nfci_score(nfci_lev_s, idx)
            if s_lev is not None:
                liq_comps.append((f"NFCI-Lev {MacroMonitorEngine._fmt_latest(nfci_lev_s, '{:+.2f}')}", 0.20 if cc in ('US', 'GLOBAL') else 0.15, s_lev))
                liq_primary += 1

        if fx_s is not None:
            z_fx_liq = MacroMonitorEngine._align_z_pct_change(fx_s, 63, idx, sign=fx_sign)
            if z_fx_liq is not None:
                liq_comps.append((f"{fx_sym.split()[0]} FX 63D", 0.25 if cc in ('US', 'GLOBAL') else 0.30, z_fx_liq))
                liq_primary += 1

        if cc not in ('US', 'GLOBAL'):
            loc_rate_liq = local_3m_s if local_3m_s is not None else ir_2y_s
            loc_rate_sign = local_3m_sign if local_3m_s is not None else -1.0
            loc_rate_lbl = local_3m_sym.split()[0] if local_3m_s is not None else f"{cc} 2Y"
            if loc_rate_liq is not None:
                z_rl = MacroMonitorEngine._align_z_diff(loc_rate_liq, 21, idx, sign=loc_rate_sign)
                if z_rl is not None:
                    liq_comps.append((f"{loc_rate_lbl} 21D", 0.20, z_rl))
                    liq_primary += 1

        liq_ser, liq_labels = MacroMonitorEngine._blend_weighted_signals(liq_comps, idx)
        if liq_ser is not None and liq_primary > 0:
            history['Liquidity Cycle'] = liq_ser
            evidence['Liquidity Cycle'] = ' + '.join(liq_labels[:4])
            confidence['Liquidity Cycle'] = MacroMonitorEngine._confidence_from_count(liq_primary)
        else:
            history['Liquidity Cycle'] = fci_liquidity
            evidence['Liquidity Cycle'] = f"{country['proxy_prefix']} liquidity: FCI & FX contribution"
            confidence['Liquidity Cycle'] = 'Low'

        # =====================================================================
        # 5. VALUATION CYCLE (FIXED SIGN! Expensive/tight -> NEGATIVE; Cheap/wide -> POSITIVE)
        # =====================================================================
        val_comps: list[tuple[str, float, pd.Series | None]] = []
        val_primary = 0

        if cc in ('US', 'GLOBAL'):
            if real_10y_s is not None:
                # Higher real discount rate -> tighter/more expensive valuation (-)
                z_real_val = MacroMonitorEngine._align_z_level(real_10y_s, idx, sign=-1.0)
                if z_real_val is not None:
                    val_comps.append((f"{real_10y_label} {MacroMonitorEngine._fmt_latest(real_10y_s, '{:.2f}%')}", 0.35, z_real_val))
                    val_primary += 1
        else:
            if ir_10y_s is not None:
                z_r10_val = MacroMonitorEngine._align_z_level(ir_10y_s, idx, sign=-1.0)
                if z_r10_val is not None:
                    val_comps.append((f"{cc} 10Y {MacroMonitorEngine._fmt_latest(ir_10y_s, '{:.2f}%')}", 0.35, z_r10_val))
                    val_primary += 1
            elif real_10y_s is not None:
                z_real_val = MacroMonitorEngine._align_z_level(real_10y_s, idx, sign=-1.0)
                if z_real_val is not None:
                    val_comps.append((f"{real_10y_label} {MacroMonitorEngine._fmt_latest(real_10y_s, '{:.2f}%')}", 0.30, z_real_val))
                    val_primary += 1

        if hy_oas_s is not None:
            # Marks credit-valuation sign: tighter (lower) OAS -> expensive/negative; wider OAS -> cheap/positive
            z_oas_val = MacroMonitorEngine._align_z_level(hy_oas_s, idx, sign=1.0)
            if z_oas_val is not None:
                val_comps.append((f"{hy_oas_label} val {MacroMonitorEngine._fmt_latest(hy_oas_s, '{:.2f}%')}", 0.35 if cc in ('US', 'GLOBAL') else 0.25, z_oas_val))
                val_primary += 1

        if local_eq_s is not None:
            # Mean-reversion equity valuation: higher price vs 252D mean -> expensive/negative (-z_val_px)
            z_eq_val = MacroMonitorEngine._align_z_level(local_eq_s, idx, sign=-1.0)
            if z_eq_val is not None:
                val_comps.append((f"{local_eq_sym} 252D val", 0.30 if cc in ('US', 'GLOBAL') else 0.40, z_eq_val))
                val_primary += 1

        val_ser, val_labels = MacroMonitorEngine._blend_weighted_signals(val_comps, idx)
        if val_ser is not None and val_primary > 0:
            history['Valuation Cycle'] = val_ser
            evidence['Valuation Cycle'] = ' + '.join(val_labels[:4])
            confidence['Valuation Cycle'] = MacroMonitorEngine._confidence_from_count(val_primary)
        else:
            history['Valuation Cycle'] = fci_valuation
            evidence['Valuation Cycle'] = f"{country['proxy_prefix']} valuation: FCI equity & long-rate discount"
            confidence['Valuation Cycle'] = 'Low'

        # =====================================================================
        # 6. RISK APPETITE CYCLE (Multi-Asset Vol: VIX, VIX/VIX3M, MOVE, FX ATM + Breadth)
        # =====================================================================
        ra_comps: list[tuple[str, float, pd.Series | None]] = []
        ra_primary = 0

        vix_s = _get('VIX Index')
        if vix_s is not None:
            z_vix = MacroMonitorEngine._align_z_level(vix_s, idx, sign=-1.0)
            if z_vix is not None:
                ra_comps.append((f"VIX {MacroMonitorEngine._fmt_latest(vix_s, '{:.1f}')}", 0.16, z_vix))
                ra_primary += 1

        vix_term_s = _get('vix_term_ratio')
        if vix_term_s is not None:
            z_vterm = MacroMonitorEngine._align_z_level(vix_term_s, idx, sign=-1.0)
            if z_vterm is not None:
                ra_comps.append((f"VIX/VIX3M {MacroMonitorEngine._fmt_latest(vix_term_s, '{:.2f}')}", 0.14, z_vterm))
                ra_primary += 1

        move_s = _get('MOVE Index')
        if move_s is not None:
            z_move = MacroMonitorEngine._align_z_level(move_s, idx, sign=-1.0)
            if z_move is not None:
                ra_comps.append((f"MOVE {MacroMonitorEngine._fmt_latest(move_s, '{:.1f}')}", 0.20, z_move))
                ra_primary += 1

        eur_v1m = _get('EURUSDV1M Curncy')
        jpy_v1m = _get('USDJPYV1M Curncy')
        if cc in ('EZ', 'UK') and eur_v1m is not None:
            z_fxv = MacroMonitorEngine._align_z_level(eur_v1m, idx, sign=-1.0)
            if z_fxv is not None:
                ra_comps.append((f"EUR 1M Vol {MacroMonitorEngine._fmt_latest(eur_v1m, '{:.1f}')}", 0.20, z_fxv))
                ra_primary += 1
        elif cc in ('JP', 'CN', 'HK') and jpy_v1m is not None:
            z_fxv = MacroMonitorEngine._align_z_level(jpy_v1m, idx, sign=-1.0)
            if z_fxv is not None:
                ra_comps.append((f"JPY 1M Vol {MacroMonitorEngine._fmt_latest(jpy_v1m, '{:.1f}')}", 0.20, z_fxv))
                ra_primary += 1
        elif eur_v1m is not None or jpy_v1m is not None:
            fxv_parts = [
                MacroMonitorEngine._align_z_level(s, idx, sign=-1.0)
                for s in (eur_v1m, jpy_v1m)
                if s is not None
            ]
            fxv_parts = [p for p in fxv_parts if p is not None]
            if fxv_parts:
                ra_comps.append(('FX 1M ATM Vol', 0.20, sum(fxv_parts) / float(len(fxv_parts))))
                ra_primary += 1

        rsp_spx_s = _get('breadth_rsp_spx')
        iwm_spx_s = _get('breadth_iwm_spx')
        if cc in ('US', 'GLOBAL'):
            if rsp_spx_s is not None:
                z_rsp = MacroMonitorEngine._align_z_pct_change(rsp_spx_s, 63, idx, sign=1.0)
                if z_rsp is not None:
                    ra_comps.append(('RSP/SPX breadth', 0.15, z_rsp))
                    ra_primary += 1
            if iwm_spx_s is not None:
                z_iwm = MacroMonitorEngine._align_z_pct_change(iwm_spx_s, 63, idx, sign=1.0)
                if z_iwm is not None:
                    ra_comps.append(('IWM/SPX breadth', 0.15, z_iwm))
                    ra_primary += 1
        else:
            if rsp_spx_s is not None:
                z_rsp = MacroMonitorEngine._align_z_pct_change(rsp_spx_s, 63, idx, sign=1.0)
                if z_rsp is not None:
                    ra_comps.append(('Global breadth', 0.10, z_rsp))
                    ra_primary += 1
            if local_eq_s is not None:
                z_m21 = MacroMonitorEngine._align_z_pct_change(local_eq_s, 21, idx, sign=1.0)
                if z_m21 is not None:
                    ra_comps.append((f"{local_eq_sym} 21D", 0.20, z_m21))
                    ra_primary += 1

        ra_ser, ra_labels = MacroMonitorEngine._blend_weighted_signals(ra_comps, idx)
        if ra_ser is not None and ra_primary > 0:
            history['Risk Appetite Cycle'] = ra_ser
            evidence['Risk Appetite Cycle'] = ' + '.join(ra_labels[:4])
            confidence['Risk Appetite Cycle'] = MacroMonitorEngine._confidence_from_count(ra_primary)
        else:
            history['Risk Appetite Cycle'] = fci_risk_appetite
            evidence['Risk Appetite Cycle'] = f"{country['proxy_prefix']} risk appetite: FCI equity sentiment"
            confidence['Risk Appetite Cycle'] = 'Low'

        # =====================================================================
        # 7. CAPITAL MARKETS CYCLE (NFCI Lev/Risk + Mortgage/10Y Funding + HYG/LQD + Small-Cap)
        # =====================================================================
        cm_comps: list[tuple[str, float, pd.Series | None]] = []
        cm_primary = 0

        if nfci_lev_s is not None:
            s_lev_cm = MacroMonitorEngine._align_nfci_score(nfci_lev_s, idx)
            if s_lev_cm is not None:
                cm_comps.append((f"NFCI-Lev {MacroMonitorEngine._fmt_latest(nfci_lev_s, '{:+.2f}')}", 0.18, s_lev_cm))
                cm_primary += 1

        nfci_risk_s = _get('NFCIRISK')
        if nfci_risk_s is not None:
            s_risk_cm = MacroMonitorEngine._align_nfci_score(nfci_risk_s, idx)
            if s_risk_cm is not None:
                cm_comps.append((f"NFCI-Risk {MacroMonitorEngine._fmt_latest(nfci_risk_s, '{:+.2f}')}", 0.17, s_risk_cm))
                cm_primary += 1

        if cc in ('US', 'GLOBAL'):
            mtg_s = _get('MORTGAGE30US')
            if mtg_s is not None:
                z_mlvl = MacroMonitorEngine._align_z_level(mtg_s, idx, sign=-1.0)
                z_mchg = MacroMonitorEngine._align_z_diff(mtg_s, 63, idx, sign=-1.0)
                z_mtg = (0.5 * z_mlvl + 0.5 * z_mchg) if (z_mlvl is not None and z_mchg is not None) else (z_mlvl if z_mlvl is not None else z_mchg)
                if z_mtg is not None:
                    cm_comps.append((f"30Y Mtg {MacroMonitorEngine._fmt_latest(mtg_s, '{:.2f}%')}", 0.25, z_mtg))
                    cm_primary += 1
        elif ir_10y_s is not None:
            z_10chg = MacroMonitorEngine._align_z_diff(ir_10y_s, 63, idx, sign=-1.0)
            if z_10chg is not None:
                cm_comps.append((f"{cc} 10Y 63D", 0.25, z_10chg))
                cm_primary += 1

        hyg_lqd_s = _get('hyg_lqd_ratio')
        if hyg_lqd_s is not None:
            z_hl = MacroMonitorEngine._align_z_pct_change(hyg_lqd_s, 63, idx, sign=1.0)
            if z_hl is not None:
                cm_comps.append(('HYG/LQD 63D', 0.20, z_hl))
                cm_primary += 1

        if cc in ('US', 'GLOBAL'):
            iwm_raw = _get('IWM US Equity')
            small_s = _first_valid(iwm_raw, _get('RTY Index'))
            small_lbl = 'IWM 63D' if iwm_raw is not None else 'RTY 63D'
            if small_s is not None:
                z_sm = MacroMonitorEngine._align_z_pct_change(small_s, 63, idx, sign=1.0)
                if z_sm is not None:
                    cm_comps.append((small_lbl, 0.20, z_sm))
                    cm_primary += 1
        else:
            if local_eq_s is not None:
                z_leq = MacroMonitorEngine._align_z_pct_change(local_eq_s, 63, idx, sign=1.0)
                if z_leq is not None:
                    cm_comps.append((f"{local_eq_sym} 63D", 0.12, z_leq))
                    cm_primary += 1
            if fx_s is not None:
                z_lfx = MacroMonitorEngine._align_z_pct_change(fx_s, 63, idx, sign=fx_sign)
                if z_lfx is not None:
                    cm_comps.append((f"{fx_sym.split()[0]} 63D", 0.08, z_lfx))
                    cm_primary += 1

        cm_ser, cm_labels = MacroMonitorEngine._blend_weighted_signals(cm_comps, idx)
        if cm_ser is not None and cm_primary > 0:
            history['Capital Markets Cycle'] = cm_ser
            evidence['Capital Markets Cycle'] = ' + '.join(cm_labels[:4])
            confidence['Capital Markets Cycle'] = MacroMonitorEngine._confidence_from_count(cm_primary)
        else:
            history['Capital Markets Cycle'] = fci_capital_markets
            evidence['Capital Markets Cycle'] = f"{country['proxy_prefix']} capital markets: FCI credit & funding composite"
            confidence['Capital Markets Cycle'] = 'Low'

        history = history[['Business Cycle', 'Credit Cycle', 'Liquidity Cycle', 'Policy Cycle', 'Valuation Cycle', 'Risk Appetite Cycle', 'Capital Markets Cycle']]
        latest = history.iloc[-1]
        rows = []
        for (cycle, score) in latest.items():
            score = MacroMonitorEngine._clip_score(score)
            rows.append({
                'Country': country['label'],
                'Cycle': cycle,
                'Score': score,
                'Phase': 'Business ' + dominant_regime if cycle == 'Business Cycle' else MacroMonitorEngine._score_phase(score),
                'Direction': policy_direction if cycle == 'Policy Cycle' else MacroMonitorEngine._direction(history[cycle]),
                'Key Evidence': evidence[cycle],
                'Market Bias': MacroMonitorEngine._market_bias(score),
                'Confidence': confidence[cycle],
            })
        return {'summary': pd.DataFrame(rows, columns=MacroMonitorEngine.CYCLE_SUMMARY_COLUMNS), 'history': history.round(2)}

    @classmethod
    def get_cycle_map_data(cls, lookback_days: int = 365, country_code: str = 'US') -> dict[str, pd.DataFrame]:
        cache_key = (int(lookback_days), (country_code or 'US').upper())
        if cache_key in cls._cached_cycle:
            cached_res = cls._cached_cycle[cache_key]
            return {'summary': cached_res['summary'].copy(), 'history': cached_res['history'].copy()}
        fci_df = cls.get_fci_data(lookback_days)
        regime_df = cls.get_regime_probabilities(lookback_days)
        ff_df = cls.fetch_fed_funds_futures() if (country_code or 'US').upper() == 'US' else pd.DataFrame()
        country_mkt = pd.DataFrame()
        try:
            from src.data.cycle_map_inputs import load_cycle_map_orthogonal_inputs
            country_mkt = load_cycle_map_orthogonal_inputs(lookback_days=lookback_days, country_code=country_code)
        except Exception:
            country_mkt = pd.DataFrame()

        if country_mkt is None or country_mkt.empty:
            end_d = _dt.date.today()
            start_d = end_d - _dt.timedelta(days=max(420, int(lookback_days) + 180))
            country_syms = (
                'SPX Index', 'SHCOMP Index', 'SX5E Index', 'NKY Index', 'UKX Index', 'HSI Index',
                'DXY Curncy', 'USDCNH Curncy', 'EURUSD Curncy', 'USDJPY Curncy', 'GBPUSD Curncy',
                'HG1 Comdty', 'USGG10YR Index', 'CNH3M Curncy', 'EUR3M Curncy', 'JPY3M Curncy', 'GBP3M Curncy',
            )
            try:
                country_mkt = _load_close_history(country_syms, start_d, end_d)
            except Exception:
                country_mkt = pd.DataFrame()

        res = cls.build_cycle_map(fci_df, regime_df, ff_df, country_code=country_code, country_market_df=country_mkt)
        if res and not res.get('summary', pd.DataFrame()).empty:
            cls._cached_cycle[cache_key] = res
        return res

    @staticmethod
    def _resolve_inflation_nowcast(
        prices: pd.DataFrame,
        core: pd.DataFrame,
        zscores: pd.DataFrame,
    ) -> tuple[pd.Series, str]:
        """Return Fisher breakeven inflation z-score when USGGBE10 has >= 60 points."""
        has_be = (
            'USGGBE10 Index' in prices.columns
            and int(prices['USGGBE10 Index'].reindex(core.index).dropna().shape[0]) >= 60
        )
        if not has_be:
            return 0.4 * zscores['Rates'] - 0.4 * zscores['Equity_Slow'], 'nominal_equity_proxy'
        be_aligned = prices['USGGBE10 Index'].reindex(core.index).ffill()
        _real_yield = core['USGG10YR Index'] - be_aligned
        be_chg = be_aligned.diff(21).reindex(zscores.index)
        min_p = min(60, max(10, int(be_chg.notna().sum())))
        be_mu = be_chg.rolling(126, min_periods=min_p).mean()
        be_sd = be_chg.rolling(126, min_periods=min_p).std().replace(0.0, np.nan)
        z_be = ((be_chg - be_mu) / be_sd).replace([np.inf, -np.inf], np.nan).fillna(0.0)
        return z_be, 'USGGBE10 Index'

    @staticmethod
    def _compute_regime_frame(prices: pd.DataFrame, days_key: int) -> pd.DataFrame:
        """Compute softmax regime probabilities with Fisher breakeven when available."""
        core_cols = ['SPX Index', 'HYG US Equity', 'VIX Index', 'USGG10YR Index']
        if prices is None or prices.empty or not set(core_cols).issubset(prices.columns):
            return pd.DataFrame()
        core = prices[core_cols].dropna()
        if len(core) < 60:
            return pd.DataFrame()

        features = pd.DataFrame({
            'Equity_Fast': core['SPX Index'].pct_change(21),
            'Equity_Slow': core['SPX Index'].pct_change(63),
            'Credit': core['HYG US Equity'].pct_change(21),
            'Volatility': -core['VIX Index'].pct_change(21),
            'Rates': core['USGG10YR Index'].pct_change(21),
        }, index=core.index).dropna()
        if len(features) < 30:
            return pd.DataFrame()

        minimum = min(60, len(features))
        means = features.rolling(126, min_periods=minimum).mean()
        stds = features.rolling(126, min_periods=minimum).std().replace(0.0, np.nan)
        zscores = ((features - means) / stds).replace([np.inf, -np.inf], np.nan).fillna(0.0)
        inflation_nowcast, inflation_source = MacroMonitorEngine._resolve_inflation_nowcast(
            prices, core, zscores
        )
        growth_nowcast = 0.5 * zscores['Equity_Fast'] + 0.3 * zscores['Equity_Slow'] + 0.2 * zscores['Credit']
        vol_stress = -zscores['Volatility']
        scores = pd.DataFrame({
            'Recovery': 1.2 * growth_nowcast - 0.4 * inflation_nowcast - 0.2 * vol_stress,
            'Expansion': 1.5 * growth_nowcast + 0.5 * inflation_nowcast - 0.3 * vol_stress,
            'Slowdown': -0.6 * growth_nowcast + 1.4 * inflation_nowcast + 0.2 * vol_stress,
            'Contraction': -1.5 * growth_nowcast - 0.5 * inflation_nowcast + 0.8 * vol_stress,
        }, index=zscores.index)
        vals = scores.to_numpy()
        exp_vals = np.exp(vals - vals.max(axis=1, keepdims=True))
        result = pd.DataFrame(exp_vals / exp_vals.sum(axis=1, keepdims=True), index=scores.index, columns=scores.columns)
        result['Dominant_Regime'] = result[['Recovery', 'Expansion', 'Slowdown', 'Contraction']].idxmax(axis=1)
        res = result.tail(days_key).copy()
        res.attrs['inflation_source'] = inflation_source
        return res

    @classmethod
    def get_regime_probabilities(cls, lookback_days: int, *, data_access=None, as_of=None) -> pd.DataFrame:
        """Estimate real-time nowcast market regimes from canonical daily history (fails closed)."""
        days_key = int(lookback_days)
        if data_access is None and as_of is None and days_key in cls._cached_regime:
            cached = cls._cached_regime[days_key]
            out = cached.copy()
            out.attrs.update(cached.attrs)
            return out
        symbols = ('SPX Index', 'HYG US Equity', 'VIX Index', 'USGG10YR Index', 'USGGBE10 Index')
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=max(500, int(lookback_days) * 3))
        try:
            prices = _load_close_history(symbols, start_date, end_date, data_access=data_access)
            res = cls._compute_regime_frame(prices, days_key)
            if not res.empty:
                if data_access is None and as_of is None:
                    cls._cached_regime[days_key] = res
                return res
        except Exception:
            pass
        return pd.DataFrame()

    @classmethod
    def get_fci_data(cls, lookback_days: int, *, data_access=None, as_of=None) -> pd.DataFrame:
        """Build an FCI from canonical rates, credit, equity, and FX proxies."""
        days_key = int(lookback_days)
        if data_access is None and as_of is None and days_key in cls._cached_fci:
            return cls._cached_fci[days_key].copy()
        symbols = ('USGG2YR Index', 'USGG10YR Index', 'LF98OAS Index', 'HYG US Equity', 'SPX Index', 'DXY Curncy')
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=max(500, int(lookback_days) * 3))
        try:
            prices = _load_close_history(symbols, start_date, end_date, data_access=data_access).dropna(how='all')
            if len(prices) >= 60:
                if 'LF98OAS Index' in prices.columns:
                    credit_col = 'LF98OAS Index'
                    credit_sign = 0.25
                elif 'HYG US Equity' in prices.columns:
                    credit_col = 'HYG US Equity'
                    credit_sign = -0.25
                else:
                    credit_col = None

                if credit_col:
                    needed = ['USGG2YR Index', 'USGG10YR Index', credit_col, 'SPX Index', 'DXY Curncy']
                    sub_prices = prices[needed].dropna()
                    if len(sub_prices) >= 60:
                        minimum = min(60, len(sub_prices))
                        means = sub_prices.rolling(252, min_periods=minimum).mean()
                        deviations = sub_prices.rolling(252, min_periods=minimum).std().replace(0.0, np.nan)
                        zscores = ((sub_prices - means) / deviations).replace([np.inf, -np.inf], np.nan)
                        contributions = pd.DataFrame(index=sub_prices.index)
                        contributions['Short_Rates_Contrib'] = 0.25 * zscores['USGG2YR Index']
                        contributions['Long_Rates_Contrib'] = 0.25 * zscores['USGG10YR Index']
                        contributions['Credit_Contrib'] = credit_sign * zscores[credit_col]
                        contributions['Equity_Contrib'] = -0.15 * zscores['SPX Index']
                        contributions['FX_Contrib'] = 0.1 * zscores['DXY Curncy']
                        contributions = contributions.dropna()
                        if not contributions.empty:
                            contributions.insert(0, 'FCI', contributions.sum(axis=1))
                            res = contributions.tail(days_key)
                            if data_access is None and as_of is None and not res.empty:
                                cls._cached_fci[days_key] = res
                            return res
        except Exception:
            pass
        return pd.DataFrame()

    @classmethod
    def fetch_fed_funds_futures(cls, *, data_access=None, as_of=None) -> pd.DataFrame:
        """Load a live non-expired Fed Funds futures curve through UnifiedDAO (no stale hardcoded contracts)."""
        if data_access is None and cls._cached_ff is not None and not cls._cached_ff.empty:
            return cls._cached_ff.copy()
        tickers = tuple(f'FF{i} Comdty' for i in range(1, 13))
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=35)
        try:
            prices = _load_close_history(tickers, start_date, end_date, data_access=data_access)
            if prices is not None and not prices.empty:
                raw_rows = []
                for idx_t, ticker in enumerate(tickers):
                    if ticker in prices.columns:
                        col_s = pd.to_numeric(prices[ticker], errors='coerce').dropna()
                        if not col_s.empty:
                            raw_rows.append({
                                'Contract': ticker,
                                'close': float(col_s.iloc[-1]),
                                'volume': 100,
                                'as_of': str(col_s.index.max())[:10],
                                'idx_offset': idx_t,
                            })
                if raw_rows:
                    df_raw = pd.DataFrame(raw_rows)
                    anchor_rate = float(100.0 - df_raw['close'].iloc[0])
                    from src.strategies.rate_decision import sanitize_central_bank_futures_feed
                    clean_df = sanitize_central_bank_futures_feed(
                        df_raw,
                        current_target_rate=anchor_rate,
                        price_col='close',
                        volume_col='volume',
                    )
                    if not clean_df.empty:
                        clean_df['Implied Rate'] = clean_df['implied_yield'].round(3)
                        clean_df['PX_LAST'] = clean_df['close'].round(4)
                        as_of_date = end_date
                        clean_df['Month'] = [
                            (as_of_date.replace(day=1) + pd.DateOffset(months=int(r['idx_offset']))).strftime('%Y-%b')
                            for _, r in clean_df.iterrows()
                        ]
                        clean_df['As Of'] = clean_df['as_of']
                        res = clean_df[['Contract', 'Month', 'Implied Rate', 'PX_LAST', 'As Of']].reset_index(drop=True)
                        if data_access is None:
                            cls._cached_ff = res
                        return res
        except Exception:
            pass
        return pd.DataFrame()

    @classmethod
    def fetch_inflation_metrics(cls, *, data_access=None, as_of=None) -> pd.DataFrame:
        """Load canonical CPI and breakeven inflation history through UnifiedDAO (no 2024 static mock)."""
        if data_access is None and cls._cached_inf is not None and not cls._cached_inf.empty:
            return cls._cached_inf.copy()
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=730)
        freq = 'ME' if pd.__version__ >= '2.2.0' else 'M'
        frames = []
        # Query CPI/PCE separately from live daily Breakevens so missing/older monthly prints don't trigger parquet fallback
        for sym_grp, rename_map in [
            (('CPI YOY Index',), {'CPI YOY Index': 'CPI Headline (YoY %)'}),
            (('PCE CMOM Index',), {'PCE CMOM Index': 'Core PCE (MoM %)'}),
            (('USGGBE10 Index', 'USGGBE05 Index', 'USGGBE02 Index'), {
                'USGGBE10 Index': '10Y Breakeven (%)',
                'USGGBE05 Index': '5Y Breakeven (%)',
                'USGGBE02 Index': '2Y Breakeven (%)',
            }),
        ]:
            try:
                prices = _load_close_history(sym_grp, start_date, end_date, data_access=data_access)
                if not prices.empty:
                    m = prices.resample(freq).last().rename(columns=rename_map)
                    frames.append(m)
            except Exception:
                continue
        # Supplement with canonical SQL daily_prices for CPI YOY Index if not yet version-stamped in DAO
        has_cpi = any('CPI Headline (YoY %)' in f.columns for f in frames)
        if not has_cpi:
            try:
                from sqlalchemy import text
                from src.core.db_pool import get_pooled_engine
                eng = get_pooled_engine("pikachu_v2")
                with eng.connect() as con:
                    rows = con.execute(
                        text("SELECT trade_date, close_price FROM daily_prices WHERE symbol = 'CPI YOY Index' AND trade_date >= :sd ORDER BY trade_date"),
                        {"sd": start_date},
                    ).fetchall()
                if rows:
                    cpi_s = pd.Series(
                        [float(r[1]) for r in rows],
                        index=pd.to_datetime([r[0] for r in rows]),
                        name='CPI Headline (YoY %)',
                    ).resample(freq).last()
                    frames.insert(0, cpi_s.to_frame())
            except Exception:
                pass
        if not frames:
            return pd.DataFrame()
        combined = pd.concat(frames, axis=1).sort_index(ascending=False).dropna(how='all').head(15)
        if not combined.empty and data_access is None:
            cls._cached_inf = combined
        return combined

    @staticmethod
    def compute_market_drivers(target_asset: str, window_size: int, *, data_access=None, as_of=None) -> pd.DataFrame:
        """
        Fetches historical data for target_asset and macro factors, computes returns,
        and runs variance decomposition.
        """
        engine = MarketDriverEngine()
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=730)
        # Exclude target_asset itself from explanatory factors to prevent duplicate-column DataFrame collisions (e.g. SPX Index)
        factors = {k: v for k, v in engine.default_factors.items() if v != target_asset}
        query_syms = tuple(dict.fromkeys([target_asset, *factors.values()]))
        prices = _load_close_history(query_syms, start_date, end_date, data_access=data_access)
        prices = prices.loc[:, ~prices.columns.duplicated()]
        if prices.empty or target_asset not in prices.columns:
            raise ValueError(f"Canonical close history unavailable for target asset: {target_asset}")
        df_target = prices[target_asset].ffill().pct_change(fill_method=None).dropna()
        factor_returns = pd.DataFrame(index=prices.index)
        for (name, ticker) in factors.items():
            if ticker not in prices.columns:
                continue
            price_series = prices[ticker]
            if 'USGG' in ticker or 'VIX' in ticker:
                factor_returns[name] = price_series.diff()
            else:
                factor_returns[name] = price_series.ffill().pct_change(fill_method=None)
        factor_returns = factor_returns.dropna()
        return engine.decompose_drivers(df_target, factor_returns, window=window_size)
# ---------------------------------------------------------------------------
# Bridgewater 4-Quadrant Macro Machine & TIPS Real Yield Decomposition
# ---------------------------------------------------------------------------

def classify_bridgewater_quadrant(growth_delta: float, inflation_delta: float) -> dict:
    """
    Classify macroeconomic state into the Ray Dalio / Bridgewater 4-Quadrant All-Weather regime:
    - Quadrant 1 (Growth > 0, Inflation > 0): Rising Growth, Rising Inflation (Reflation)
    - Quadrant 2 (Growth <= 0, Inflation > 0): Falling Growth, Rising Inflation (Stagflation)
    - Quadrant 3 (Growth <= 0, Inflation <= 0): Falling Growth, Falling Inflation (Deflation)
    - Quadrant 4 (Growth > 0, Inflation <= 0): Rising Growth, Falling Inflation (Goldilocks)

    Returns dict with keys:
        quadrant (1-4), name, growth_bias ('Rising'/'Falling'), inflation_bias ('Rising'/'Falling'),
        favored_assets (list[str]), unfavored_assets (list[str]), badge_color, regime_code.
    """
    g = float(growth_delta)
    inf = float(inflation_delta)

    if g > 0 and inf > 0:
        quadrant = 1
        name = "Rising Growth, Rising Inflation"
        growth_bias = "Rising"
        inflation_bias = "Rising"
        favored_assets = ["Commodities", "Equities", "EM", "Inflation-linked bonds"]
        unfavored_assets = ["Nominal US Treasuries", "Cash", "High-Grade Corporate Bonds"]
        badge_color = "warning"
        regime_code = "RISING_GROWTH_RISING_INFLATION"
        description = "Accelerating economic output with rising inflation. Real assets, commodities, and emerging equities outperform nominal fixed income."
    elif g <= 0 and inf > 0:
        quadrant = 2
        name = "Falling Growth, Rising Inflation (Stagflation)"
        growth_bias = "Falling"
        inflation_bias = "Rising"
        favored_assets = ["Commodities", "TIPS / Gold", "Cash"]
        unfavored_assets = ["Equities", "Nominal Bonds", "Corporate Credit"]
        badge_color = "danger"
        regime_code = "STAGFLATION"
        description = "Decelerating economic growth paired with rising inflation. Inflation-hedges, TIPS, gold, and cash protect real purchasing power."
    elif g <= 0 and inf <= 0:
        quadrant = 3
        name = "Falling Growth, Falling Inflation (Deflation)"
        growth_bias = "Falling"
        inflation_bias = "Falling"
        favored_assets = ["Nominal US Treasuries", "Quality Sovereign Bonds"]
        unfavored_assets = ["Commodities", "Equities", "High Yield"]
        badge_color = "info"
        regime_code = "DEFLATION"
        description = "Economic contraction alongside falling inflation. Nominal US Treasuries and high-quality sovereign duration provide maximum capital preservation."
    else:  # g > 0 and inf <= 0
        quadrant = 4
        name = "Rising Growth, Falling Inflation (Goldilocks)"
        growth_bias = "Rising"
        inflation_bias = "Falling"
        favored_assets = ["Equities", "Corporate Credit", "Growth Assets"]
        unfavored_assets = ["Commodities", "Cash", "TIPS"]
        badge_color = "success"
        regime_code = "GOLDILOCKS"
        description = "Expanding economic output with falling inflation pressures. Optimal environment for equities, corporate credit, and growth assets."

    return {
        "quadrant": quadrant,
        "name": name,
        "growth_bias": growth_bias,
        "inflation_bias": inflation_bias,
        "favored_assets": favored_assets,
        "unfavored_assets": unfavored_assets,
        "badge_color": badge_color,
        "regime_code": regime_code,
        "growth_delta": g,
        "inflation_delta": inf,
        "description": description,
    }


def decompose_treasury_yield(
    nominal_10y: float | None = None,
    tips_10y: float | None = None,
    breakeven_10y: float | None = None,
) -> dict:
    """
    Decompose 10Y US Treasury yields using the Fisher / TIPS identity:
    Nominal Yield = TIPS Real Yield + Breakeven Inflation Rate.

    If any one parameter is missing, it is calculated from the identity.
    Guarantees: abs(result['nominal_10y'] - (result['tips_real_10y'] + result['breakeven_10y'])) < 1e-6.
    Fallbacks if none provided: nominal=4.25%, tips=1.95%, breakeven=2.30%.
    """
    default_nominal = 4.25
    default_tips = 1.95
    default_breakeven = 2.30

    nom = float(nominal_10y) if nominal_10y is not None else None
    real = float(tips_10y) if tips_10y is not None else None
    be = float(breakeven_10y) if breakeven_10y is not None else None

    if nom is None and real is None and be is None:
        nom = default_nominal
        real = default_tips
        be = default_breakeven
    elif nom is None and real is not None and be is not None:
        nom = real + be
    elif real is None and nom is not None and be is not None:
        real = nom - be
    elif be is None and nom is not None and real is not None:
        be = nom - real
    elif nom is not None and real is None and be is None:
        be = default_breakeven
        real = nom - be
    elif real is not None and nom is None and be is None:
        be = default_breakeven
        nom = real + be
    elif be is not None and nom is None and real is None:
        nom = default_nominal
        real = nom - be
    else:
        # All three provided: enforce exact identity: Real = Nominal - Breakeven
        real = nom - be

    # Round to 6 decimal places to prevent binary floating-point representation drift
    nom = round(nom, 6)
    real = round(real, 6)
    be = round(nom - real, 6)

    identity_diff = abs(nom - (real + be))
    return {
        "nominal_10y": nom,
        "tips_real_10y": real,
        "tips_10y": real,
        "breakeven_10y": be,
        "formula": "Nominal = TIPS Real + 10Y Breakeven",
        "identity_verified": identity_diff < 1e-6,
        "identity_diff": identity_diff,
    }


def get_real_yield_decomposition_history(days: int = 180, *, data_access=None) -> pd.DataFrame:
    """
    Retrieve or construct historical time-series of 10Y Nominal yield, 10Y TIPS Real yield,
    and 10Y Breakeven inflation rate, strictly satisfying Nominal = Real + Breakeven for every date.
    Returns DataFrame with columns ['nominal_10y', 'tips_real_10y', 'breakeven_10y'].
    """
    end_date = _dt.date.today()
    start_date = end_date - _dt.timedelta(days=max(int(days * 1.6) + 30, 90))
    symbols = ['USGG10YR Index', 'USGGBE10 Index']

    prices = pd.DataFrame()
    try:
        prices = _load_close_history(symbols, start_date, end_date, data_access=data_access)
    except Exception:
        prices = pd.DataFrame()

    if not prices.empty and 'USGG10YR Index' in prices.columns and 'USGGBE10 Index' in prices.columns:
        sub = prices[['USGG10YR Index', 'USGGBE10 Index']].dropna()
        if len(sub) >= 10:
            nom_s = sub['USGG10YR Index'].astype(float)
            be_s = sub['USGGBE10 Index'].astype(float)
            real_s = nom_s - be_s
            df = pd.DataFrame({
                'nominal_10y': nom_s,
                'tips_real_10y': real_s,
                'breakeven_10y': be_s
            }, index=sub.index).tail(days)
            df['tips_real_10y'] = df['nominal_10y'] - df['breakeven_10y']
            return df

    empty_df = pd.DataFrame(columns=['nominal_10y', 'tips_real_10y', 'breakeven_10y'])
    empty_df.attrs['data_status'] = 'UNAVAILABLE'
    return empty_df


def get_unified_macro_regime(lookback_days: int = 365, *, data_access=None) -> dict:
    """
    Canonical single source of truth for macro regime classification across
    Bridgewater 4-Quadrant, Business Cycle Tracker, and Regime Model tab.
    Fails closed with data_status='UNAVAILABLE' when regime probabilities are empty.
    """
    regime_df = MacroMonitorEngine.get_regime_probabilities(lookback_days, data_access=data_access)
    if regime_df is None or regime_df.empty or 'Dominant_Regime' not in regime_df.columns:
        return {
            'quadrant': None,
            'name': 'Data Unavailable',
            'growth_bias': 'Unknown',
            'inflation_bias': 'Unknown',
            'favored_assets': [],
            'unfavored_assets': [],
            'badge_color': 'secondary',
            'regime_code': 'UNAVAILABLE',
            'growth_delta': None,
            'inflation_delta': None,
            'description': 'Regime model data unavailable; no fallback quadrant substituted.',
            'dominant_regime': 'Unknown',
            'as_of': str(_dt.date.today()),
            'data_status': 'UNAVAILABLE',
        }

    last_r = regime_df.iloc[-1]
    dominant = str(last_r['Dominant_Regime'])
    as_of = str(regime_df.index[-1])[:10]
    raw_g = float(
        (last_r.get('Expansion', 0.0) + 0.5 * last_r.get('Recovery', 0.0))
        - (last_r.get('Contraction', 0.0) + 0.5 * last_r.get('Slowdown', 0.0))
    )
    growth_delta = max(0.05, abs(raw_g)) if dominant in ('Expansion', 'Recovery') else -max(0.05, abs(raw_g))

    inf_delta = 0.0
    try:
        be_hist = get_real_yield_decomposition_history(180, data_access=data_access)
        if be_hist is not None and not be_hist.empty and 'breakeven_10y' in be_hist.columns:
            be_s = pd.to_numeric(be_hist['breakeven_10y'], errors='coerce').dropna()
            if len(be_s) >= 20:
                sd = float(be_s.std())
                inf_delta = float((be_s.iloc[-1] - be_s.mean()) / sd) if sd > 1e-6 else 0.0
    except Exception:
        inf_delta = 0.0

    quad = classify_bridgewater_quadrant(round(growth_delta, 3), round(inf_delta, 3))
    quad['dominant_regime'] = dominant
    quad['as_of'] = as_of
    quad['data_status'] = 'VALID'
    return quad


def get_current_bridgewater_regime(*, data_access=None) -> dict:
    """Return the unified canonical Bridgewater regime (delegates to get_unified_macro_regime)."""
    return get_unified_macro_regime(365, data_access=data_access)


MacroMonitorEngine.classify_bridgewater_quadrant = staticmethod(classify_bridgewater_quadrant)
MacroMonitorEngine.decompose_treasury_yield = staticmethod(decompose_treasury_yield)
MacroMonitorEngine.get_real_yield_decomposition_history = staticmethod(get_real_yield_decomposition_history)
MacroMonitorEngine.get_unified_macro_regime = staticmethod(get_unified_macro_regime)
MacroMonitorEngine.get_current_bridgewater_regime = staticmethod(get_current_bridgewater_regime)
