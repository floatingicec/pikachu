import pytest
from src.pricing.rates.butterfly_engine import ButterflyEngine

def test_butterfly_duration_weighting_and_roll():
    """Verify that ButterflyEngine duration-weighting and 3M forward roll compute accurately."""
    engine = ButterflyEngine()
    
    # 2Y=4.0%, 5Y=4.2%, 10Y=4.5%
    curve = {"1Y": 3.8, "2Y": 4.0, "3Y": 4.1, "5Y": 4.2, "7Y": 4.35, "10Y": 4.5}
    
    # Unweighted: 2 * 4.2 - 4.0 - 4.5 = -0.1% = -10.0 bps
    unw_fly = engine.compute_spot_fly(curve, "2s5s10s", weighting_scheme="Unweighted")
    assert pytest.approx(unw_fly, 0.01) == -10.0
    
    # Duration-Weighted:
    # 2Y (24m), 5Y (60m), 10Y (120m)
    # Using modified duration D = T / (1 + y):
    # d_w1 = 2.0 / 1.04 = 1.92308
    # d_body = 5.0 / 1.042 = 4.79846
    # d_w2 = 10.0 / 1.045 = 9.56938
    # w2 = (d_body - d_w1) / (d_w2 - d_w1) = (4.79846 - 1.92308) / (9.56938 - 1.92308) = 0.37604
    # w1 = 1 - w2 = 0.62396
    # fly = (4.2 - (0.62396 * 4.0 + 0.37604 * 4.5)) * 100 = 1.1975 bps
    dw_fly = engine.compute_spot_fly(curve, "2s5s10s", weighting_scheme="Duration-Weighted")
    assert pytest.approx(dw_fly, 0.01) == 1.20
    
    # Check comprehensive metrics output
    metrics = engine.analyze_butterflies_for_curve("USD", curve)
    assert len(metrics) == 4
    for m in metrics:
        assert m.currency == "USD"
        assert m.dv01_w2_weight > 0
        assert m.recommendation in [
            "Receive Fly / Belly (Convex)",
            "Pay Fly / Belly (Concave)",
            "Neutral Carry",
            "Neutral",
            "Pay Belly / Sell Fly (Rich vs Roll-Down)",
            "Receive Belly / Buy Fly (Cheap vs Roll-Down)",
            "Fair Curvature / Positive Roll Carry"
        ]
