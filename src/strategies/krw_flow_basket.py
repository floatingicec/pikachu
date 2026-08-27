import pandas as pd
import numpy as np
from sklearn.decomposition import PCA
from sklearn.linear_model import Ridge
import statsmodels.api as sm
import logging

logger = logging.getLogger(__name__)

class KRWFlowBasketSignal:
    """
    Implements the KRW Flow Basket strategy using various mathematical engines 
    (PCA, Ridge Regression, Kalman Filter) to strip out regional/global macro betas, 
    leaving the idiosyncratic Korean Won flow residual.
    """
    
    def __init__(self, rolling_window: int = 60, variance_threshold: float = 0.90, ridge_alpha: float = 1.0):
        self.window = rolling_window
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

    def calculate_residuals_pca(self, df_prices: pd.DataFrame) -> pd.Series:
        """Original PCA method: Extracts orthogonal factors before OLS."""
        X, y, idx = self._prep_regression_data(df_prices)
        if X is None: return pd.Series(dtype=float)
        
        residuals = pd.Series(index=idx, dtype=float, name='krw_residual_pca')
        
        for i in range(self.window - 1, len(X)):
            X_w = X.iloc[i - self.window + 1 : i + 1]
            y_w = y.iloc[i - self.window + 1 : i + 1]
            
            X_scaled = ((X_w - X_w.mean()) / X_w.std()).fillna(0)
            
            try:
                pca = PCA(n_components=self.variance_threshold)
                X_pca = pca.fit_transform(X_scaled)
                X_pca_with_const = sm.add_constant(X_pca)
                model = sm.OLS(y_w.values, X_pca_with_const).fit()
                
                expected_y = model.predict(X_pca_with_const[-1])
                residuals.iloc[i] = y_w.iloc[-1] - expected_y[0]
            except Exception:
                continue
                
        return residuals

    def calculate_residuals_ridge(self, df_prices: pd.DataFrame) -> pd.Series:
        """Ridge method: Shrinks correlated basket coefficients natively."""
        X, y, idx = self._prep_regression_data(df_prices)
        if X is None: return pd.Series(dtype=float)
        
        residuals = pd.Series(index=idx, dtype=float, name='krw_residual_ridge')
        model = Ridge(alpha=self.ridge_alpha)
        
        for i in range(self.window - 1, len(X)):
            X_w = X.iloc[i - self.window + 1 : i + 1]
            y_w = y.iloc[i - self.window + 1 : i + 1]
            
            X_scaled = ((X_w - X_w.mean()) / X_w.std()).fillna(0)
            
            try:
                model.fit(X_scaled, y_w)
                # Predict today using today's scaled data
                expected_y = model.predict([X_scaled.iloc[-1]])[0]
                residuals.iloc[i] = y_w.iloc[-1] - expected_y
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

    def generate_flow_signal(self, df_prices: pd.DataFrame, df_kospfnet: pd.Series, 
                             method: str = 'ridge', z_window: int = 21) -> pd.DataFrame:
        """
        Combines the chosen statistical residual with equity flows to generate the final signal.
        method: 'pca', 'ridge', or 'kalman'
        """
        if method == 'pca':
            residuals = self.calculate_residuals_pca(df_prices)
        elif method == 'kalman':
            residuals = self.calculate_residuals_kalman(df_prices)
        else:
            residuals = self.calculate_residuals_ridge(df_prices)
            
        if df_kospfnet is None:
            logger.warning("KOSPFNET flow data is None; signal generation will lack flow component.")
            df_sig = pd.DataFrame({'krw_residual': residuals})
            df_sig['kospfnet_flow'] = np.nan
        else:
            df_sig = pd.DataFrame({'krw_residual': residuals}).join(df_kospfnet.rename('kospfnet_flow'))
        
        res_mean = df_sig['krw_residual'].rolling(z_window).mean().shift(1)
        res_std = df_sig['krw_residual'].rolling(z_window).std().shift(1)
        df_sig['residual_zscore'] = (df_sig['krw_residual'] - res_mean) / res_std
        
        flow_mean = df_sig['kospfnet_flow'].rolling(z_window).mean().shift(1)
        flow_std = df_sig['kospfnet_flow'].rolling(z_window).std().shift(1)
        df_sig['flow_zscore'] = (df_sig['kospfnet_flow'] - flow_mean) / flow_std
        
        buy_krw_cond = (df_sig['flow_zscore'] > 1.5) & (df_sig['residual_zscore'] > 0)
        sell_krw_cond = (df_sig['flow_zscore'] < -1.5) & (df_sig['residual_zscore'] < 0)
        
        df_sig['target_position'] = np.select([buy_krw_cond, sell_krw_cond], [-1, 1], default=0)
        
        return df_sig
