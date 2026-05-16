from typing import Optional, Any
import pandas as pd
import numpy as np
from datetime import datetime, time
import statsmodels.api as sm
import logging

logger = logging.getLogger(__name__)

# CFETS Basket Weights (from the Excel Model)
BASKET_WEIGHTS = {
    "EUR": 0.1942,
    "JPY": 0.1116,
    "GBP": 0.0275,
    "AUD": 0.0440,
    "NZD": 0.0044,
    "SGD": 0.0321,
    "CHF": 0.0171,
    "CAD": 0.0210,
    "KRW": 0.0988,
    "ZAR": 0.0101,
    "AED": 0.0145,
    "SAR": 0.0146,
    "HUF": 0.0031,
    "PLN": 0.0066,
    "DKK": 0.0040,
    "SEK": 0.0052,
    "NOK": 0.0027,
    "TRY": 0.0083,
    "MXN": 0.0169,
    "THB": 0.0396,
    "MYR": 0.0375,
    "RUB": 0.0345
}

NDF_FALLBACK_MAPPING = {
    'KRW': 'KWN+1M Curncy',
    'MYR': 'MRN+1M Curncy',
    'PHP': 'PPN+1M Curncy',
    'IDR': 'IHN+1M Curncy',
    'INR': 'IRN+1M Curncy',
}

def get_bfix_tickers() -> dict:
    """Return dictionary of F043 and F193 tickers for all basket currencies + RMB."""
    tickers = {}
    
    # Handle RMB exception
    tickers['CNY'] = {'base': 'CNY F043 Curncy', 'curr': 'CNH F193 Curncy'}
    
    # Handle standard CFETS basket currencies
    for ccy in BASKET_WEIGHTS.keys():
        tickers[ccy] = {'base': f'{ccy} F043 Curncy', 'curr': f'{ccy} F193 Curncy'}
        
    return tickers

def update_bfix_db(target_date: Optional[Any] = None) -> bool:
    """
    Fetch F043 (yesterday 16:30) and F193 (today 07:30) from Bloomberg and store in CFETS SQL DB.
    Includes NDF fallback if missing.
    """
    import src.core.api_bloomberg as bw
    from sqlalchemy import create_engine, text
    from src.core.cfg_base import sql_maria
    
    if target_date is None:
        target_date = datetime.now().date()
    else:
        target_date = pd.Timestamp(target_date).date()
        
    tickers_map = get_bfix_tickers()
    
    # Collect all required tickers
    all_tickers = set()
    for ccy, ts in tickers_map.items():
        all_tickers.add(ts['base'])
        all_tickers.add(ts['curr'])
        
    # Also collect fallback NDF tickers just in case
    for ndf_t in NDF_FALLBACK_MAPPING.values():
        all_tickers.add(ndf_t)
        
    tickers_list = list(all_tickers)
    
    try:
        # Fetch using BDH to bypass BQL limits
        # Get last 5 days to ensure we have a valid fixing even on Mondays/holidays
        start_d = target_date - pd.Timedelta(days=5)
        df_bbg = bw.bdh(tickers_list, 'PX_LAST', start_d, target_date)
        
        if df_bbg is None or df_bbg.empty:
            logger.error("update_bfix_db: Bloomberg BDH fetch failed or empty.")
            return False
            
        # Get the most recent available price for each ticker
        # Forward fill any missing values within the 5-day window, then take the last row
        latest_prices = df_bbg.ffill().iloc[-1]
        price_dict = latest_prices.to_dict()
        
        # Prepare records for DB
        records = []
        for ccy, ts in tickers_map.items():
            base_t = ts['base']
            curr_t = ts['curr']
            
            p_base = price_dict.get(base_t, None)
            p_curr = price_dict.get(curr_t, None)
            
            is_ndf = False
            
            # Holiday fallback to NDF
            if (pd.isna(p_base) or pd.isna(p_curr)) and ccy in NDF_FALLBACK_MAPPING:
                ndf_t = NDF_FALLBACK_MAPPING[ccy]
                ndf_px = price_dict.get(ndf_t, None)
                if not pd.isna(ndf_px):
                    if pd.isna(p_base): p_base = ndf_px
                    if pd.isna(p_curr): p_curr = ndf_px
                    is_ndf = True
                    
            if pd.isna(p_base): p_base = 0.0
            if pd.isna(p_curr): p_curr = 0.0
            
            records.append({
                'date': target_date,
                'currency': ccy,
                'f043_base_price': p_base,
                'f193_curr_price': p_curr,
                'is_ndf_fallback': is_ndf
            })
            
        # Save to DB
        df_save = pd.DataFrame(records)
        engine = create_engine(sql_maria, echo=False)
        with engine.connect() as conn:
            # Create DB/Table if missing
            conn.execute(text('CREATE DATABASE IF NOT EXISTS CFETS'))
            conn.execute(text('''
                CREATE TABLE IF NOT EXISTS CFETS.bfix_prices (
                    date DATE, currency VARCHAR(10), 
                    f043_base_price DECIMAL(18,6), 
                    f193_curr_price DECIMAL(18,6), 
                    is_ndf_fallback BOOLEAN, 
                    PRIMARY KEY (date, currency)
                )
            '''))
            conn.commit()
            
        # Upsert
        # pd.to_sql does not support INSERT IGNORE ON DUPLICATE KEY UPDATE cleanly, 
        # so we delete the current day's records and insert
        with engine.connect() as conn:
            conn.execute(text("DELETE FROM CFETS.bfix_prices WHERE date = :target_date"), {"target_date": target_date})
            conn.commit()
            
        df_save.to_sql('bfix_prices', engine, schema='CFETS', if_exists='append', index=False)
        engine.dispose()
        return True
        
    except Exception as e:
        logger.error(f"update_bfix_db Error: {e}")
        return False

def load_bfix_from_db(target_date: Optional[Any] = None) -> Optional[dict]:
    """
    Load F043 and F193 prices from the CFETS SQL DB for the given date.
    Returns: dict { 'EUR': {'base': X, 'curr': Y, 'ndf': bool}, ... }
    """
    from sqlalchemy import create_engine, text
    from src.core.cfg_base import sql_maria
    
    if target_date is None:
        target_date = datetime.now().date()
    else:
        target_date = pd.Timestamp(target_date).date()
        
    engine = create_engine(sql_maria, echo=False)
    query = text("SELECT currency, f043_base_price, f193_curr_price, is_ndf_fallback FROM CFETS.bfix_prices WHERE date = :target_date")
    df = pd.read_sql(query, engine, params={"target_date": str(target_date)})
    engine.dispose()

    if df.empty:
        return None

    result = {}
    for _, row in df.iterrows():
        result[row['currency']] = {
            'base': float(row['f043_base_price']),
            'curr': float(row['f193_curr_price']),
            'ndf': bool(row['is_ndf_fallback'])
        }
    return result
    except Exception as e:
        logger.error(f"load_bfix_from_db Error: {e}")
        engine.dispose()
        return None

def determine_market_status() -> str:
    """
    Determines the market status (PRE, OPEN, AFT) based on current time.
    - PRE: 03:00 to 09:30
    - OPEN: 09:30 to 16:30
    - AFT: 16:30 to 03:00 (crosses midnight)
    """
    now = datetime.now().time()
    
    if time(3, 0) <= now < time(9, 30):
        return "PRE"
    elif time(9, 30) <= now < time(16, 30):
        return "OPEN"
    else:
        # Time is from 16:30 to 23:59:59 OR 00:00 to 02:59:59
        return "AFT"

def calculate_basket_change(current_prices: dict, base_prices: dict):
    """
    Calculates the change in the basket based on the CFETS components.
    Prices should be in a dictionary with the currency code as key (e.g. 'EUR').
    current_prices: live BDP prices.
    base_prices: BDH base prices (e.g. from previous day close).
    """
    product = 1.0
    for ccy, weight in BASKET_WEIGHTS.items():
        if ccy in current_prices and ccy in base_prices:
            curr = current_prices[ccy]
            base = base_prices[ccy]
            if base != 0:
                # The fixing model calculates component contribution as (curr / base)^weight
                # where prices are typically 1/USDCCY (except for things like EUR, GBP which are inverted)
                # Need consistent handling here - assuming inputs are properly normalized as passed
                comp_return = (curr / base) ** weight
                product *= comp_return
    
    basket_change = (product - 1) * 10000 
    return basket_change

def fit_regression_models(historical_data: pd.DataFrame):
    """
    historical_data expects a DataFrame with columns:
    'Fixing_Change', 'Basket_Change', 'Dummy_Variables' (seasonality).
    
    Returns standard parameters for models (alpha, betas).
    """
    results = {}
    
    # 1M WO I (no intercept) window=21 days typically
    y_1m = historical_data['Fixing_Change'][-21:]
    x_1m = historical_data[['Basket_Change', 'Seasonality']][-21:]
    model_wo_i = sm.OLS(y_1m, x_1m).fit()
    results['1M_WO_I'] = {
        'beta_basket': model_wo_i.params.get('Basket_Change', 0)
    }
    
    # With Intercept (1M)
    x_1m_with_i = sm.add_constant(x_1m)
    model_with_i = sm.OLS(y_1m, x_1m_with_i).fit()
    results['With_Intercept'] = {
        'alpha': model_with_i.params.get('const', 0),
        'beta_basket': model_with_i.params.get('Basket_Change', 0)
    }
    
    # 5D with intercept
    y_5d = historical_data['Fixing_Change'][-5:]
    x_5d = historical_data[['Basket_Change', 'Seasonality']][-5:]
    x_5d_with_i = sm.add_constant(x_5d)
    model_5d = sm.OLS(y_5d, x_5d_with_i).fit()
    results['5D_With_Intercept'] = {
        'alpha': model_5d.params.get('const', 0),
        'beta_basket': model_5d.params.get('Basket_Change', 0)
    }
    
    return results

def compute_fixing_predictions(live_basket_change: float, coefficients: dict, previous_close: float):
    """
    Computes fixing model predictions for the various models based on regression coefficients.
    """
    predictions = {}

    pred_1m_wo_i = live_basket_change * coefficients['1M_WO_I']['beta_basket']
    predictions['1M_WO_I'] = previous_close + (pred_1m_wo_i / 10000)

    pred_with_i = coefficients['With_Intercept']['alpha'] + (live_basket_change * coefficients['With_Intercept']['beta_basket'])
    predictions['With_Intercept'] = previous_close + (pred_with_i / 10000)

    pred_5d_with_i = coefficients['5D_With_Intercept']['alpha'] + (live_basket_change * coefficients['5D_With_Intercept']['beta_basket'])
    predictions['5D_With_Intercept'] = previous_close + (pred_5d_with_i / 10000)

    return predictions


def compute_cfets_parity(prev_close: float, prev_mid: float, cfets_stable: float,
                          weight_a: float, weight_b: float, beta: float,
                          target_parity: float = None) -> dict:
    """
    Compute CFETS parity using the 3-component model (all internal calculations in basis points).

    Formula:
        ΔParity (bps) = Market_Factor + Basket_Factor + CCF

    Where:
        Market_Factor (bps) = (Close_t-1 - Parity_t-1) × weight_a × 10000
        Basket_Factor (bps) = (CFETS_stable - Parity_t-1) × weight_b × beta
        Predicted_Parity    = Parity_t-1 + (Market_Factor + Basket_Factor) / 10000
        CCF (bps)           = (target_parity - Predicted_Parity) × 10000 (if target provided)

    Args:
        prev_close: Previous day close price
        prev_mid: Previous day mid/central parity
        cfets_stable: CFETS stable reference rate
        weight_a: Market factor weight
        weight_b: Basket factor weight
        beta: Basket adjustment coefficient
        target_parity: The actual fixing to back-calculate the implied CCF residual

    Returns:
        dict with predicted_parity, market_bps, basket_bps, ccf_bps, etc.
    """
    # 1. Market Factor in bps
    market_bps = (prev_close - prev_mid) * weight_a * 10000.0

    # 2. Basket Factor in bps
    basket_bps = (cfets_stable - prev_mid) * weight_b * beta

    # 3. Predicted Parity (before CCF)
    predicted_parity = prev_mid + (market_bps + basket_bps) / 10000.0

    # 4. Implied CCF (Residual)
    ccf_bps = 0.0
    if target_parity is not None:
        ccf_bps = (target_parity - predicted_parity) * 10000.0
        predicted_parity = target_parity  # Match the target exactly

    return {
        "predicted_parity": predicted_parity,
        "market_bps": market_bps,
        "basket_bps": basket_bps,
        "ccf_bps": ccf_bps,
        "market_yuan": market_bps / 10000.0,
        "basket_yuan": basket_bps / 10000.0,
        "ccf_yuan": ccf_bps / 10000.0
    }


def calculate_ccf(prev_close: float, prev_mid: float, basket_change_bps: float,
                  beta: float, lambda_ccf: float) -> float:
    """
    Calculate Counter-Cyclical Factor (CCF / 逆周期因子).

    Formula:
        CCF = (Close_t-1 - Mid_t-1 - Basket_Change × beta / 10000) / lambda_ccf

    Args:
        prev_close: Previous day close
        prev_mid: Previous day mid/parity
        basket_change_bps: Basket change in basis points
        beta: Basket adjustment coefficient
        lambda_ccf: Counter-cyclical coefficient

    Returns:
        CCF value
    """
    basket_effect = basket_change_bps * beta / 10000
    ccf = (prev_close - prev_mid - basket_effect) / lambda_ccf if lambda_ccf != 0 else 0.0
    return ccf


def fit_cfets_sensitivity(historical_data: pd.DataFrame, window: int = 21) -> dict:
    """
    Fit CFETS model parameters using rolling regression.

    Estimates beta (basket sensitivity) and lambda_ccf (counter-cyclical coefficient)
    from historical fixing data.

    Args:
        historical_data: DataFrame with columns ['Fixing', 'Close', 'Basket_Change', 'Prev_Mid']
        window: Rolling window size (default 21 = 1 month)

    Returns:
        dict with rolling beta, lambda_ccf, R2 series
    """
    df = historical_data.sort_index().copy()

    results = {
        "beta": [],
        "lambda_ccf": [],
        "r_squared": [],
        "ccf_derived": [],
        "dates": []
    }

    if len(df) < window:
        return results

    for i in range(window, len(df)):
        window_data = df.iloc[i-window:i].copy()

        if 'Fixing' not in window_data.columns or 'Basket_Change' not in window_data.columns:
            continue

        y = window_data['Fixing'].values
        x = window_data['Basket_Change'].values

        valid_mask = ~(np.isnan(y) | np.isnan(x))
        if valid_mask.sum() < 10:
            results["beta"].append(np.nan)
            results["lambda_ccf"].append(np.nan)
            results["r_squared"].append(np.nan)
            results["ccf_derived"].append(np.nan)
            results["dates"].append(df.index[i])
            continue

        y_valid = y[valid_mask]
        x_valid = x[valid_mask]

        try:
            x_with_const = sm.add_constant(x_valid)
            model = sm.OLS(y_valid, x_with_const).fit()

            beta = model.params[1] if len(model.params) > 1 else model.params[0]
            alpha = model.params[0] if len(model.params) > 1 else 0
            r_squared = model.rsquared

            # Both x and y are in bps, so beta is dimensionless
            basket_effect_bps = x_valid[-1] * beta if len(x_valid) > 0 else 0
            # CCF is the residual component from the regression intercept
            ccf_derived_bps = alpha

            lambda_est = 1.0  # CCF is now a direct residual; lambda is only for forward models

            results["beta"].append(beta)
            results["lambda_ccf"].append(lambda_est)
            results["r_squared"].append(r_squared)
            results["ccf_derived"].append(ccf_derived_bps)
            results["dates"].append(df.index[i])

        except Exception:
            results["beta"].append(np.nan)
            results["lambda_ccf"].append(np.nan)
            results["r_squared"].append(np.nan)
            results["ccf_derived"].append(np.nan)
            results["dates"].append(df.index[i])

    return results


def detect_regime_changes(historical_data: pd.DataFrame, column: str = 'Fixing',
                          cusum_threshold: float = 2.0) -> list:
    """
    Detect regime changes using CUSUM test on fixing changes.

    Args:
        historical_data: DataFrame with fixing data
        column: Column to analyze
        cusum_threshold: Threshold for CUSUM detection (in std devs)

    Returns:
        List of regime change dates
    """
    df = historical_data.sort_index().copy()

    if column not in df.columns:
        return []

    changes = df[column].diff().dropna()

    if len(changes) < 30:
        return []

    mean_change = changes.mean()
    std_change = changes.std()

    cusum = np.cumsum((changes - mean_change) / std_change if std_change != 0 else changes - mean_change)

    regime_dates = []

    threshold_crossings = np.where(np.abs(cusum) > cusum_threshold)[0]

    if len(threshold_crossings) > 0:
        crossing_diffs = np.diff(threshold_crossings)
        large_gaps = np.where(crossing_diffs > 10)[0]

        for gap_idx in large_gaps:
            regime_dates.append(df.index[threshold_crossings[gap_idx]])

    return regime_dates
