from typing import Optional
import pandas as pd
import numpy as np
from sklearn.decomposition import PCA
import statsmodels.api as sm
import logging

logger = logging.getLogger(__name__)

class GlobalRatesPCA:
    """
    Extracts the latent principal components (Level, Slope, Curvature) 
    from a matrix of global sovereign yield curves to generate aggregated 
    macro regime signals.
    """
    
    def __init__(
        self,
        rolling_window: int = 120,
        variance_threshold: float = 0.95,
        *,
        window: Optional[int] = None,
    ):
        self.window = int(window if window is not None else rolling_window)
        self.variance_threshold = variance_threshold
        self.components_history_: dict = {}
        
        # Define the global sovereign curve proxies (e.g., 2Y and 10Y benchmarks)
        self.target_rates = [
            "USGG2YR Index",  "USGG10YR Index", # US
            "GTDEM2Y Govt",   "GTDEM10Y Govt",  # Germany (Bund)
            "GTJPY2Y Govt",   "GTJPY10Y Govt",  # Japan (JGB)
            "GTGBP2Y Govt",   "GTGBP10Y Govt",  # UK (Gilts)
            "GTAUD2Y Govt",   "GTAUD10Y Govt"   # Australia
        ]

    def _prep_data(self, df_yields: pd.DataFrame):
        available_rates = [c for c in self.target_rates if c in df_yields.columns]
        if len(available_rates) < 4:
            numeric_cols = list(df_yields.select_dtypes(include=[np.number]).columns)
            available_rates = numeric_cols if len(numeric_cols) >= 4 else []
        if len(available_rates) < 4:
            logger.error("Insufficient global rates data for PCA.")
            return None, None
            
        # We run PCA on absolute yield changes (basis points), not log returns, 
        # because yields can be negative or near zero.
        df_diff = df_yields[available_rates].diff().dropna()
        return df_diff, df_yields[available_rates]

    def _fit_step_pca(
        self,
        train_data: pd.DataFrame,
        curr_row: pd.DataFrame,
        prev_components: Optional[np.ndarray],
    ) -> tuple[np.ndarray, np.ndarray, float]:
        mean = train_data.mean()
        std = train_data.std().replace(0.0, np.nan)
        X_train = ((train_data - mean) / std).fillna(0.0)
        X_curr = ((curr_row - mean) / std).fillna(0.0)

        max_comp = min(X_train.shape[0], X_train.shape[1])
        pca_full = PCA(n_components=max_comp).fit(X_train)
        cum_var = np.cumsum(pca_full.explained_variance_ratio_)
        n_comp = max(1, min(int(np.searchsorted(cum_var, self.variance_threshold) + 1), max_comp))

        pca = PCA(n_components=max(3, n_comp) if max_comp >= 3 else max_comp).fit(X_train)
        components = pca.components_.copy()
        pc_scores = pca.transform(X_curr)[0].copy()

        if prev_components is not None:
            for k in range(min(len(components), len(prev_components))):
                if float(np.dot(components[k], prev_components[k])) < 0.0:
                    components[k] = -components[k]
                    pc_scores[k] = -pc_scores[k]
        return pc_scores, components, float(cum_var[n_comp - 1])

    def extract_principal_components(self, df_yields: pd.DataFrame) -> pd.DataFrame:
        """
        Runs a strictly out-of-sample rolling PCA over [i - window : i] yield changes,
        transforming bar i with sign-continuous eigenvectors.
        """
        df_diff, _ = self._prep_data(df_yields)
        if df_diff is None:
            return pd.DataFrame()

        self.components_history_ = {}
        pca_results = []
        prev_components: Optional[np.ndarray] = None

        for i in range(self.window, len(df_diff)):
            train_data = df_diff.iloc[i - self.window : i]
            curr_row = df_diff.iloc[[i]]
            curr_dt = df_diff.index[i]
            try:
                pc_scores, components, var_exp = self._fit_step_pca(
                    train_data, curr_row, prev_components
                )
                prev_components = components
                self.components_history_[curr_dt] = components
                pca_results.append({
                    'date': curr_dt,
                    'PC1_Level': float(pc_scores[0]),
                    'PC2_Slope': float(pc_scores[1]) if len(pc_scores) > 1 else 0.0,
                    'PC3_Curve': float(pc_scores[2]) if len(pc_scores) > 2 else 0.0,
                    'Variance_Explained': var_exp,
                })
            except Exception as e:
                logger.warning(f"PCA failed on {curr_dt}: {e}")
                continue

        if not pca_results:
            return pd.DataFrame(
                index=df_yields.index,
                columns=['PC1_Level', 'PC2_Slope', 'PC3_Curve', 'Variance_Explained'],
                dtype=float,
            )
        return pd.DataFrame(pca_results).set_index('date').reindex(df_yields.index)

    def generate_signal(self, df_yields: pd.DataFrame, z_window: int = 60) -> pd.DataFrame:
        """
        Generates trading signals based on extreme deviations in the Global Principal Components.
        """
        df_pca = self.extract_principal_components(df_yields)
        if df_pca.empty: return pd.DataFrame()
        
        df_sig = df_pca.copy()
        
        # Calculate Rolling Z-Scores for PC1 (Global Level) and PC2 (Global Slope)
        # Shifted by 1 to prevent look-ahead bias
        for col in ['PC1_Level', 'PC2_Slope']:
            roll_mean = df_sig[col].rolling(z_window).mean().shift(1)
            roll_std = df_sig[col].rolling(z_window).std().shift(1).replace(0.0, np.nan)
            df_sig[f'{col}_Z'] = (df_sig[col] - roll_mean) / roll_std
            
        # ---------------------------------------------------------
        # AGGREGATE SIGNAL LOGIC
        # ---------------------------------------------------------
        # Signal 1: Global Coordinated Tightening/Easing (Level)
        # If PC1 Z-Score > 2.0, the world is experiencing a coordinated hawkish rate shock.
        # Action: Short Fixed Income (Duration) / Long USD
        global_tightening = df_sig['PC1_Level_Z'] > 2.0
        global_easing = df_sig['PC1_Level_Z'] < -2.0
        
        df_sig['Level_Signal'] = np.select([global_tightening, global_easing], [-1, 1], default=0)
        
        # Signal 2: Global Curve Regime (Slope)
        # If PC2 Z-Score > 2.0, global yield curves are aggressively steepening (e.g. reflation).
        # Action: Initiate Curve Steepeners (Short backend, Long front-end).
        steepening_shock = df_sig['PC2_Slope_Z'] > 2.0
        flattening_shock = df_sig['PC2_Slope_Z'] < -2.0
        
        df_sig['Slope_Signal'] = np.select([steepening_shock, flattening_shock], [1, -1], default=0)
        
        # Master Aggregate Position (Combining Level and Slope impulses)
        df_sig['target_position'] = df_sig['Level_Signal'] + (0.5 * df_sig['Slope_Signal'])
        
        # Cap the max exposure
        df_sig['target_position'] = df_sig['target_position'].clip(-1.0, 1.0)
        
        return df_sig