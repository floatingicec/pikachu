import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import logging

from src.data import dao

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
            logger.warning("[RelativeValueEngine] statsmodels not available. Pair trading stats will be disabled.")
            
    def _fetch_pair_data(self, asset1: str, asset2: str, lookback_days: int = 500) -> pd.DataFrame:
        """Load aligned canonical closing prices for a relative-value pair."""
        import datetime as dt

        end = dt.date.today()
        start = end - dt.timedelta(days=int(lookback_days))
        frame = self._data_access.market.history(
            symbols=(asset1, asset2),
            start=start,
            end=end,
            fields=("close_price",),
        ).require_usable()
        required = {"trade_date", "symbol", "close_price"}
        if required.issubset(frame.columns):
            prices = (
                frame.assign(trade_date=pd.to_datetime(frame["trade_date"]))
                .pivot(
                    index="trade_date",
                    columns="symbol",
                    values="close_price",
                )
                .sort_index()
            )
        else:
            # Current unified DAO history is wide with symbols as columns;
            # retain long-frame support for older versions and test fixtures.
            prices = frame.copy()
            prices.index = pd.to_datetime(prices.index, errors="coerce")
            prices = prices.loc[prices.index.notna()].sort_index()
        missing_assets = [
            asset for asset in (asset1, asset2) if asset not in prices.columns
        ]
        if missing_assets:
            raise RuntimeError(
                "Canonical pair history is missing required assets: "
                + ", ".join(missing_assets)
            )
        prices = prices.loc[:, [asset1, asset2]].apply(
            pd.to_numeric,
            errors="coerce",
        ).dropna()
        if len(prices) < 30:
            raise RuntimeError(
                "At least 30 aligned canonical observations are required "
                "for relative-value analysis."
            )
        return prices

    def analyze_pair(
        self,
        asset1: str,
        asset2: str,
        lookback_days: int = 500,
    ) -> dict:
        """Dash-facing alias for the pair-analysis contract."""
        return self.get_pair_analysis(asset1, asset2, lookback_days)

    def get_pair_analysis(self, asset1: str, asset2: str, lookback_days: int = 500) -> dict:
        """
        Computes the relative value pair trading stats and returns the UI components.
        """
        if not self.statsmodels_available:
            return {
                'success': False,
                'error': 'statsmodels required for RV pair analysis.',
            }

        try:
            df = self._fetch_pair_data(asset1, asset2, lookback_days)
        except Exception as exc:
            return {
                'success': False,
                'error': (
                    f"Canonical pair data is unavailable: {exc}. "
                    "No synthetic pair history was substituted."
                ),
            }
        if df.empty or len(df) < 30:
            return {
                'success': False,
                'error': 'Insufficient canonical data for pair analysis.',
            }

        y = df[asset1]
        x = df[asset2]
        
        # 1. Hedge Ratio (OLS)
        X = self.sm.add_constant(x)
        model = self.sm.OLS(y, X).fit()
        hedge_ratio = model.params[asset2]
        
        # 2. Spread & Z-Score
        spread = y - (hedge_ratio * x)
        spread_mean = spread.mean()
        spread_std = spread.std()
        zscore = (spread - spread_mean) / spread_std
        current_z = zscore.iloc[-1]
        
        # 3. Cointegration (ADF Test on spread)
        adf_result = self.ts.adfuller(spread)
        adf_pval = adf_result[1]
        is_coint = adf_pval < 0.05
        
        # 4. Half Life of Mean Reversion
        spread_lag = spread.shift(1).dropna()
        spread_diff = spread.diff().dropna()
        # Regress diff on lag
        X_hl = self.sm.add_constant(spread_lag)
        model_hl = self.sm.OLS(spread_diff, X_hl).fit()
        lambda_val = model_hl.params.iloc[1]
        half_life = -np.log(2) / lambda_val if lambda_val < 0 else 999
        
        # 5. Spread Percentile
        percentile = (spread < spread.iloc[-1]).mean() * 100

        # Create Plotly Figures (Matching the reference images)
        # Fig 1: Price Spread and Residuals
        fig_spread = make_subplots(rows=2, cols=1, shared_xaxes=True, 
                                   subplot_titles=("Price Spread", "Regression Residuals with Z-Score"),
                                   vertical_spacing=0.1)
                                   
        fig_spread.add_trace(go.Scatter(x=df.index, y=spread, name="Price Spread", line=dict(color="#00e5ff")), row=1, col=1)
        
        fig_spread.add_trace(go.Scatter(x=df.index, y=zscore, name="Residuals", line=dict(color="#ffffff")), row=2, col=1)
        fig_spread.add_hline(y=2, line_dash="dash", line_color="#ff1744", annotation_text="Upper Threshold (+2)", row=2, col=1)
        fig_spread.add_hline(y=-2, line_dash="dash", line_color="#ff1744", annotation_text="Lower Threshold (-2)", row=2, col=1)
        
        fig_spread.update_layout(height=500, template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")

        # Fig 2: 60-Day Rolling Hedge Ratio
        rolling_hr = y.rolling(60).cov(x) / x.rolling(60).var()
        fig_hr = go.Figure(go.Scatter(x=df.index, y=rolling_hr, name="Hedge Ratio", line=dict(color="#ffd600")))
        fig_hr.update_layout(title="Hedge Ratio Stability (60-day rolling)", yaxis_title="Hedge Ratio", 
                             height=300, template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")

        # Fig 3: 60-Day Rolling Correlation
        rolling_corr = y.rolling(60).corr(x)
        fig_corr = go.Figure(go.Scatter(x=df.index, y=rolling_corr, name="Correlation", line=dict(color="#ff9100")))
        fig_corr.update_layout(title="60-Day Rolling Correlation", yaxis_title="Correlation", 
                               height=300, template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")

        # Decision Logic
        trade_dir = "N/A"
        if is_coint and half_life < 90:
            if current_z > 2:
                trade_dir = f"Short {asset1} / Long {asset2}"
            elif current_z < -2:
                trade_dir = f"Long {asset1} / Short {asset2}"

        metrics = {
            'coint': "YES" if is_coint else "NO",
            'hedge_ratio': round(hedge_ratio, 2),
            'adf_pval': round(adf_pval, 3),
            'half_life': int(half_life),
            'zscore': round(current_z, 2),
            'percentile': round(percentile, 1),
            'trade_dir': trade_dir
        }

        return {
            'success': True,
            'metrics': metrics,
            'fig_spread': fig_spread,
            'fig_hr': fig_hr,
            'fig_corr': fig_corr
        }
