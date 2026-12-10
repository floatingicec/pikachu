import warnings
import numpy as np
import pandas as pd
from sklearn.linear_model import ElasticNet, ElasticNetCV
from sklearn.preprocessing import StandardScaler


class MarketDriverEngine:
    """
    Market Driver / Variance Decomposition Engine.
    Uses a rolling ElasticNet regression framework to quantify active macro drivers
    for target assets without stalling Waitress worker threads.
    """

    def __init__(self):
        self.default_factors = {
            "US 10Y": "USGG10YR Index",
            "SPX": "SPX Index",
            "DXY": "DXY Curncy",
            "VIX": "VIX Index",
            "Brent": "CO1 Comdty",
            "Copper": "HG1 Comdty",
        }

    def decompose_drivers(self, df_target: pd.Series, df_factors: pd.DataFrame, window: int = 60) -> pd.DataFrame:
        """
        Runs a rolling ElasticNet regression (weekly cadence + exact final day) to
        quantify variance decomposition across macro factors plus 'Unexplained'.
        """
        if isinstance(df_target, pd.DataFrame):
            df_target = df_target.iloc[:, 0]
        df_target.name = "Target"

        df = pd.concat([df_target, df_factors], axis=1).dropna()
        window = max(20, int(window or 60))

        if len(df) < window:
            raise ValueError(f"Insufficient data. Required at least {window} overlapping periods, got {len(df)}.")

        factor_cols = df_factors.columns.tolist()
        eval_indices = sorted(set(list(range(window, len(df) + 1, 10)) + [len(df)]))
        results = []
        dates = []

        tuned_alpha = 0.001
        tuned_l1 = 0.5
        tune_every = 8

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")

            for step_num, i in enumerate(eval_indices):
                slice_df = df.iloc[i - window : i]
                target_date = slice_df.index[-1]

                X = slice_df[factor_cols].values
                y = slice_df["Target"].values

                if np.std(y) < 1e-8 or np.all(np.std(X, axis=0) < 1e-12):
                    row_res = {col: 0.0 for col in factor_cols}
                    row_res["Unexplained"] = 1.0
                    results.append(row_res)
                    dates.append(target_date)
                    continue

                scaler = StandardScaler()
                X_scaled = scaler.fit_transform(X)

                # Re-tune regularization via compact ElasticNetCV periodically and on final snapshot
                should_tune = (step_num % tune_every == 0) or (i == len(df))
                try:
                    if should_tune:
                        cv_model = ElasticNetCV(
                            l1_ratio=[0.05, 0.2, 0.5],
                            alphas=np.logspace(-6, -2, 20),
                            cv=3,
                            random_state=42,
                            max_iter=1500,
                            n_jobs=1,
                        )
                        cv_model.fit(X_scaled, y)
                        tuned_alpha = max(1e-6, float(cv_model.alpha_))
                        tuned_l1 = float(cv_model.l1_ratio_)
                        model = cv_model
                    else:
                        model = ElasticNet(
                            alpha=tuned_alpha,
                            l1_ratio=tuned_l1,
                            random_state=42,
                            max_iter=1500,
                        )
                        model.fit(X_scaled, y)

                    # Guard against degenerate zero-shrinkage when clear linear explanatory power exists
                    if float(np.sum(np.abs(model.coef_))) <= 1e-12:
                        fallback_model = ElasticNet(alpha=1e-4, l1_ratio=0.1, random_state=42, max_iter=1500)
                        fallback_model.fit(X_scaled, y)
                        if fallback_model.score(X_scaled, y) > 0.05:
                            model = fallback_model

                    r_squared = float(model.score(X_scaled, y))
                    r_squared = max(0.0, min(1.0, r_squared))
                except ValueError:
                    r_squared = 0.0
                    model = type("Fallback", (), {"coef_": np.zeros(X_scaled.shape[1])})()

                unexplained = 1.0 - r_squared
                coefs = np.abs(model.coef_)
                sum_coefs = float(np.sum(coefs))

                row_res = {}
                if sum_coefs > 1e-12 and r_squared > 0.0:
                    normalized_coefs = (coefs / sum_coefs) * r_squared
                    for j, col in enumerate(factor_cols):
                        row_res[col] = float(normalized_coefs[j])
                else:
                    for col in factor_cols:
                        row_res[col] = 0.0
                    unexplained = 1.0

                row_res["Unexplained"] = float(unexplained)
                results.append(row_res)
                dates.append(target_date)

        return pd.DataFrame(results, index=dates)
