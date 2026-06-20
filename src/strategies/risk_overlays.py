import math

def calculate_risk_parity_size(annualized_vol: float, target_risk_usd: float = 100000) -> float:
    """
    Calculate position size using inverse volatility.
    Size = Target Risk / Vol
    """
    if annualized_vol <= 0:
        return 0.0
    return round(target_risk_usd / annualized_vol, 2)

def check_funding_stress() -> bool:
    """
    Check if systemic funding stress is too high.
    (Stubbed implementation)
    """
    return False # Default safe
