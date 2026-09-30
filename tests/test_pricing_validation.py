import pytest
from src.pricing.validation import PricingValidator

def test_negative_volatility_raises_error():
    validator = PricingValidator()
    with pytest.raises(ValueError, match="Volatility must be non-negative"):
        validator.validate(vol=-0.1, skew=0.1, price=10.0)

def test_invalid_skew_raises_error():
    validator = PricingValidator()
    with pytest.raises(ValueError, match="Skew must be within physical bounds"):
        validator.validate(vol=0.2, skew=1.5, price=10.0)

def test_negative_price_raises_error():
    validator = PricingValidator()
    with pytest.raises(ValueError, match="Price must be non-negative"):
        validator.validate(vol=0.2, skew=0.1, price=-1.0)
