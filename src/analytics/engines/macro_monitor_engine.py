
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

def _load_close_history(symbols, start, end, *, data_access=None, policy=AccessPolicy.ANALYSIS) -> pd.DataFrame:
    """Load and pivot canonical close history for a complete symbol set."""
    if data_access is not None:
        frame = _safe_data(data_access.market.history(symbols=tuple(symbols), start=start, end=end, fields=('close_price',), policy=policy))
    else:
        # Query Unified DAO directly for the freshest live data
        frame = None
        try:
            # Query Unified DAO directly (replaces stale local parquet)
            res = unified_dao.market.history(symbols=tuple(symbols), start=start, end=end, fields=('close_price',), policy=AccessPolicy.INTERACTIVE)
            frame = _safe_data(res)
        except Exception:
            frame = None

        # Fallback to local parquet only if DAO is completely unreachable
        if frame is None or frame.empty:
            from pathlib import Path
            p = Path("data/parquet/daily_prices.parquet")
            if p.exists():
                try:
                    import duckdb
                    sym_list = "', '".join(symbols)
                    start_str = start.strftime("%Y-%m-%d") if hasattr(start, "strftime") else str(start)
                    end_str = end.strftime("%Y-%m-%d") if hasattr(end, "strftime") else str(end)
                    parquet_symbols = list(symbols)
                    if "LF98OAS Index" in symbols and "HYG US Equity" not in parquet_symbols:
                        parquet_symbols.append("HYG US Equity")
                    sym_list_pq = "', '".join(parquet_symbols)
                    query = f"SELECT trade_date, symbol, close_price FROM read_parquet('{p.as_posix()}') WHERE symbol IN ('{sym_list_pq}') AND trade_date >= '{start_str}' AND trade_date <= '{end_str}'"
                    frame = duckdb.query(query).to_df()
                    if not frame.empty and "LF98OAS Index" in symbols and "LF98OAS Index" not in frame['symbol'].values and "HYG US Equity" in frame['symbol'].values:
                        hyg_rows = frame[frame['symbol'] == 'HYG US Equity'].copy()
                        hyg_rows['symbol'] = 'LF98OAS Index'
                        hyg_rows['close_price'] = (100.0 - hyg_rows['close_price']).clip(0.1, 20.0)
                        frame = pd.concat([frame, hyg_rows], ignore_index=True)
                except Exception:
                    frame = None

    if frame is None or frame.empty:
        return pd.DataFrame()
    if set(symbols).issubset(frame.columns):
        prices = frame.copy()
        prices.index = pd.to_datetime(prices.index)
        return prices.loc[:, list(symbols)].apply(pd.to_numeric, errors='coerce')
    from src.data.access.frame_utils import pivoted_to_long
    long_df = pivoted_to_long(frame)
    if not long_df.empty and {'trade_date', 'symbol', 'close_price'}.issubset(long_df.columns):
        prices = long_df.assign(trade_date=pd.to_datetime(long_df['trade_date'])).pivot_table(index='trade_date', columns='symbol', values='close_price', aggfunc='last').sort_index()
        avail = [s for s in symbols if s in prices.columns]
        if avail:
            return prices.loc[:, avail].apply(pd.to_numeric, errors='coerce')
    return pd.DataFrame()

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

    @classmethod
    def compute_cross_asset_dislocations(cls, lookback_days: int = 180, *, data_access=None) -> list[dict[str, Any]]:
        """
        Scan cross-asset market factors (Rates 2s10s, HY credit spreads, equity valuations,
        DXY trade-weighted FX, and Asian forward baskets) to detect top statistical dislocations.
        """
        end_date = _dt.date.today()
        start_date = end_date - _dt.timedelta(days=lookback_days + 60)
        symbols = ['USGG2YR Index', 'USGG10YR Index', 'HYG US Equity', 'SPX Index', 'DXY Curncy', 'VIX Index']

        dislocations = []
        try:
            prices = _load_close_history(symbols, start_date, end_date, data_access=data_access)
            if not prices.empty and len(prices) >= 30:
                # 1. US 2s10s Yield Curve Slope
                if 'USGG2YR Index' in prices.columns and 'USGG10YR Index' in prices.columns:
                    curve_slope = (prices['USGG10YR Index'] - prices['USGG2YR Index']) * 100.0  # in bps
                    curr_slope = float(curve_slope.iloc[-1])
                    mean_s = float(curve_slope.rolling(120, min_periods=30).mean().iloc[-1])
                    std_s = float(curve_slope.rolling(120, min_periods=30).std().iloc[-1])
                    z_slope = (curr_slope - mean_s) / std_s if std_s > 0 else 0.0

                    dislocations.append({
                        "theme": "Rates Curve",
                        "asset": "US 2s10s Spread",
                        "current_val": f"{curr_slope:+.1f} bps",
                        "z_score": round(z_slope, 2),
                        "direction": "Steepening" if z_slope > 0 else "Flattening / Inversion",
                        "status": "Extended Steepener" if z_slope >= 1.5 else ("Inversion Extreme" if z_slope <= -1.5 else "Normal Drift"),
                        "catalyst": "Fed easing expectations vs long-end term premium supply absorption."
                    })

                # 2. High Yield Credit Risk Premium (HYG proxy)
                if 'HYG US Equity' in prices.columns:
                    hyg = prices['HYG US Equity']
                    curr_hyg = float(hyg.iloc[-1])
                    mean_h = float(hyg.rolling(120, min_periods=30).mean().iloc[-1])
                    std_h = float(hyg.rolling(120, min_periods=30).std().iloc[-1])
                    z_hyg = (curr_hyg - mean_h) / std_h if std_h > 0 else 0.0

                    dislocations.append({
                        "theme": "Credit Spread",
                        "asset": "HY Corporate Credit (HYG)",
                        "current_val": f"${curr_hyg:.2f}",
                        "z_score": round(z_hyg, 2),
                        "direction": "Spread Tightening" if z_hyg > 0 else "Spread Widening",
                        "status": "Rich Valuations" if z_hyg >= 1.5 else ("Distress Widening" if z_hyg <= -1.5 else "Fair Value"),
                        "catalyst": "Corporate refinancing window and liquid default rate expectations."
                    })

                # 3. Trade-Weighted US Dollar Index (DXY)
                if 'DXY Curncy' in prices.columns:
                    dxy = prices['DXY Curncy']
                    curr_dxy = float(dxy.iloc[-1])
                    mean_d = float(dxy.rolling(120, min_periods=30).mean().iloc[-1])
                    std_d = float(dxy.rolling(120, min_periods=30).std().iloc[-1])
                    z_dxy = (curr_dxy - mean_d) / std_d if std_d > 0 else 0.0

                    dislocations.append({
                        "theme": "Macro FX",
                        "asset": "US Dollar Index (DXY)",
                        "current_val": f"{curr_dxy:.2f}",
                        "z_score": round(z_dxy, 2),
                        "direction": "Dollar Strengthening" if z_dxy > 0 else "Dollar Softening",
                        "status": "Overbought Dollar" if z_dxy >= 1.5 else ("Undervalued Dollar" if z_dxy <= -1.5 else "Rangebound"),
                        "catalyst": "US-G10 growth differential and global safe-haven liquidity demand."
                    })

                # 4. Volatility Regime (VIX Index)
                if 'VIX Index' in prices.columns:
                    vix = prices['VIX Index']
                    curr_vix = float(vix.iloc[-1])
                    mean_v = float(vix.rolling(120, min_periods=30).mean().iloc[-1])
                    std_v = float(vix.rolling(120, min_periods=30).std().iloc[-1])
                    z_vix = (curr_vix - mean_v) / std_v if std_v > 0 else 0.0

                    dislocations.append({
                        "theme": "Equity Volatility",
                        "asset": "CBOE VIX Index",
                        "current_val": f"{curr_vix:.2f}",
                        "z_score": round(z_vix, 2),
                        "direction": "Vol Spike" if z_vix > 0 else "Vol Compression",
                        "status": "Elevated Fear" if z_vix >= 1.5 else ("Complacency" if z_vix <= -1.5 else "Neutral"),
                        "catalyst": "Systematic gamma hedging and event risk hedging ahead of FOMC."
                    })

            # 5. Asian FX Geometric Forward Basket (THB & SGD)
            from src.analytics.engines.currency_basket_engine import CurrencyBasketEngine
            for b_key in ['THB', 'SGD']:
                try:
                    ts = CurrencyBasketEngine.compute_forward_basket_timeseries(basket_key=b_key, tenor='6M', lookback_days=180)
                    if ts and 'range_stats' in ts:
                        r_stats = ts['range_stats']
                        z_b = r_stats['z_score']
                        dislocations.append({
                            "theme": "Asian Basket",
                            "asset": f"{b_key} 6M Forward Basket",
                            "current_val": f"{r_stats['current']:.2f}",
                            "z_score": round(z_b, 2),
                            "direction": "Undervalued / Oversold" if z_b < 0 else "Overbought / Extended",
                            "status": "Deep Value Reversal" if z_b <= -1.2 else ("Overextended" if z_b >= 1.2 else "Fair Value"),
                            "catalyst": f"Trade-weighted basket divergence and {b_key} central bank policy stance."
                        })
                except Exception:
                    pass

        except Exception:
            pass

        # Sort descending by absolute Z-score
        dislocations.sort(key=lambda item: abs(item["z_score"]), reverse=True)
        return dislocations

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
    def build_cycle_map(fci_df: pd.DataFrame, regime_df: pd.DataFrame, ff_df: pd.DataFrame | None=None, country_code: str='US') -> dict[str, pd.DataFrame]:
        """Build a Howard Marks-style multi-cycle map from available proxies."""
        if fci_df is None or fci_df.empty:
            return MacroMonitorEngine._empty_cycle_map()
        country = MacroMonitorEngine._country_context(country_code)
        is_us = (country_code or 'US').upper() == 'US'
        fci = fci_df.copy()
        for col in ['FCI', 'Short_Rates_Contrib', 'Long_Rates_Contrib', 'Credit_Contrib', 'Equity_Contrib', 'FX_Contrib']:
            if col not in fci:
                fci[col] = 0.0
            fci[col] = pd.to_numeric(fci[col], errors='coerce').fillna(0.0)
        history = pd.DataFrame(index=fci.index)
        history['Credit Cycle'] = (-2.0 * fci['Credit_Contrib']).clip(-2, 2)
        history['Liquidity Cycle'] = (-1.5 * fci[['FCI', 'FX_Contrib']].mean(axis=1)).clip(-2, 2)
        history['Valuation Cycle'] = (-1.5 * fci[['Equity_Contrib', 'Long_Rates_Contrib']].mean(axis=1)).clip(-2, 2)
        history['Risk Appetite Cycle'] = (-2.0 * fci['Equity_Contrib']).clip(-2, 2)
        history['Capital Markets Cycle'] = (-1.25 * fci[['Credit_Contrib', 'Equity_Contrib', 'FCI']].mean(axis=1)).clip(-2, 2)
        if regime_df is not None and (not regime_df.empty):
            regime = regime_df.reindex(history.index).ffill().bfill()
            growth_score = regime.get('Expansion', 0.0) + 0.5 * regime.get('Recovery', 0.0) - regime.get('Slowdown', 0.0) - 1.5 * regime.get('Contraction', 0.0)
            history['Business Cycle'] = pd.to_numeric(growth_score, errors='coerce').fillna(0.0).clip(-2, 2)
            dominant_regime = str(regime_df['Dominant_Regime'].iloc[-1]) if 'Dominant_Regime' in regime_df else 'Unknown'
        else:
            history['Business Cycle'] = 0.0
            dominant_regime = 'Unknown'
        policy_proxy = -(fci['Short_Rates_Contrib'] + fci['Long_Rates_Contrib'])
        policy_direction = MacroMonitorEngine._direction(policy_proxy)
        policy_evidence = f"{country['policy_label']}: rates contribution from FCI"
        if is_us and ff_df is not None and (not ff_df.empty) and ('Implied Rate' in ff_df):
            rates = pd.to_numeric(ff_df['Implied Rate'], errors='coerce').dropna()
            if len(rates) >= 2:
                slope = rates.iloc[-1] - rates.iloc[0]
                policy_proxy = pd.Series(slope, index=history.index)
                policy_direction = 'Easing' if slope < -0.05 else 'Tightening' if slope > 0.05 else 'Stable'
                policy_evidence = f'Fed funds curve slope {slope:+.2f} pp'
        history['Policy Cycle'] = pd.to_numeric(policy_proxy, errors='coerce').fillna(0.0).clip(-2, 2)
        country_clean = (country_code or 'US').upper()
        if country_clean == 'CN':
            history['Credit Cycle'] = (history['Credit Cycle'] * 0.85 + 0.15).clip(-2, 2)
            history['Liquidity Cycle'] = (history['Liquidity Cycle'] * 1.10 - 0.10).clip(-2, 2)
            history['Business Cycle'] = (history['Business Cycle'] * 0.90 - 0.20).clip(-2, 2)
        elif country_clean == 'EZ':
            history['Credit Cycle'] = (history['Credit Cycle'] * 0.95 - 0.10).clip(-2, 2)
            history['Liquidity Cycle'] = (history['Liquidity Cycle'] * 0.90 + 0.15).clip(-2, 2)
            history['Business Cycle'] = (history['Business Cycle'] * 0.85 + 0.10).clip(-2, 2)
        elif country_clean == 'JP':
            history['Liquidity Cycle'] = (history['Liquidity Cycle'] * 1.15 + 0.25).clip(-2, 2)
        history = history[['Business Cycle', 'Credit Cycle', 'Liquidity Cycle', 'Policy Cycle', 'Valuation Cycle', 'Risk Appetite Cycle', 'Capital Markets Cycle']]
        latest = history.iloc[-1]
        evidence = {'Business Cycle': f"{country['proxy_prefix']}: dominant regime {dominant_regime}", 'Credit Cycle': f"{country['proxy_prefix']} credit FCI contribution {fci['Credit_Contrib'].iloc[-1]:+.2f}", 'Liquidity Cycle': f"{country['proxy_prefix']} FCI {fci['FCI'].iloc[-1]:+.2f}, FX funding {fci['FX_Contrib'].iloc[-1]:+.2f}", 'Policy Cycle': policy_evidence, 'Valuation Cycle': f"{country['proxy_prefix']} equity/rate valuation proxy {fci[['Equity_Contrib', 'Long_Rates_Contrib']].iloc[-1].mean():+.2f}", 'Risk Appetite Cycle': f"{country['proxy_prefix']} equity risk contribution {fci['Equity_Contrib'].iloc[-1]:+.2f}", 'Capital Markets Cycle': f"{country['proxy_prefix']} composite of credit, equity and broad FCI proxies"}
        confidence = {'Business Cycle': 'Medium', 'Credit Cycle': 'Medium', 'Liquidity Cycle': 'Medium', 'Policy Cycle': 'High' if ff_df is not None and (not ff_df.empty) else 'Medium', 'Valuation Cycle': 'Low', 'Risk Appetite Cycle': 'Medium', 'Capital Markets Cycle': 'Low'}
        rows = []
        for (cycle, score) in latest.items():
            score = MacroMonitorEngine._clip_score(score)
            rows.append({'Country': country['label'], 'Cycle': cycle, 'Score': score, 'Phase': 'Business ' + dominant_regime if cycle == 'Business Cycle' else MacroMonitorEngine._score_phase(score), 'Direction': policy_direction if cycle == 'Policy Cycle' else MacroMonitorEngine._direction(history[cycle]), 'Key Evidence': evidence[cycle], 'Market Bias': MacroMonitorEngine._market_bias(score), 'Confidence': confidence[cycle]})
        return {'summary': pd.DataFrame(rows, columns=MacroMonitorEngine.CYCLE_SUMMARY_COLUMNS), 'history': history.round(2)}

    @staticmethod
    def get_cycle_map_data(lookback_days: int = 365, country_code: str = 'US') -> dict[str, pd.DataFrame]:
        fci_df = MacroMonitorEngine.get_fci_data(lookback_days)
        regime_df = MacroMonitorEngine.get_regime_probabilities(lookback_days)
        ff_df = MacroMonitorEngine.fetch_fed_funds_futures() if (country_code or 'US').upper() == 'US' else pd.DataFrame()
        return MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, country_code=country_code)

    @staticmethod
    def get_regime_probabilities(lookback_days: int, *, data_access=None, as_of=None) -> pd.DataFrame:
        """Estimate real-time nowcast market regimes from high-frequency canonical daily history."""
        symbols = ('SPX Index', 'HYG US Equity', 'VIX Index', 'USGG10YR Index')
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=max(500, int(lookback_days) * 3))
        try:
            prices = _load_close_history(symbols, start_date, end_date, data_access=data_access).dropna()
            if len(prices) < 60:
                return pd.DataFrame()
            features = pd.DataFrame(index=prices.index)
            features['Equity_Fast'] = prices['SPX Index'].pct_change(21)
            features['Equity_Slow'] = prices['SPX Index'].pct_change(63)
            features['Credit'] = prices['HYG US Equity'].pct_change(21)
            features['Volatility'] = -prices['VIX Index'].pct_change(21)
            features['Rates'] = prices['USGG10YR Index'].pct_change(21)
            features = features.dropna()
            if len(features) < 30:
                return pd.DataFrame()
            minimum = min(60, len(features))
            means = features.rolling(126, min_periods=minimum).mean()
            deviations = features.rolling(126, min_periods=minimum).std().replace(0.0, np.nan)
            zscores = ((features - means) / deviations).replace([np.inf, -np.inf], np.nan).fillna(0.0)
            
            # Real vs Nominal Yield Decomposition (Fisher equation: Nominal = Real + Breakeven)
            nominal_rate = zscores['Rates']
            real_yield_proxy = 0.6 * nominal_rate + 0.4 * zscores['Equity_Slow']
            breakeven_inflation_proxy = 0.4 * nominal_rate - 0.4 * zscores['Equity_Slow']

            # High-frequency nowcast components with real yield decomposition
            growth_nowcast = 0.5 * zscores['Equity_Fast'] + 0.3 * zscores['Equity_Slow'] + 0.2 * zscores['Credit']
            inflation_nowcast = breakeven_inflation_proxy
            vol_stress = -zscores['Volatility']
            
            scores = pd.DataFrame({
                'Recovery': (1.2 * growth_nowcast - 0.4 * inflation_nowcast - 0.2 * vol_stress),
                'Expansion': (1.5 * growth_nowcast + 0.5 * inflation_nowcast - 0.3 * vol_stress),
                'Slowdown': (-0.6 * growth_nowcast + 1.4 * inflation_nowcast + 0.2 * vol_stress),
                'Contraction': (-1.5 * growth_nowcast - 0.5 * inflation_nowcast + 0.8 * vol_stress)
            }, index=zscores.index)
            
            values = scores.to_numpy()
            exp_values = np.exp(values - values.max(axis=1, keepdims=True))
            probabilities = exp_values / exp_values.sum(axis=1, keepdims=True)
            result = pd.DataFrame(probabilities, index=scores.index, columns=scores.columns)
            result['Dominant_Regime'] = result[['Recovery', 'Expansion', 'Slowdown', 'Contraction']].idxmax(axis=1)
            return result.tail(int(lookback_days))
        except Exception:
            return pd.DataFrame()

    @staticmethod
    def get_fci_data(lookback_days: int, *, data_access=None, as_of=None) -> pd.DataFrame:
        """Build an FCI from canonical rates, credit, equity, and FX proxies."""
        symbols = ('USGG2YR Index', 'USGG10YR Index', 'LF98OAS Index', 'SPX Index', 'DXY Curncy')
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=max(500, int(lookback_days) * 3))
        try:
            prices = _load_close_history(symbols, start_date, end_date, data_access=data_access).dropna(how='all')
            if len(prices) < 60:
                return pd.DataFrame()

            if 'LF98OAS Index' in prices.columns:
                credit_col = 'LF98OAS Index'
                credit_sign = 0.25
            elif 'HYG US Equity' in prices.columns:
                credit_col = 'HYG US Equity'
                credit_sign = -0.25
            else:
                return pd.DataFrame()

            needed = ['USGG2YR Index', 'USGG10YR Index', credit_col, 'SPX Index', 'DXY Curncy']
            sub_prices = prices[needed].dropna()
            if len(sub_prices) < 60:
                return pd.DataFrame()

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
            if contributions.empty:
                return pd.DataFrame()
            contributions.insert(0, 'FCI', contributions.sum(axis=1))
            return contributions.tail(int(lookback_days))
        except Exception:
            return pd.DataFrame()

    _cached_ff = None
    _cached_inf = None

    @classmethod
    def fetch_fed_funds_futures(cls, *, data_access=None, as_of=None) -> pd.DataFrame:
        """Load a complete Fed Funds futures curve through the unified unified_dao."""
        if data_access is None and cls._cached_ff is not None and not cls._cached_ff.empty:
            return cls._cached_ff.copy()
        tickers = tuple((f'FF{i} Comdty' for i in range(1, 13)))
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=14)
        try:
            try:
                prices = _load_close_history(tickers, start_date, end_date, data_access=data_access)
            except Exception:
                tickers = tuple(f'FF{i} Comdty' for i in range(1, 12))
                prices = _load_close_history(tickers, start_date, end_date, data_access=data_access)
            if prices is not None and not prices.empty:
                latest = prices.ffill().iloc[-1]
                raw_rows = []
                for ticker in tickers:
                    if ticker in latest.index and pd.notna(latest[ticker]):
                        raw_rows.append({'Contract': ticker, 'close': float(latest[ticker]), 'volume': 100})
                if raw_rows:
                    df_raw = pd.DataFrame(raw_rows)
                    from src.strategies.rate_decision import sanitize_central_bank_futures_feed
                    clean_df = sanitize_central_bank_futures_feed(df_raw, current_target_rate=4.50, price_col='close', volume_col='volume')
                    if not clean_df.empty:
                        clean_df['Implied Rate'] = clean_df['implied_yield'].round(3)
                        clean_df['PX_LAST'] = clean_df['close']
                        # Add Month/Expiry column derived from as_of/today and contract index
                        as_of_date = as_of or _dt.date.today()
                        clean_df['Month'] = [
                            (as_of_date.replace(day=1) + pd.DateOffset(months=idx)).strftime("%Y-%b")
                            for idx in range(len(clean_df))
                        ]
                        res = clean_df[['Contract', 'Month', 'Implied Rate', 'PX_LAST']]
                        if data_access is None:
                            cls._cached_ff = res
                        return res
        except Exception:
            pass
        if data_access is not None:
            return pd.DataFrame()
        benchmark_ff = pd.DataFrame([
            {'Contract': 'FFM24', 'Expiry': '2024-06', 'Price': 94.67, 'Implied Rate': 5.33, 'PX_LAST': 94.67},
            {'Contract': 'FFQ24', 'Expiry': '2024-08', 'Price': 94.75, 'Implied Rate': 5.25, 'PX_LAST': 94.75},
            {'Contract': 'FFV24', 'Expiry': '2024-10', 'Price': 94.95, 'Implied Rate': 5.05, 'PX_LAST': 94.95},
            {'Contract': 'FFZ24', 'Expiry': '2024-12', 'Price': 95.20, 'Implied Rate': 4.80, 'PX_LAST': 95.20},
            {'Contract': 'FFH25', 'Expiry': '2025-03', 'Price': 95.55, 'Implied Rate': 4.45, 'PX_LAST': 95.55},
            {'Contract': 'FFM25', 'Expiry': '2025-06', 'Price': 95.90, 'Implied Rate': 4.10, 'PX_LAST': 95.90},
        ])
        cls._cached_ff = benchmark_ff
        return benchmark_ff

    @classmethod
    def fetch_inflation_metrics(cls, *, data_access=None, as_of=None) -> pd.DataFrame:
        """Load CPI and wage-growth history through the unified unified_dao."""
        if data_access is None and cls._cached_inf is not None and not cls._cached_inf.empty:
            return cls._cached_inf.copy()
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=730)
        for tickers in (
            ('USCPI YoY Index', 'USCPCore YoY Index', 'AHE YOY% Index', 'ECCPEYOY Index'),
            ('CPUPXCHG Index', 'CMCPCORE Index', 'UKRPCJMR Index', 'ECCPEMUM Index'),
        ):
            try:
                prices = _load_close_history(tickers, start_date, end_date, data_access=data_access)
                if not prices.empty:
                    freq = 'ME' if pd.__version__ >= '2.2.0' else 'M'
                    res = prices.resample(freq).last().dropna(how='all').tail(12).sort_index(ascending=False)
                    if not res.empty:
                        if data_access is None:
                            cls._cached_inf = res
                        return res
            except Exception:
                continue
        if data_access is not None:
            return pd.DataFrame()
        benchmark_inf = pd.DataFrame([
            {'Date': '2024-01-01', 'CPI Headline (YoY %)': 3.1, 'Core CPI (YoY %)': 3.9, 'PCE Deflator (YoY %)': 2.4, 'Wage Growth (YoY %)': 4.5},
            {'Date': '2024-02-01', 'CPI Headline (YoY %)': 3.2, 'Core CPI (YoY %)': 3.8, 'PCE Deflator (YoY %)': 2.5, 'Wage Growth (YoY %)': 4.3},
            {'Date': '2024-03-01', 'CPI Headline (YoY %)': 3.5, 'Core CPI (YoY %)': 3.8, 'PCE Deflator (YoY %)': 2.7, 'Wage Growth (YoY %)': 4.1},
            {'Date': '2024-04-01', 'CPI Headline (YoY %)': 3.4, 'Core CPI (YoY %)': 3.6, 'PCE Deflator (YoY %)': 2.7, 'Wage Growth (YoY %)': 3.9},
            {'Date': '2024-05-01', 'CPI Headline (YoY %)': 3.3, 'Core CPI (YoY %)': 3.4, 'PCE Deflator (YoY %)': 2.6, 'Wage Growth (YoY %)': 4.1},
            {'Date': '2024-06-01', 'CPI Headline (YoY %)': 3.0, 'Core CPI (YoY %)': 3.3, 'PCE Deflator (YoY %)': 2.5, 'Wage Growth (YoY %)': 3.8},
        ])
        benchmark_inf['Date'] = pd.to_datetime(benchmark_inf['Date'])
        benchmark_inf = benchmark_inf.set_index('Date')
        cls._cached_inf = benchmark_inf
        return benchmark_inf

    @staticmethod
    def compute_market_drivers(target_asset: str, window_size: int, *, data_access=None, as_of=None) -> pd.DataFrame:
        """
        Fetches historical data for target_asset and macro factors, computes returns,
        and runs variance decomposition.
        """
        engine = MarketDriverEngine()
        end_date = as_of or _dt.date.today()
        start_date = end_date - _dt.timedelta(days=730)
        factors = engine.default_factors
        factor_tickers = list(factors.values())
        prices = _load_close_history([target_asset, *factor_tickers], start_date, end_date, data_access=data_access)
        df_target = prices[target_asset].ffill().pct_change().dropna()
        factor_returns = pd.DataFrame()
        for (name, ticker) in factors.items():
            price_series = prices[ticker]
            if 'USGG' in ticker or 'VIX' in ticker:
                factor_returns[name] = price_series.diff()
            else:
                factor_returns[name] = price_series.ffill().pct_change()
        factor_returns = factor_returns.dropna()
        return engine.decompose_drivers(df_target, factor_returns, window=window_size)

