import pytest
import pandas as pd
import numpy as np
from unittest.mock import patch, MagicMock

from src.analytics.engines.currency_basket_engine import CurrencyBasketEngine


def test_forward_basket_timeseries_and_trade_idea_mocked():
    # Mock database rows for fx_forwards table
    dates = pd.date_range('2026-01-01', periods=30, freq='B')
    mock_rows = []
    pairs = ['USDTHB', 'USDCNH', 'USDJPY', 'EURUSD', 'USDSGD', 'USDTWD']
    
    for d in dates:
        d_val = d.date()
        for p in pairs:
            # Outright and points
            out = 33.5 if 'THB' in p else (1.13 if 'EUR' in p else 1.30)
            pts = 0.2
            mock_rows.append((d_val, p, out, pts))

    mock_engine = MagicMock()
    mock_conn = MagicMock()
    mock_conn.execute.return_value.scalar.return_value = dates[-1].date()
    mock_conn.execute.return_value.fetchall.return_value = mock_rows
    mock_engine.connect.return_value.__enter__.return_value = mock_conn

    with patch('src.data.unified_dao._get_components') as mock_comp:
        mock_comp.return_value.query._canonical_store.engine = mock_engine

        # 1. Test time series calculation
        res = CurrencyBasketEngine.compute_forward_basket_timeseries(
            basket_key='THB',
            tenor='6M',
            lookback_days=180,
        )
        assert isinstance(res, dict)
        assert 'dates' in res
        assert 'fwd_series' in res
        assert 'spot_series' in res
        assert 'range_stats' in res
        assert len(res['dates']) == 30

        stats = res['range_stats']
        assert 'current' in stats
        assert 'min' in stats
        assert 'max' in stats
        assert 'median' in stats
        assert 'percentile' in stats
        assert 0.0 <= stats['percentile'] <= 100.0

        # 2. Test trade idea synthesis
        idea = CurrencyBasketEngine.generate_forward_basket_trade_idea(
            basket_key='THB',
            tenor='6M',
            lookback_days=180,
        )
        assert isinstance(idea, dict)
        assert 'direction' in idea
        assert 'entry' in idea
        assert 'target' in idea
        assert 'stop' in idea
        assert 'risk_reward' in idea
        assert 'rationale' in idea
        assert 'hedges' in idea
        assert len(idea['hedges']) > 0

