from src.data.access.providers.krx import KRXProvider
from src.data.access.requests import HistoryRequest
import pytest
from unittest.mock import MagicMock, patch

def test_krx_empty_response_raises_error():
    provider = KRXProvider()
    
    # Patch _check_pykrx so that the test can proceed past the library check
    with patch('src.data.access.providers.krx._check_pykrx', return_value=True):
        # Mock _fetch_via_playwright to return an empty DataFrame
        mock_df = MagicMock()
        mock_df.empty = True
        with patch.object(provider, '_fetch_via_playwright', return_value=mock_df):
            # Mocking HistoryRequest
            request = MagicMock(spec=HistoryRequest)
            request.symbols = ['KOSPI']
            request.start = '2023-01-01'
            request.end = '2023-01-01'
            request.fields = ['close_price']
            
            # We expect a ProviderResponseError because dfs will be empty
            from src.data.access.providers.base import ProviderResponseError
            with pytest.raises(ProviderResponseError):
                provider.fetch_history(request)

if __name__ == "__main__":
    pytest.main([__file__])
