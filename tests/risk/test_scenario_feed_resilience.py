import numpy as np
import pandas as pd
import pytest
from unittest.mock import patch, MagicMock
import dash_bootstrap_components as dbc
from dash import html

from src.core.api_bloomberg import bdp, BloombergQueryError, BloombergUnavailable
from src.dash_app.tabs.scenario_tab import (
    run_scenario_optimizer,
    project_covariance_psd,
)


def test_bdp_returns_none_and_warns_on_unknown_security(caplog):
    """BDP must log a warning and return None for unknown securities without raising."""
    with patch("src.core.api_bloomberg.blp", None), \
         patch("src.core.api_bloomberg.HAS_XBBG", False), \
         patch("src.core.api_bloomberg.get_connection") as mock_conn:
        mock_con_inst = MagicMock()
        mock_con_inst.ref.side_effect = ValueError("Unknow security 'CNH3MDF Index'")
        mock_conn.return_value = mock_con_inst

        with caplog.at_level("WARNING"):
            result = bdp("CNH3MDF Index", "PX_LAST", raise_errors=False)

        assert result is None
        # Must log warning and not error
        assert any("warning" in r.levelname.lower() for r in caplog.records)
        assert not any("error" in r.levelname.lower() for r in caplog.records)


def test_bdp_raises_when_requested_on_unknown_security():
    """BDP raises BloombergQueryError when raise_errors=True for unknown securities."""
    with patch("src.core.api_bloomberg.blp", None), \
         patch("src.core.api_bloomberg.HAS_XBBG", False), \
         patch("src.core.api_bloomberg.get_connection") as mock_conn:
        mock_con_inst = MagicMock()
        mock_con_inst.ref.side_effect = ValueError("Unknow security 'CNH3MDF Index'")
        mock_conn.return_value = mock_con_inst

        with pytest.raises(BloombergQueryError):
            bdp("CNH3MDF Index", "PX_LAST", raise_errors=True)


def test_bdp_returns_none_and_warns_on_connection_error(caplog):
    """BDP must log a warning and return None when connection is unavailable."""
    with patch("src.core.api_bloomberg.blp", None), \
         patch("src.core.api_bloomberg.HAS_XBBG", False), \
         patch("src.core.api_bloomberg.get_connection", return_value=None):
        with caplog.at_level("WARNING"):
            result = bdp("SPX Index", "PX_LAST", raise_errors=False)

        assert result is None
        assert any("warning" in r.levelname.lower() for r in caplog.records)
        assert not any("error" in r.levelname.lower() for r in caplog.records)


def test_project_covariance_psd_clips_eigenvalues():
    """Covariance projection must regularize negative eigenvalues to min_eig."""
    # Indefinite matrix with negative eigenvalue
    cov_bad = np.array([
        [1.0, 0.9, 0.7],
        [0.9, 1.0, 0.9],
        [0.7, 0.9, 0.1],
    ])
    raw_eigs = np.linalg.eigvalsh(cov_bad)
    assert np.min(raw_eigs) < 0.0

    cov_psd = project_covariance_psd(cov_bad, min_eig=1e-6)
    psd_eigs = np.linalg.eigvalsh(cov_psd)

    # Must be symmetric and positive semi-definite with min eig >= 1e-6
    np.testing.assert_allclose(cov_psd, cov_psd.T, atol=1e-12)
    assert np.min(psd_eigs) >= 1e-6 - 1e-12


def test_project_covariance_psd_preserves_valid_matrix():
    """Valid positive definite covariance matrix should remain unchanged."""
    cov_valid = np.array([
        [2.0, 0.5],
        [0.5, 1.5],
    ])
    cov_psd = project_covariance_psd(cov_valid, min_eig=1e-6)
    np.testing.assert_allclose(cov_psd, cov_valid, atol=1e-10)


def test_project_covariance_psd_invalid_dimensions():
    """Non-square or non-2D matrices must raise ValueError."""
    with pytest.raises(ValueError, match="square 2D"):
        project_covariance_psd(np.array([1.0, 2.0]))
    with pytest.raises(ValueError, match="square 2D"):
        project_covariance_psd(np.zeros((2, 3)))


def test_scenario_tab_degrades_gracefully_on_unknown_tickers():
    """Scenario optimizer must display a warning card identifying missing risk factors and rank trades."""
    scenarios_data = [
        {"name": "Base Shock", "probability": 0.5, "shocks": {"SPX": 2.0, "EURUSD": -1.0}},
        {"name": "Severe Stress", "probability": 0.5, "shocks": {"SPX": -10.0, "EURUSD": -5.0}},
    ]
    # Trade 1 has standard factor SPX, Trade 2 has missing factor CNH3MDF Index
    trades_data = [
        {
            "name": "SPX Long",
            "instrument": "SPX",
            "asset_class": "equity",
            "direction": 1,
            "notional": 1000000.0,
            "sensitivity": 1.0,
        },
        {
            "name": "CNH Fwd Degradation",
            "instrument": "CNH3MDF Index",
            "asset_class": "rates",
            "direction": 1,
            "notional": 5000000.0,
            "sensitivity": 0.5,
        },
    ]

    metrics, table, fig_heat, fig_bar = run_scenario_optimizer(
        n_clicks=1,
        scenarios_data=scenarios_data,
        trades_data=trades_data,
    )

    # Must contain warning card naming CNH3MDF Index
    assert metrics is not None
    metrics_str = str(metrics)
    assert "CNH3MDF Index" in metrics_str
    assert "Missing" in metrics_str or "missing" in metrics_str

    # Table and figures must still be populated
    assert table is not None
    assert len(table.data) == 2
    assert fig_heat is not None
    assert len(fig_heat.data) > 0
    assert fig_bar is not None
    assert len(fig_bar.data) > 0
