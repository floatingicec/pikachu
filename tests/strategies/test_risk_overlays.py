from src.strategies.risk_overlays import calculate_risk_parity_size, check_funding_stress

def test_risk_parity_size():
    # Volatility of 10% should give size X, vol of 20% should give X/2
    size_low_vol = calculate_risk_parity_size(0.10, target_risk_usd=100000)
    size_high_vol = calculate_risk_parity_size(0.20, target_risk_usd=100000)
    assert size_high_vol < size_low_vol
    
def test_funding_stress():
    assert isinstance(check_funding_stress(), bool)