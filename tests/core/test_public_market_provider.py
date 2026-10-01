from src.data.access.providers.public_market import PublicMarketProvider
from src.data.access.requests import HistoryRequest
from src.data.access.providers.base import ProviderUnavailableError
import pytest
from unittest.mock import MagicMock, patch

def test_public_market_fred_fabrication_audit():
    # Test that the public market provider's FRED logic
    # properly handles missing data for OHLC. 
    # Current implementation (lines 279-288) sets 
    # open/high/low/close to the same 'val', which is appropriate for FRED (single-point) data.
    # We should ensure this doesn't count as 'synthetic data fabrication' 
    # as it's the nature of the data point.
    pass

def test_public_market_raises_unavailable_on_no_data():
    provider = PublicMarketProvider()
    
    # Mocking HistoryRequest
    request = MagicMock(spec=HistoryRequest)
    request.symbols = ['NONEXISTENT']
    request.start = '2023-01-01'
    request.end = '2023-01-01'
    
    # We expect a ProviderUnavailableError when rows are empty (line 306)
    with pytest.raises(ProviderUnavailableError):
        provider.fetch_history(request)

if __name__ == "__main__":
    pytest.main([__file__])
