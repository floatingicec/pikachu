import pandas as pd
import numpy as np
import datetime as dt

def get_fci_data(lookback_days=365) -> pd.DataFrame:
    """
    Generate mock Financial Conditions Index (FCI) data.
    Higher values = Tighter conditions.
    Lower values = Looser conditions.
    """
    np.random.seed(100)
    dates = pd.date_range(end=dt.datetime.today(), periods=lookback_days, freq='B')
    
    n = len(dates)
    
    # Random walk for components
    short_rates = np.cumsum(np.random.randn(n) * 0.02) + 5.0
    long_rates = np.cumsum(np.random.randn(n) * 0.03) + 4.5
    credit_spreads = np.cumsum(np.random.randn(n) * 0.05) + 1.5
    equity_idx = np.cumsum(np.random.randn(n) * 0.01) # higher equity = looser
    fx_rate = np.cumsum(np.random.randn(n) * 0.02)
    
    # Standardize components
    def standardize(series):
        return (series - np.mean(series)) / np.std(series)
    
    z_short = standardize(short_rates) * 0.25
    z_long = standardize(long_rates) * 0.25
    z_credit = standardize(credit_spreads) * 0.25
    z_equity = -standardize(equity_idx) * 0.15 # Inverted: higher equity -> negative Z (looser)
    z_fx = standardize(fx_rate) * 0.10
    
    fci = z_short + z_long + z_credit + z_equity + z_fx
    
    df = pd.DataFrame({
        'FCI': fci,
        'Short_Rates_Contrib': z_short,
        'Long_Rates_Contrib': z_long,
        'Credit_Contrib': z_credit,
        'Equity_Contrib': z_equity,
        'FX_Contrib': z_fx
    }, index=dates)
    
    return df
