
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

    def _fetch_pair_data(self, asset1: str, asset2: str, lookback_days: int=500) -> pd.DataFrame:
        """Load aligned canonical closing prices for a relative-value pair."""
        import datetime as dt
        from src.data.access.types import AccessPolicy
        end = dt.date.today()
        start = end - dt.timedelta(days=int(lookback_days))
        frame = _safe_data(
            unified_dao.market.history(
                symbols=(asset1, asset2),
                start=start,
                end=end,
                fields=('close_price',),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=dt.datetime.now(dt.timezone.utc),
            )
        )
        required = {'trade_date', 'symbol', 'close_price'}
        if required.issubset(frame.columns):
            prices = frame.assign(trade_date=pd.to_datetime(frame['trade_date'])).pivot(index='trade_date', columns='symbol', values='close_price').sort_index()
        else:
            prices = frame.copy()
            prices.index = pd.to_datetime(prices.index, errors='coerce')
            prices = prices.loc[prices.index.notna()].sort_index()
        missing_assets = [asset for asset in (asset1, asset2) if asset not in prices.columns]
        if missing_assets:
            raise RuntimeError('Canonical pair history is missing required assets: ' + ', '.join(missing_assets))
        prices = prices.loc[:, [asset1, asset2]].apply(pd.to_numeric, errors='coerce').dropna()
        if len(prices) < 30:
            raise RuntimeError('At least 30 aligned canonical observations are required for relative-value analysis.')
        return prices

    def analyze_pair(self, asset1: str, asset2: str, lookback_days: int=500) -> dict:
        """Dash-facing alias for the pair-analysis contract."""
        return self.get_pair_analysis(asset1, asset2, lookback_days)

    def get_pair_analysis(self, asset1: str, asset2: str, lookback_days: int=500) -> dict:
        """
        Computes the relative value pair trading stats and returns the UI components.
        """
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
        X = self.sm.add_constant(x)
        model = self.sm.OLS(y, X).fit()
        hedge_ratio = model.params[asset2]
        spread = y - hedge_ratio * x
        spread_mean = spread.mean()
        spread_std = spread.std()
        zscore = (spread - spread_mean) / spread_std
        current_z = zscore.iloc[-1]
        adf_result = self.ts.adfuller(spread)
        adf_pval = adf_result[1]
        is_coint = adf_pval < 0.05
        spread_lag = spread.shift(1).dropna()
        spread_diff = spread.diff().dropna()
        X_hl = self.sm.add_constant(spread_lag)
        model_hl = self.sm.OLS(spread_diff, X_hl).fit()
        lambda_val = model_hl.params.iloc[1]
        half_life = -np.log(2) / lambda_val if lambda_val < 0 else 999
        percentile = (spread < spread.iloc[-1]).mean() * 100
        fig_spread = make_subplots(rows=2, cols=1, shared_xaxes=True, subplot_titles=('Price Spread', 'Regression Residuals with Z-Score'), vertical_spacing=0.1)
        fig_spread.add_trace(go.Scatter(x=df.index, y=spread, name='Price Spread', line=dict(color='#00e5ff')), row=1, col=1)
        fig_spread.add_trace(go.Scatter(x=df.index, y=zscore, name='Residuals', line=dict(color='#ffffff')), row=2, col=1)
        fig_spread.add_hline(y=2, line_dash='dash', line_color='#ff1744', annotation_text='Upper Threshold (+2)', row=2, col=1)
        fig_spread.add_hline(y=-2, line_dash='dash', line_color='#ff1744', annotation_text='Lower Threshold (-2)', row=2, col=1)
        fig_spread.update_layout(height=500, template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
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
        return {'success': True, 'metrics': metrics, 'fig_spread': fig_spread, 'fig_hr': fig_hr, 'fig_corr': fig_corr}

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
            ('EURUSD Curncy', 'DXY Curncy'),
        ]
        all_syms = tuple(sorted({s for pair in universe for s in pair}))
        end = dt.date.today()
        start = end - dt.timedelta(days=max(252, int(lookback_days)))
        try:
            raw = _safe_data(
                unified_dao.market.history(
                    symbols=all_syms,
                    start=start,
                    end=end,
                    fields=('close_price',),
                    policy=AccessPolicy.BACKTEST,
                    knowledge_cutoff=dt.datetime.now(dt.timezone.utc),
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

