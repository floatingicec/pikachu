"""Tests for FXPointsEngine plumbing of new params."""
import pandas as pd
import pytest
from unittest.mock import patch, MagicMock


@pytest.fixture
def mock_scanner():
    """Mock ForwardScanner with a known df_res."""
    scanner = MagicMock()
    scanner.spot = 7.25
    scanner.base_ccy = "USD"
    scanner.quote_ccy = "CNH"
    scanner.base_rate_name = "SOFR"
    scanner.quote_rate_name = "CNH Fwd Rate"
    scanner.curve_slope = 0.5
    scanner.slope_zscore = 1.2
    scanner.curve_signal = "FLATTENER"
    scanner.imply_leg = "quote"
    scanner.turn_types = None
    scanner._build_turn_banner = MagicMock(return_value="📅 Next turn: IMM in 5 days (2026-07-01)")
    # Mock df_res with realistic columns
    scanner.df_res = pd.DataFrame({
        "Days": [1, 7, 30, 365],
        "Points": [0.5, 5.0, 50.0, 1450.0],
        "CNH Implied Yield (%)": [5.5, 5.4, 5.3, 5.0],
        "SOFR Yield (%)": [5.3, 5.3, 5.3, 5.3],
        "Carry Spread": [0.2, 0.1, 0.0, -0.3],
        "Z-Score (1Y)": [0.5, 0.3, 0.0, -1.5],
        "Carry-to-Risk": [1.0, 0.8, 0.5, 0.2],
        "Roll-Down P&L": [0.1, 0.0, -0.1, -0.2],
        "Composite Signal": [1.0, 0.5, 0.0, -2.0],
        "Signal Label": ["WATCH", "NEUTRAL", "NEUTRAL", "WATCH"],
        "Forward Momentum 1M": [0.01, 0.005, 0.0, -0.02],
        "CNH Fwd Rate (%)": [1.85, 1.85, 1.85, 1.85],
        "Basis (%)": [3.65, 3.55, 3.45, 3.15],
        "Basis Z-Score": [0.5, 0.3, 0.1, -0.5],
    }, index=["SN", "1W", "1M", "1Y"])
    scanner.run_analysis = MagicMock(return_value=scanner.df_res)
    return scanner


def test_engine_passes_imply_quote(mock_scanner):
    """Engine instantiates ForwardScanner with imply_leg='quote' when passed 'quote'."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    with patch("src.analytics.engines.fx_points_engine.ForwardScanner", return_value=mock_scanner) as MockFS:
        _ = engine.get_forward_scanner_analysis("USDCNH", 0.0, 0, imply_leg="quote")
    assert MockFS.call_args.kwargs.get("imply_leg") == "quote"


def test_engine_passes_imply_base(mock_scanner):
    """Engine instantiates ForwardScanner with imply_leg='base' when passed 'base'."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    with patch("src.analytics.engines.fx_points_engine.ForwardScanner", return_value=mock_scanner) as MockFS:
        _ = engine.get_forward_scanner_analysis("USDCNH", 0.0, 0, imply_leg="base")
    assert MockFS.call_args.kwargs.get("imply_leg") == "base"


def test_engine_passes_turn_types(mock_scanner):
    """Engine instantiates ForwardScanner with turn_types when passed."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    with patch("src.analytics.engines.fx_points_engine.ForwardScanner", return_value=mock_scanner) as MockFS:
        _ = engine.get_forward_scanner_analysis(
            "USDCNH", 0.0, 0, turn_types=["IMM", "Month-End"]
        )
    assert MockFS.call_args.kwargs.get("turn_types") == ["IMM", "Month-End"]


def test_engine_marks_sn_tn_on_rows(mock_scanner):
    """SN/TN/ON rows in the result df should have '*' suffix."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    with patch("src.analytics.engines.fx_points_engine.ForwardScanner", return_value=mock_scanner):
        res = engine.get_forward_scanner_analysis("USDCNH", 0.0, 0)
    # Check that the index has been rewritten
    assert "SN*" in res['df_styled'].index or any("SN*" in str(idx) for idx in [res['df_styled'].index])


def test_engine_returns_turn_banner(mock_scanner):
    """Engine return dict includes 'turn_banner' key."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    with patch("src.analytics.engines.fx_points_engine.ForwardScanner", return_value=mock_scanner):
        res = engine.get_forward_scanner_analysis("USDCNH", 0.0, 0)
    assert "turn_banner" in res
    assert "IMM" in res["turn_banner"]


def test_engine_returns_sn_caption(mock_scanner):
    """Engine return dict includes 'sn_caption' for the Streamlit tab to render."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    with patch("src.analytics.engines.fx_points_engine.ForwardScanner", return_value=mock_scanner):
        res = engine.get_forward_scanner_analysis("USDCNH", 0.0, 0)
    assert "sn_caption" in res
    assert "SN" in res["sn_caption"]
    assert "annualized" in res["sn_caption"]


def test_engine_aware_of_per_pair_pip_scale_and_value():
    """Verify FXPointsEngine and ForwardScanner are aware of currency-specific pip scale and values."""
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    from src.strategies.fwdscanner import ForwardScanner

    # Standard 4-decimal G10 (pip = 0.0001, scale = 10000)
    assert FXPointsEngine.pip_scale("EURUSD") == 10000.0
    assert FXPointsEngine.pip_value("EURUSD") == 0.0001
    assert ForwardScanner("EURUSD").pip_scale == 10000.0
    assert ForwardScanner("EURUSD").pip_value == 0.0001

    # 2-decimal currencies (JPY, THB, INR, HUF: pip = 0.01, scale = 100)
    assert FXPointsEngine.pip_scale("USDJPY") == 100.0
    assert FXPointsEngine.pip_value("USDJPY") == 0.01
    assert ForwardScanner("USDJPY").pip_scale == 100.0
    assert ForwardScanner("USDTHB").pip_scale == 100.0
    assert ForwardScanner("USDINR").pip_scale == 100.0

    # High-nominal / full-unit NDFs (KRW, IDR, TWD, PHP: pip = 1.0, scale = 1.0)
    assert FXPointsEngine.pip_scale("USDKRW") == 1.0
    assert FXPointsEngine.pip_value("USDKRW") == 1.0
    assert ForwardScanner("USDKRW").pip_scale == 1.0
    assert ForwardScanner("USDIDR").pip_scale == 1.0
    assert ForwardScanner("USDTWD").pip_scale == 1.0
    assert ForwardScanner("USDPHP").pip_scale == 1.0
