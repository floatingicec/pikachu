
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import logging
from src.data import dao, unified_dao
logger = logging.getLogger(__name__)

_RV_ALIASES: dict[str, str] = {
    "XAUUSD": "XAU Curncy",
    "GOLD": "XAU Curncy",
    "XAU": "XAU Curncy",
    "GC1": "GC1 Comdty",
    "US10Y": "USGG10YR Index",
    "USGG10YR": "USGG10YR Index",
    "US2Y": "USGG2YR Index",
    "USGG2YR": "USGG2YR Index",
    "USGGBE10": "USGGBE10 Index",
    "BE10Y": "USGGBE10 Index",
    "US10Y_BE": "USGGBE10 Index",
    "US10Y_REAL": "US10Y_REAL",
    "TIPS10Y": "US10Y_REAL",
    "DFII10": "US10Y_REAL",
    "GTII10": "US10Y_REAL",
    "GTII10 GOVT": "US10Y_REAL",
    "REAL10Y": "US10Y_REAL",
    "EURUSD": "EURUSD Curncy",
    "GBPUSD": "GBPUSD Curncy",
    "USDJPY": "USDJPY Curncy",
    "AUDUSD": "AUDUSD Curncy",
    "NZDUSD": "NZDUSD Curncy",
    "USDCNH": "USDCNH Curncy",
    "SPX": "SPX Index",
    "DXY": "DXY Index",
    "CL1": "CL1 Comdty",
    "WTI": "CL1 Comdty",
    "HG1": "HG1 Comdty",
}


def resolve_rv_symbol(raw_symbol: str) -> str:
    """Normalize shorthand RV ticker aliases to canonical DAO symbols or synthetic US10Y_REAL."""
    cleaned = str(raw_symbol or "").strip()
    if not cleaned:
        return ""
    return _RV_ALIASES.get(cleaned.upper(), cleaned)


def _compute_causal_spread_zscore(
    y: pd.Series, x: pd.Series, window: int = 60, min_periods: int = 30
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Compute strictly causal out-of-sample rolling/expanding OLS hedge ratio, spread, and Z-score."""
    cov_roll = y.rolling(window, min_periods=min_periods).cov(x)
    var_roll = x.rolling(window, min_periods=min_periods).var().replace(0.0, np.nan)
    cov_exp = y.expanding(min_periods=min(min_periods, len(y))).cov(x)
    var_exp = x.expanding(min_periods=min(min_periods, len(x))).var().replace(0.0, np.nan)
    beta_raw = (cov_roll / var_roll).combine_first(cov_exp / var_exp)

    y_mean = y.rolling(window, min_periods=min_periods).mean().combine_first(y.expanding(min_periods=min(min_periods, len(y))).mean())
    x_mean = x.rolling(window, min_periods=min_periods).mean().combine_first(x.expanding(min_periods=min(min_periods, len(x))).mean())
    alpha_raw = y_mean - beta_raw * x_mean

    # Lag regression parameters by 1 bar so spread[t] only uses information available at t-1
    beta_lag = beta_raw.shift(1).bfill()
    alpha_lag = alpha_raw.shift(1).bfill()
    spread = y - (alpha_lag + beta_lag * x)

    s_mean = spread.rolling(window, min_periods=20).mean().combine_first(spread.expanding(min_periods=10).mean()).shift(1)
    s_std = spread.rolling(window, min_periods=20).std().combine_first(spread.expanding(min_periods=10).std()).shift(1).replace(0.0, np.nan)
    zscore = ((spread - s_mean) / s_std).replace([np.inf, -np.inf], np.nan)
    return beta_raw, spread, zscore


class RelativeValueEngine:
    """
    Engine for Statistical Arbitrage and Relative Value Pair Trading analysis.
    Computes Cointegration, Hedge Ratios, Spread Z-Scores, and generates presentation-ready Plotly charts.
    """

    def __init__(self, data_access=None):
        self._data_access = data_access or dao
        try:
            import statsmodels.tsa.stattools as ts
            import statsmodels.api as sm
            self.ts = ts
            self.sm = sm
            self.statsmodels_available = True
        except ImportError:
            self.statsmodels_available = False
            logger.warning('[RelativeValueEngine] statsmodels not available. Pair trading stats will be disabled.')

    def _fetch_pair_data(self, asset1: str, asset2: str, lookback_days: int = 500) -> pd.DataFrame:
        """Load aligned canonical closing prices (DB-only, supporting aliases & US10Y_REAL)."""
        import datetime as dt
        from src.data.access.live_helpers import load_live_history

        sym1 = resolve_rv_symbol(asset1)
        sym2 = resolve_rv_symbol(asset2)
        if not sym1 or not sym2:
            raise RuntimeError("Both Asset 1 and Asset 2 tickers are required.")

        fetch_syms: list[str] = []
        for s in (sym1, sym2):
            if s == "US10Y_REAL":
                fetch_syms.extend(["USGG10YR Index", "USGGBE10 Index"])
            else:
                fetch_syms.append(s)
        fetch_syms = list(dict.fromkeys(fetch_syms))

        end = dt.date.today()
        start = end - dt.timedelta(days=int(lookback_days))
        frame = _safe_data(
            load_live_history(
                unified_dao,
                symbols=tuple(fetch_syms),
                start=start,
                end=end,
                fields=('close_price',),
                allow_ingest=False,
            )
        )
        if frame is None or frame.empty:
            raise RuntimeError(
                f"No canonical history found for {sym1}, {sym2}. "
                "Try: XAU Curncy, US10Y_REAL, USGG10YR Index, EURUSD Curncy, USDJPY Curncy, CL1 Comdty."
            )
        required = {'trade_date', 'symbol', 'close_price'}
        if required.issubset(frame.columns):
            prices = frame.assign(trade_date=pd.to_datetime(frame['trade_date'])).pivot(index='trade_date', columns='symbol', values='close_price').sort_index()
        else:
            prices = frame.copy()
            prices.index = pd.to_datetime(prices.index, errors='coerce')
            prices = prices.loc[prices.index.notna()].sort_index()

        if "US10Y_REAL" in (sym1, sym2):
            if "USGG10YR Index" in prices.columns and "USGGBE10 Index" in prices.columns:
                nom = pd.to_numeric(prices["USGG10YR Index"], errors="coerce")
                be = pd.to_numeric(prices["USGGBE10 Index"], errors="coerce")
                prices["US10Y_REAL"] = nom - be

        missing_assets = [asset for asset in (sym1, sym2) if asset not in prices.columns]
        if missing_assets:
            raise RuntimeError(
                "Canonical pair history is missing required assets: "
                + ", ".join(missing_assets)
                + ". Valid examples: XAU Curncy, US10Y_REAL, USGG10YR Index, EURUSD Curncy, USDJPY Curncy, CL1 Comdty."
            )
        out = pd.DataFrame(
            {
                asset1: pd.to_numeric(prices[sym1], errors="coerce"),
                asset2: pd.to_numeric(prices[sym2], errors="coerce"),
            },
            index=prices.index,
        ).dropna()
        if len(out) < 30:
            raise RuntimeError('At least 30 aligned canonical observations are required for relative-value analysis.')
        return out

    def analyze_pair(self, asset1: str, asset2: str, lookback_days: int = 500, invert_rhs: bool = False) -> dict:
        """Dash-facing alias for the pair-analysis contract."""
        return self.get_pair_analysis(asset1, asset2, lookback_days, invert_rhs=invert_rhs)

    def get_pair_analysis(self, asset1: str, asset2: str, lookback_days: int = 500, invert_rhs: bool = False) -> dict:
        """Compute causal rolling/expanding RV pair trading stats and presentation-ready Plotly charts."""
        if not self.statsmodels_available:
            return {'success': False, 'error': 'statsmodels required for RV pair analysis.'}
        try:
            df = self._fetch_pair_data(asset1, asset2, lookback_days)
        except Exception as exc:
            return {'success': False, 'error': f'Canonical pair data is unavailable: {exc}. No synthetic pair history was substituted.'}
        if df.empty or len(df) < 30:
            return {'success': False, 'error': 'Insufficient canonical data for pair analysis.'}
        y = df[asset1]
        x = df[asset2]
        beta_roll, spread, zscore = _compute_causal_spread_zscore(y, x, window=60, min_periods=30)
        spread_clean = spread.dropna()
        z_clean = zscore.dropna()
        if len(spread_clean) < 20 or z_clean.empty:
            return {'success': False, 'error': 'Insufficient aligned observations for causal rolling OLS.'}
        hedge_ratio = float(beta_roll.dropna().iloc[-1]) if not beta_roll.dropna().empty else 0.0
        current_z = float(z_clean.iloc[-1])
        adf_pval = float(self.ts.adfuller(spread_clean)[1])
        is_coint = adf_pval < 0.05
        spread_lag = spread_clean.shift(1).dropna()
        spread_diff = spread_clean.diff().dropna()
        common_idx = spread_lag.index.intersection(spread_diff.index)
        model_hl = self.sm.OLS(spread_diff.loc[common_idx], self.sm.add_constant(spread_lag.loc[common_idx])).fit()
        lambda_val = float(model_hl.params.iloc[1])
        half_life = -np.log(2) / lambda_val if lambda_val < 0 else 999
        percentile = float((spread_clean < spread_clean.iloc[-1]).mean() * 100)

        # Dual-axis overlay (e.g. Gold vs Inverted 10Y US Real Yield)
        rhs_label = f"{asset2} (Inverted)" if invert_rhs else asset2
        fig_overlay = make_subplots(specs=[[{"secondary_y": True}]])
        fig_overlay.add_trace(go.Scatter(x=df.index, y=y, name=asset1, line=dict(color='#ffd600', width=2)), secondary_y=False)
        fig_overlay.add_trace(go.Scatter(x=df.index, y=x, name=rhs_label, line=dict(color='#00e5ff', width=2)), secondary_y=True)
        fig_overlay.update_layout(
            title=f"{asset1} vs {rhs_label}",
            height=380,
            template='plotly_dark',
            hovermode='x unified',
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)',
            legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
            margin=dict(l=55, r=55, t=55, b=35),
        )
        fig_overlay.update_yaxes(title_text=asset1, secondary_y=False)
        fig_overlay.update_yaxes(title_text=rhs_label, autorange='reversed' if invert_rhs else True, secondary_y=True)

        fig_spread = make_subplots(rows=2, cols=1, shared_xaxes=True, subplot_titles=('Causal Out-of-Sample Price Spread', 'Causal Rolling Z-Score (Zero Lookahead)'), vertical_spacing=0.1)
        fig_spread.add_trace(go.Scatter(x=spread.index, y=spread, name='Causal Spread', line=dict(color='#00e5ff')), row=1, col=1)
        fig_spread.add_trace(go.Scatter(x=zscore.index, y=zscore, name='Causal Z-Score', line=dict(color='#ffffff')), row=2, col=1)
        fig_spread.add_hline(y=2, line_dash='dash', line_color='#ff1744', annotation_text='Upper Threshold (+2)', row=2, col=1)
        fig_spread.add_hline(y=-2, line_dash='dash', line_color='#ff1744', annotation_text='Lower Threshold (-2)', row=2, col=1)
        fig_spread.update_layout(height=480, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        rolling_hr = y.rolling(60).cov(x) / x.rolling(60).var()
        fig_hr = go.Figure(go.Scatter(x=df.index, y=rolling_hr, name='Hedge Ratio', line=dict(color='#ffd600')))
        fig_hr.update_layout(title='Hedge Ratio Stability (60-day rolling)', yaxis_title='Hedge Ratio', height=300, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        rolling_corr = y.rolling(60).corr(x)
        fig_corr = go.Figure(go.Scatter(x=df.index, y=rolling_corr, name='Correlation', line=dict(color='#ff9100')))
        fig_corr.update_layout(title='60-Day Rolling Correlation', yaxis_title='Correlation', height=300, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        trade_dir = 'N/A'
        if is_coint and half_life < 90:
            if current_z > 2:
                trade_dir = f'Short {asset1} / Long {asset2}'
            elif current_z < -2:
                trade_dir = f'Long {asset1} / Short {asset2}'
        metrics = {'coint': 'YES' if is_coint else 'NO', 'hedge_ratio': round(hedge_ratio, 2), 'adf_pval': round(adf_pval, 3), 'half_life': int(half_life), 'zscore': round(current_z, 2), 'percentile': round(percentile, 1), 'trade_dir': trade_dir}
        return {'success': True, 'metrics': metrics, 'fig_overlay': fig_overlay, 'fig_spread': fig_spread, 'fig_hr': fig_hr, 'fig_corr': fig_corr, 'zscore_series': zscore}

    def screen_johansen_vecm(self, pairs: list[tuple[str, str]] | None = None, lookback_days: int = 252) -> pd.DataFrame:
        """Screen multiple cross-asset pairs using Johansen trace test (VECM) + Engle-Granger ADF."""
        if not self.statsmodels_available:
            return pd.DataFrame()
        import datetime as dt
        from statsmodels.tsa.vector_ar.vecm import coint_johansen
        from src.data.access.types import AccessPolicy

        universe = pairs or [
            ('EURUSD Curncy', 'GBPUSD Curncy'),
            ('AUDUSD Curncy', 'NZDUSD Curncy'),
            ('USDJPY Curncy', 'USDCHF Curncy'),
            ('USDCNH Curncy', 'USDSGD Curncy'),
            ('SPX Index', 'RTY Index'),
            ('CL1 Comdty', 'HG1 Comdty'),
            ('EURUSD Curncy', 'DXY Index'),
        ]
        all_syms = tuple(sorted({s for pair in universe for s in pair}))
        end = dt.date.today()
        start = end - dt.timedelta(days=max(252, int(lookback_days)))
        try:
            from src.data.access.live_helpers import load_live_history
            raw = _safe_data(
                load_live_history(
                    unified_dao,
                    symbols=all_syms,
                    start=start,
                    end=end,
                    fields=('close_price',),
                    allow_ingest=False,
                )
            )
        except Exception:
            raw = pd.DataFrame()
        if raw is None or raw.empty:
            return pd.DataFrame()
        if {'trade_date', 'symbol', 'close_price'}.issubset(raw.columns):
            px_wide = raw.assign(trade_date=pd.to_datetime(raw['trade_date'])).pivot_table(
                index='trade_date', columns='symbol', values='close_price', aggfunc='last'
            ).sort_index()
        else:
            px_wide = raw.copy()
            px_wide.index = pd.to_datetime(px_wide.index, errors='coerce')
            px_wide = px_wide[px_wide.index.notna()].sort_index()

        rows = []
        for a1, a2 in universe:
            if a1 not in px_wide.columns or a2 not in px_wide.columns:
                continue
            sub = px_wide[[a1, a2]].apply(pd.to_numeric, errors='coerce').dropna()
            if len(sub) < 40:
                continue
            y = sub[a1]
            x = sub[a2]
            ols = self.sm.OLS(y, self.sm.add_constant(x)).fit()
            beta = float(ols.params.iloc[1])
            spread = y - beta * x
            std_s = float(spread.std())
            cur_z = float((spread.iloc[-1] - spread.mean()) / std_s) if std_s > 1e-12 else 0.0
            adf_p = float(self.ts.adfuller(spread)[1])
            s_lag = spread.shift(1).dropna()
            s_diff = spread.diff().dropna()
            lam = float(self.sm.OLS(s_diff, self.sm.add_constant(s_lag)).fit().params.iloc[1])
            hl = int(round(-np.log(2) / lam)) if lam < 0 else 999
            try:
                joh = coint_johansen(sub[[a1, a2]].to_numpy(dtype=float), det_order=0, k_ar_diff=1)
                trace_r0 = float(joh.lr1[0])
                crit_95 = float(joh.cvt[0, 1])
                joh_yes = trace_r0 > crit_95
            except Exception:
                trace_r0, crit_95, joh_yes = 0.0, 15.49, False
            sig = 'Neutral'
            if (joh_yes or adf_p < 0.05) and hl < 120:
                if cur_z > 1.5:
                    sig = f'Short {a1.split()[0]} / Long {a2.split()[0]}'
                elif cur_z < -1.5:
                    sig = f'Long {a1.split()[0]} / Short {a2.split()[0]}'
                else:
                    sig = 'Cointegrated (Watch)'
            rows.append({
                'Pair': f'{a1.split()[0]} vs {a2.split()[0]}',
                'Trace Stat (r=0)': round(trace_r0, 2),
                'Crit 95%': round(crit_95, 2),
                'Johansen Coint': 'YES' if joh_yes else 'NO',
                'ADF p-val': round(adf_p, 4),
                'Hedge Ratio': round(beta, 4),
                'Half-Life (D)': hl,
                'Current Z': round(cur_z, 2),
                'Signal': sig,
            })
        return pd.DataFrame(rows)

