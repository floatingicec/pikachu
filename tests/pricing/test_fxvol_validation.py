import pytest
from src.pricing.option_strategy_builder import build_strategy

def test_validate_strike_parity_non_positive():
    """Strike must be positive."""
    legs = [{"type": "call", "strike": -10.0, "quantity": 1}]
    with pytest.raises(ValueError, match="Strike must be positive"):
        build_strategy(legs, validate=True)

def test_validate_strike_parity_zero():
    """Strike must be positive."""
    legs = [{"type": "call", "strike": 0.0, "quantity": 1}]
    with pytest.raises(ValueError, match="Strike must be positive"):
        build_strategy(legs, validate=True)

def test_validate_strike_parity_valid():
    """Valid strike should pass."""
    legs = [{"type": "call", "strike": 100.0, "quantity": 1}]
    try:
        build_strategy(legs, validate=True)
    except ValueError:
        pytest.fail("Valid strike raised ValueError unexpectedly")
