
import pytest
from src.core.dao.registry import TickerRegistry

def test_ticker_registry_lookup():
    registry = TickerRegistry()
    # Test canonical lookup for a common ticker
    assert registry.get_canonical('CSI 300') == 'SHSZ300 Index'
    assert registry.get_canonical('SPX') == 'SPX Index'
    # Test default pass-through for unknown tickers if defined
    assert registry.get_canonical('UNKNOWN_TICKER') == 'UNKNOWN_TICKER'
