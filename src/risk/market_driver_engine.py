import warnings
import numpy as np
import pandas as pd
from sklearn.linear_model import ElasticNetCV
from sklearn.preprocessing import StandardScaler

class MarketDriverEngine:
    """
    Market Driver / Variance Decomposition Engine.
    Uses an Elastic Net regression framework to mathematically identify and quantify 
    active macro drivers for target assets over rolling windows.
    """

    def __init__(self):
        """
        Initializes the engine with standard macro factors and their Bloomberg tickers
        so the data_loader can easily fetch them.
        """
        self.default_factors = {
            "US 10Y": "USGG10YR Index",
            "SPX": "SPX Index",
            "DXY": "DXY Curncy",
            "VIX": "VIX Index",
            "Brent": "CO1 Comdty",
            "Copper": "HG1 Comdty"
        }

    def decompose_drivers(self, df_target: pd.Series, df_factors: pd.DataFrame, window: int = 60) -> pd.DataFrame:
        """
        Runs a rolling ElasticNetCV regression to mathematically select active drivers.
        
        Args:
            df_target (pd.Series): Target asset returns.
            df_factors (pd.DataFrame): Macro factor returns.
            window (int): Rolling window size in days. Default is 60.
            
        Returns:
            pd.DataFrame: A normalized percentage breakdown of the drivers over time, 
                          including the 'Unexplained' residual portion. Rows sum to 1.0.
        """
        # Ensure df_target is a Series and appropriately named for alignment
        if isinstance(df_target, pd.DataFrame):
            df_target = df_target.iloc[:, 0]
        df_target.name = "Target"

        # Align target and factors on dates, drop NaNs to ensure clean regression inputs
        df = pd.concat([df_target, df_factors], axis=1).dropna()

        if len(df) < window:
            raise ValueError(f"Insufficient data. Required at least {window} overlapping periods, got {len(df)}.")

        factor_cols = df_factors.columns.tolist()
        results = []
        dates = []

        # Suppress benign warnings from ElasticNetCV regarding ill-conditioned data in tiny windows
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")

            # Rolling regression
            for i in range(window, len(df) + 1):
                # Extract rolling window slice
                slice_df = df.iloc[i - window : i]
                target_date = slice_df.index[-1]
                
                X = slice_df[factor_cols].values
                y = slice_df["Target"].values
                
                # Edge Case: Skip regression if target is constant (zero variance)
                if np.std(y) < 1e-8:
                    row_res = {col: 0.0 for col in factor_cols}
                    row_res["Unexplained"] = 1.0
                    results.append(row_res)
                    dates.append(target_date)
                    continue

                # Scale features (Critical: L1/L2 penalties require standardized inputs)
                scaler = StandardScaler()
                X_scaled = scaler.fit_transform(X)
                
                # ElasticNetCV automatically tests a grid of L1 ratios and alphas using 5-fold CV
                model = ElasticNetCV(
                    l1_ratio=[0.1, 0.5, 0.7, 0.9, 0.95, 0.99, 1.0], 
                    cv=5, 
                    random_state=42, 
                    max_iter=10000, 
                    n_jobs=-1
                )
                
                try:
                    model.fit(X_scaled, y)
                    r_squared = model.score(X_scaled, y)
                    # Bound R-squared to [0, 1] for sensible percentage decomposition
                    r_squared = max(0.0, min(1.0, r_squared))
                except ValueError:
                    # Fallback in case CV fails (e.g., severe multicollinearity / data constraints)
                    r_squared = 0.0
                    model.coef_ = np.zeros(X_scaled.shape[1])

                # Unexplained / Idiosyncratic risk is the variance NOT explained by the model
                unexplained = 1.0 - r_squared
                
                # Calculate driver weights based on the absolute magnitude of the fitted coefficients
                coefs = np.abs(model.coef_)
                sum_coefs = np.sum(coefs)
                
                row_res = {}
                if sum_coefs > 0:
                    # Distribute the explained variance (R_squared) proportionally to the absolute coefficients
                    normalized_coefs = (coefs / sum_coefs) * r_squared
                    for j, col in enumerate(factor_cols):
                        row_res[col] = normalized_coefs[j]
                else:
                    # If penalty shrank all coefficients to zero, everything is unexplained
                    for col in factor_cols:
                        row_res[col] = 0.0
                    unexplained = 1.0
                    
                row_res["Unexplained"] = unexplained
                
                results.append(row_res)
                dates.append(target_date)

        # Return a time-series DataFrame of the variance decomposition
        return pd.DataFrame(results, index=dates)
