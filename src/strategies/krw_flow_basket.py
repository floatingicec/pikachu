from typing import Optional
import pandas as pd
import numpy as np
from sklearn.decomposition import PCA
from sklearn.linear_model import Ridge
import statsmodels.api as sm
import logging

from src.backtest.pit_clock import CLOCK_ASIA_CLOSE, DecisionClock, align_cross_tz_panel

logger = logging.getLogger(__name__)

class KRWFlowBasketSignal:
    """
    Implements the KRW Flow Basket strategy using various mathematical engines 
    (PCA, Ridge Regression, Kalman Filter) to strip out regional/global macro betas, 
    leaving the idiosyncratic Korean Won flow residual.
    """
    
    def __init__(
        self,
        rolling_window: int = 60,
        variance_threshold: float = 0.90,
        ridge_alpha: float = 1.0,
        *,
        window: Optional[int] = None,
    ):
        self.window = int(window if window is not None else rolling_window)
        self.variance_threshold = variance_threshold
        self.ridge_alpha = ridge_alpha
        
        # The expanded basket of peers (Quoted as CCY/USD so + return = USD strength)
        self.basket_tickers = [
            "USDCNH Curncy",     # Offshore RMB
            "USDTWN+1M Curncy",  # TWD NDF 1M
            "USDSGD Curncy",     # SGD Spot
            "USDJPY Curncy",     # JPY Spot
            "USDAUD Curncy",     # AUD (Inverted)
            "USDNZD Curncy",     # NZD (Inverted)
            "USDEUR Curncy"      # EUR (Inverted)
        ]
        self.target_ticker = "KWN+1M Curncy"  # KRW NDF 1M (canonical BBG ticker)

    def preprocess_data(self, df_raw: pd.DataFrame) -> pd.DataFrame:
        """
        Preprocesses raw price data. Normalizes index timestamps to unified UTC dates
        and inverts currencies like EURUSD so they align with USD-base quoting convention.
        """
        df = df_raw.copy()
        if hasattr(df.index, "tz") and df.index.tz is not None:
            df.index = df.index.tz_convert("UTC").tz_localize(None).normalize()
        else:
            df.index = pd.to_datetime(df.index).normalize()
        
        # Invert standard base-quoted pairs if they exist in the raw data
        if "AUDUSD Curncy" in df.columns and "USDAUD Curncy" not in df.columns:
            df["USDAUD Curncy"] = 1.0 / df["AUDUSD Curncy"]
        if "NZDUSD Curncy" in df.columns and "USDNZD Curncy" not in df.columns:
            df["USDNZD Curncy"] = 1.0 / df["NZDUSD Curncy"]
        if "EURUSD Curncy" in df.columns and "USDEUR Curncy" not in df.columns:
            df["USDEUR Curncy"] = 1.0 / df["EURUSD Curncy"]
            
        return df

    def _prep_regression_data(self, df_prices: pd.DataFrame):
        df = self.preprocess_data(df_prices)
        available_basket = [c for c in self.basket_tickers if c in df.columns]
        
        if not available_basket or self.target_ticker not in df.columns:
            return None, None, None
            
        df_returns = np.log(df / df.shift(1)).replace([np.inf, -np.inf], np.nan).dropna(subset=available_basket + [self.target_ticker])
        X = df_returns[available_basket]
        y = df_returns[self.target_ticker]
        
        return X, y, df_returns.index

    def _resolve_xy(
        self,
        df_prices: pd.DataFrame,
        y_series: Optional[pd.Series] = None,
    ):
        if y_series is None:
            return self._prep_regression_data(df_prices)
        common = df_prices.index.intersection(y_series.index)
        if common.empty:
            return None, None, None
        return df_prices.loc[common], y_series.loc[common], common

    def _window_train_and_curr(self, X: pd.DataFrame, y: pd.Series, i: int):
        if X.iloc[i].isna().any() or pd.isna(y.iloc[i]):
            return None, None, None
        X_train = X.iloc[i - self.window : i]
        y_train = y.iloc[i - self.window : i]
        valid = X_train.notna().all(axis=1) & y_train.notna()
        if int(valid.sum()) < max(2, self.window - 1):
            return None, None, None
        X_tr = X_train.loc[valid]
        y_tr = y_train.loc[valid]
        mean = X_tr.mean()
        std = X_tr.std().replace(0.0, np.nan)
        X_tr_s = ((X_tr - mean) / std).fillna(0.0)
        X_curr_s = ((X.iloc[[i]] - mean) / std).fillna(0.0)
        return X_tr_s, y_tr, X_curr_s

    def calculate_residuals_pca(
        self,
        df_prices: pd.DataFrame,
        y_series: Optional[pd.Series] = None,
    ) -> pd.Series:
        """Original PCA method: fits strictly on [i - window : i] and predicts bar i."""
        X, y, idx = self._resolve_xy(df_prices, y_series)
        if X is None:
            return pd.Series(dtype=float)

        residuals = pd.Series(index=idx, dtype=float, name='krw_residual_pca')
        for i in range(self.window, len(X)):
            X_tr_s, y_tr, X_curr_s = self._window_train_and_curr(X, y, i)
            if X_tr_s is None:
                continue
            try:
                pca = PCA(n_components=self.variance_threshold)
                X_pca_tr = sm.add_constant(pca.fit_transform(X_tr_s), has_constant='add')
                X_pca_curr = sm.add_constant(pca.transform(X_curr_s), has_constant='add')
                model = sm.OLS(y_tr.to_numpy(dtype=float), X_pca_tr).fit()
                expected_y = float(model.predict(X_pca_curr)[0])
                residuals.iloc[i] = float(y.iloc[i]) - expected_y
            except Exception:
                continue
        return residuals

    def calculate_residuals_ridge(
        self,
        df_prices: pd.DataFrame,
        y_series: Optional[pd.Series] = None,
    ) -> pd.Series:
        """Ridge method: fits strictly on [i - window : i] and predicts bar i."""
        X, y, idx = self._resolve_xy(df_prices, y_series)
        if X is None:
            return pd.Series(dtype=float)

        residuals = pd.Series(index=idx, dtype=float, name='krw_residual_ridge')
        model = Ridge(alpha=self.ridge_alpha)
        for i in range(self.window, len(X)):
            X_tr_s, y_tr, X_curr_s = self._window_train_and_curr(X, y, i)
            if X_tr_s is None:
                continue
            try:
                model.fit(X_tr_s, y_tr)
                expected_y = float(model.predict(X_curr_s)[0])
                residuals.iloc[i] = float(y.iloc[i]) - expected_y
            except Exception:
                continue
        return residuals

    def calculate_residuals_kalman(self, df_prices: pd.DataFrame) -> pd.Series:
        """
        Kalman method: Dynamically updates beta without rigid rolling windows.
        Implements a simple numpy-based recursive Kalman Filter.
        """
        X, y, idx = self._prep_regression_data(df_prices)
        if X is None: return pd.Series(dtype=float)
        
        residuals = pd.Series(index=idx, dtype=float, name='krw_residual_kalman')
        n_features = X.shape[1]
        
        # Initialize Kalman State (Betas) and Covariance Matrix
        beta = np.zeros(n_features)
        P = np.eye(n_features) * 1.0  # Initial uncertainty
        
        # Process noise (how fast betas can change) and Measurement noise
        Q = np.eye(n_features) * 1e-5 
        R = 1e-3  
        
        X_vals = X.values
        y_vals = y.values
        
        for i in range(len(y_vals)):
            x_t = X_vals[i]
            y_t = y_vals[i]
            
            # Predict
            beta_pred = beta
            P_pred = P + Q
            
            # Measurement Update (The "Innovation" or Residual)
            expected_y = np.dot(x_t, beta_pred)
            residual = y_t - expected_y
            
            # Kalman Gain
            S = np.dot(np.dot(x_t, P_pred), x_t.T) + R
            K = np.dot(P_pred, x_t.T) / S
            
            # Update state
            beta = beta_pred + K * residual
            P = P_pred - np.outer(K, x_t).dot(P_pred)
            
            # We skip the first few 'burn-in' periods to let betas settle
            if i > 20: 
                residuals.iloc[i] = residual
                
        return residuals

    def generate_flow_signal(
        self,
        df_prices: pd.DataFrame,
        df_kospfnet: pd.Series,
        method: str = 'ridge',
        z_window: int = 21,
        align_clock: Optional[DecisionClock] = CLOCK_ASIA_CLOSE,
        pre_shifted: bool = False,
    ) -> pd.DataFrame:
        """
        Combines the chosen statistical residual with equity flows to generate the final signal.
        method: 'pca', 'ridge', or 'kalman'
        """
        aligned_prices = df_prices
        if align_clock is not None and not pre_shifted and df_prices is not None and not df_prices.empty:
            aligned_prices, _ = align_cross_tz_panel(df_prices, align_clock, max_stale_days=3)

        if method == 'pca':
            residuals = self.calculate_residuals_pca(aligned_prices)
        elif method == 'kalman':
            residuals = self.calculate_residuals_kalman(aligned_prices)
        else:
            residuals = self.calculate_residuals_ridge(aligned_prices)

        if df_prices is not None and not df_prices.empty:
            residuals = residuals.reindex(df_prices.index)

        if df_kospfnet is None:
            logger.warning("KOSPFNET flow data is None; signal generation will lack flow component.")
            df_sig = pd.DataFrame({'krw_residual': residuals})
            df_sig['kospfnet_flow'] = np.nan
        else:
            df_sig = pd.DataFrame({'krw_residual': residuals}).join(df_kospfnet.rename('kospfnet_flow'))

        res_mean = df_sig['krw_residual'].rolling(z_window).mean().shift(1)
        res_std = df_sig['krw_residual'].rolling(z_window).std().shift(1).replace(0.0, np.nan)
        df_sig['residual_zscore'] = (df_sig['krw_residual'] - res_mean) / res_std

        flow_mean = df_sig['kospfnet_flow'].rolling(z_window).mean().shift(1)
        flow_std = df_sig['kospfnet_flow'].rolling(z_window).std().shift(1).replace(0.0, np.nan)
        df_sig['flow_zscore'] = (df_sig['kospfnet_flow'] - flow_mean) / flow_std

        buy_krw_cond = (df_sig['flow_zscore'] > 1.5) & (df_sig['residual_zscore'] > 0)
        sell_krw_cond = (df_sig['flow_zscore'] < -1.5) & (df_sig['residual_zscore'] < 0)

        df_sig['target_position'] = np.select([buy_krw_cond, sell_krw_cond], [-1, 1], default=0)

        return df_sig
