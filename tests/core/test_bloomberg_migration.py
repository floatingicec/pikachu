from __future__ import annotations

import unittest.mock as mock
import pandas as pd
import pytest

import src.core.api_bloomberg as bw
from src.core.api_bloomberg import bdp, bdh, bulkref, bds


@pytest.mark.real_bloomberg_wrapper
def test_bdp_facade_with_xbbg():
    mock_df = pd.DataFrame([
        {"ticker": "AAPL US Equity", "field": "PX_LAST", "value": 150.0},
        {"ticker": "AAPL US Equity", "field": "VOLUME", "value": 1000},
        {"ticker": "MSFT US Equity", "field": "PX_LAST", "value": 300.0},
        {"ticker": "MSFT US Equity", "field": "VOLUME", "value": 2000},
    ])

    with mock.patch("src.core.api_bloomberg.blp.bdp", return_value=mock_df) as m_bdp:
        res = bdp(["AAPL US Equity", "MSFT US Equity"], ["PX_LAST", "VOLUME"])
        assert isinstance(res, pd.DataFrame)
        assert "PX_LAST" in res.columns
        assert "VOLUME" in res.columns
        assert res.loc["AAPL US Equity", "PX_LAST"] == 150.0
        assert res.loc["MSFT US Equity", "PX_LAST"] == 300.0
        assert m_bdp.called


@pytest.mark.real_bloomberg_wrapper
def test_bdp_facade_single_field_value_compat():
    mock_df = pd.DataFrame([
        {"ticker": "AAPL US Equity", "field": "PX_LAST", "value": 175.5},
    ])

    with mock.patch("src.core.api_bloomberg.blp.bdp", return_value=mock_df):
        res = bdp("AAPL US Equity", "PX_LAST")
        assert isinstance(res, pd.DataFrame)
        assert "PX_LAST" in res.columns
        assert "value" in res.columns
        assert res.loc["AAPL US Equity", "PX_LAST"] == 175.5
        assert res.loc["AAPL US Equity", "value"] == 175.5


@pytest.mark.real_bloomberg_wrapper
def test_bdh_facade_with_xbbg():
    mock_df = pd.DataFrame([
        {"ticker": "AAPL US Equity", "date": "2024-01-02", "field": "PX_LAST", "value": 150.0},
        {"ticker": "AAPL US Equity", "date": "2024-01-03", "field": "PX_LAST", "value": 152.0},
    ])

    with mock.patch("src.core.api_bloomberg.blp.bdh", return_value=mock_df) as m_bdh:
        res = bdh("AAPL US Equity", "PX_LAST", date1="2024-01-01", date2="2024-01-05")
        assert isinstance(res, pd.DataFrame)
        assert not res.empty
        assert m_bdh.called
        assert res.iloc[0, 0] == 150.0
        assert res.iloc[1, 0] == 152.0


@pytest.mark.real_bloomberg_wrapper
def test_bulkref_and_bds_facade_with_xbbg():
    mock_bds = pd.DataFrame([
        {"ticker": "YCSW0490 Index", "field": "CURVE_TENOR_RATES", "Tenor": "1M", "Rate": 5.25},
        {"ticker": "YCSW0490 Index", "field": "CURVE_TENOR_RATES", "Tenor": "3M", "Rate": 5.20},
    ])

    with mock.patch("src.core.api_bloomberg.blp.bds", return_value=mock_bds) as m_bds:
        res_bulk = bulkref("YCSW0490 Index", "CURVE_TENOR_RATES")
        assert isinstance(res_bulk, pd.DataFrame)
        assert len(res_bulk) == 2
        assert "Tenor" in res_bulk.columns
        assert m_bds.called

        res_bds = bds("YCSW0490 Index", "CURVE_TENOR_RATES")
        assert isinstance(res_bds, pd.DataFrame)
        assert len(res_bds) == 2
