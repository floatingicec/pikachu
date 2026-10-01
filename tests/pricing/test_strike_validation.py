import pytest
import numpy as np
from src.pricing.option_strategy_builder import build_strategy, preset_strategy

def test_strike_validation_reproduction():
    """Verify that current implementation lacks strike validation."""
    spot = 1.0
    legs = [{"type": "call", "direction": "buy", "strike": -1.0, "quantity": 1}]
    
    # This should raise a ValueError when implemented
    with pytest.raises(ValueError, match="Strike must be positive"):
        build_strategy(legs)

if __name__ == "__main__":
    test_strike_validation_reproduction()
