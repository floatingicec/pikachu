"""
FX Carry Model — Regression Engine

Runs OLS regression per pair using 6 macro differentials as independent variables.
Computes lagged features (1-3 month lags) for each variable.
Outputs ForecastResult dataclass with level, pct_diff, r2, forecast_date.
"""

import pandas as pd
import numpy as np
import statsmodels.api as sm
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Tuple
import warnings
import logging

logger = logging.getLogger(__name__)

from src.pricing.fx_carry_data import fetch_fx_data, fetch_all_pairs
from src.pricing.fx_carry_tickers import FX_TICKERS


@dataclass
class ForecastResult:
    """Regression output for a single currency pair"""
    pair: str
    level: float           # Current rebased spot level (100 = start of window)
    pct_diff: float        # Predicted % change from current level (based on latest differentials)
    r2: float              # R-squared from OLS
    coefficients: Dict[str, float]  # coefficient per variable
    forecast_date: datetime
    n_observations: int
    residuals_std: float
    
    # Per-variable contributions (for bar chart)
    swap_contrib: float
    cpi_contrib: float
    rgdp_contrib: float
    m1_vel_contrib: float
    m1_growth_contrib: float
    debt_contrib: float


def _add_lags(df: pd.DataFrame, lag_cols: List[str], lags: List[int] = [1, 2, 3]) -> pd.DataFrame:
    """Add lagged columns for specified variables"""
    result = df.copy()
    for col in lag_cols:
        for lag in lags:
            result[f"{col}_lag{lag}"] = result[col].shift(lag)
    return result


# Independent variable columns (differentials)
DIFF_COLS = [
    "swap_diff",
    "cpi_diff", 
    "rgdp_diff",
    "m1_vel_diff",
    "m1_growth_diff",
    "debt_diff",
]


def _fit_ridge_regression(
    X: np.ndarray,
    y: np.ndarray,
    alpha: float = 1.0,
) -> Tuple[np.ndarray, float, np.ndarray]:
    """Fit L2-regularized (Ridge) linear regression with unpenalized intercept on standardized features.

    Returns (beta_original_scale_with_intercept, r2, y_pred).
    """
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    n, p = X.shape
    x_mean = np.mean(X, axis=0)
    x_std = np.std(X, axis=0)
    safe_std = np.where(x_std > 1e-12, x_std, 1.0)
    X_scaled = (X - x_mean) / safe_std
    y_mean = float(np.mean(y))
    y_centered = y - y_mean

    # Closed-form Ridge: (X'X + alpha * I) w = X'y (intercept unpenalized)
    gram = X_scaled.T @ X_scaled
    reg = float(max(alpha, 0.0)) * np.eye(p)
    # Zero out constant columns cleanly
    const_mask = x_std <= 1e-12
    if const_mask.any():
        reg[const_mask, const_mask] = 1.0
    w_scaled = np.linalg.solve(gram + reg, X_scaled.T @ y_centered)
    w_scaled[const_mask] = 0.0

    w_orig = w_scaled / safe_std
    intercept = y_mean - float(np.dot(x_mean, w_orig))
    beta = np.concatenate([[intercept], w_orig])

    X_design = np.column_stack([np.ones(n), X])
    y_pred = X_design @ beta
    ss_res = float(np.sum((y - y_pred) ** 2))
    ss_tot = float(np.sum((y - y_mean) ** 2))
    r2 = (1.0 - ss_res / ss_tot) if ss_tot > 1e-18 else 0.0
    return beta, float(r2), y_pred


def run_regression(
    pair: str,
    use_lags: bool = True,
    ridge_alpha: float = 1.0,
) -> Optional[ForecastResult]:
    """
    Run L2-regularized (Ridge) regression for a single currency pair and forecast
    using the full design matrix (intercept + contemporaneous + lagged differentials).
    
    Args:
        pair: e.g., "USD-ZAR"
        use_lags: if True, include 1-3 month lags of each differential
        ridge_alpha: L2 penalty weight on standardized features (default 1.0)
    
    Returns:
        ForecastResult or None if insufficient data
    """
    df = fetch_fx_data(pair)
    
    if df.empty or len(df) < 24:
        warnings.warn(f"Insufficient data for {pair}: {len(df) if not df.empty else 0} obs")
        return None
    
    # Add lagged features if requested
    lags = [1, 2, 3] if use_lags else []
    if use_lags:
        df = _add_lags(df, DIFF_COLS, lags=lags)
    
    # Build feature matrix
    feature_cols = DIFF_COLS.copy()
    if use_lags:
        for col in DIFF_COLS:
            for lag in lags:
                feature_cols.append(f"{col}_lag{lag}")
    
    # Target: spot changes (pct)
    df["spot_pct_change"] = df["spot"].pct_change()
    
    # Drop NaN rows
    df_clean = df.dropna(subset=["spot_pct_change"] + feature_cols)
    
    if len(df_clean) < 24:
        warnings.warn(f"Insufficient clean data for {pair}: {len(df_clean)} obs")
        return None
    
    X = df_clean[feature_cols].to_numpy(dtype=float)
    y = df_clean["spot_pct_change"].to_numpy(dtype=float)
    
    try:
        beta, r2, y_pred = _fit_ridge_regression(X, y, alpha=ridge_alpha)
    except Exception as e:
        warnings.warn(f"Regression failed for {pair}: {e}")
        return None
    
    # Residuals std
    residuals_std = float(np.std(y - y_pred))
    
    # Use latest row that has complete feature values (avoid NaN propagation from trailing row)
    latest_candidates = df.dropna(subset=feature_cols + ["spot"])
    latest = latest_candidates.iloc[-1] if not latest_candidates.empty else df_clean.iloc[-1]

    # Predict using the FULL design matrix: [1.0, contemporaneous..., lags...]
    x_latest_vec = latest[feature_cols].to_numpy(dtype=float)
    x_design_latest = np.concatenate([[1.0], x_latest_vec])
    full_pred = float(np.dot(x_design_latest, beta))

    # Map feature name -> beta index (offset +1 for intercept)
    col_to_beta = {col: float(beta[i + 1]) for i, col in enumerate(feature_cols)}

    # Attribute per-variable contribution summing contemporaneous + lag terms
    contributions = {}
    for col in DIFF_COLS:
        contrib = col_to_beta[col] * float(latest[col])
        for lag in lags:
            lag_col = f"{col}_lag{lag}"
            contrib += col_to_beta[lag_col] * float(latest[lag_col])
        contributions[col] = float(contrib)

    # Full predicted move (intercept + all contemporaneous & lagged contributions) in %
    pct_diff = full_pred * 100.0

    # Build coefficient dict (including intercept and all active features)
    coef_dict = {"intercept": float(beta[0])}
    for col in feature_cols:
        coef_dict[col] = col_to_beta[col]
    
    return ForecastResult(
        pair=pair,
        level=float(latest["spot"]),
        pct_diff=float(pct_diff),
        r2=float(r2),
        coefficients=coef_dict,
        forecast_date=datetime.now(),
        n_observations=len(df_clean),
        residuals_std=residuals_std,
        swap_contrib=contributions.get("swap_diff", 0.0),
        cpi_contrib=contributions.get("cpi_diff", 0.0),
        rgdp_contrib=contributions.get("rgdp_diff", 0.0),
        m1_vel_contrib=contributions.get("m1_vel_diff", 0.0),
        m1_growth_contrib=contributions.get("m1_growth_diff", 0.0),
        debt_contrib=contributions.get("debt_diff", 0.0),
    )



def _normalise_model_pair(pair: str) -> Optional[str]:
    if not pair or not isinstance(pair, str):
        return None
    raw = pair.strip().upper().replace('/', '').replace('_', '')
    if '-' in raw:
        parts = raw.split('-')
        if len(parts) == 2:
            raw = f"{parts[0]}{parts[1]}"
    valid_pairs = {t.pair.replace('-', ''): t.pair for t in FX_TICKERS}
    if raw in valid_pairs:
        return valid_pairs[raw]
    if len(raw) == 6:
        base, quote = raw[:3], raw[3:]
        if quote == 'USD' and f"USD{base}" in valid_pairs:
            return valid_pairs[f"USD{base}"]
        if base == 'USD' and f"USD{quote}" in valid_pairs:
            return valid_pairs[f"USD{quote}"]
    return None

def run_all_regressions(pairs: Optional[List[str]] = None, use_lags: bool = True) -> List[ForecastResult]:
    """Run regression for all pairs"""
    if pairs is None:
        pairs = [t.pair for t in FX_TICKERS]
    
    results = []
    for pair in pairs:
        norm_pair = _normalise_model_pair(pair) or pair
        logger.info(f"Running regression for {norm_pair}...")
        result = run_regression(norm_pair, use_lags=use_lags)
        if result is not None:
            results.append(result)
        else:
            logger.warning(f"Regression failed for {norm_pair}")
    
    return results


def results_to_dataframe(results: List[ForecastResult]) -> pd.DataFrame:
    """Convert list of ForecastResult to a sorted DataFrame"""
    data = []
    for r in results:
        data.append({
            "Pair": r.pair,
            "Level": r.level,
            "% Diff": r.pct_diff,
            "R²": r.r2,
            "N": r.n_observations,
            "Swap Contrib": r.swap_contrib,
            "CPI Contrib": r.cpi_contrib,
            "RGDP Contrib": r.rgdp_contrib,
            "M1 Vel Contrib": r.m1_vel_contrib,
            "M1 Growth Contrib": r.m1_growth_contrib,
            "Debt Contrib": r.debt_contrib,
            "Forecast Date": r.forecast_date,
        })
    
    df = pd.DataFrame(data)
    df = df.sort_values("% Diff", ascending=False).reset_index(drop=True)
    return df


if __name__ == "__main__":
    # Quick test
    print("Testing regression for USD-ZAR...")
    result = run_regression("USD-ZAR")
    if result:
        print(f"Level: {result.level:.2f}")
        print(f"% Diff: {result.pct_diff:.2%}")
        print(f"R²: {result.r2:.3f}")
    else:
        print("Regression failed")
