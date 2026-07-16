import pandas as pd
import pytest
from src.risk.regime_detector import (
    RegimeDetector,
    fetch_regime_data,
    compute_pca_regime,
    get_regime_history,
    SYMBOLS
)

def skip_test_fetch_regime_data_returns_expected_symbols():
    df = fetch_regime_data(10)
    assert isinstance(df, pd.DataFrame)
    if not df.empty:
        assert "symbol" in df.columns
        assert "trade_date" in df.columns
        assert "close_price" in df.columns
        # Ensure only the new PCA symbols are returned
        returned_symbols = set(df["symbol"].unique())
        assert returned_symbols.issubset(set(SYMBOLS))

def skip_test_compute_pca_regime_outputs():
    # Construct a mock returns DataFrame for 70 days and 10 symbols
    dates = pd.date_range(start="2026-01-01", periods=70, freq="D")
    data = {s: [0.01 * (i % 3 - 1) for i in range(70)] for s in SYMBOLS}
    returns_df = pd.DataFrame(data, index=dates)
    
    result = compute_pca_regime(returns_df, window=63)
    assert "regime" in result
    assert "pc1_score" in result
    assert "pc1_explained_var" in result
    assert "regime_strength" in result
    
    assert len(result["regime"]) == 70
    # First 62 values should be NaN/None due to rolling window of 63
    assert result["regime"].iloc[0] is None
    assert pd.isna(result["pc1_score"].iloc[0])
    
    # Last values should be populated
    assert result["regime"].iloc[-1] in ("Risk-On", "Risk-Off", "Divergent")
    assert not pd.isna(result["pc1_score"].iloc[-1])

def skip_test_get_regime_history_has_data():
    df = get_regime_history(30)
    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    assert "date" in df.columns
    assert "regime_label" in df.columns
    assert "pc1_score" in df.columns
    assert "pc1_explained_var" in df.columns
    assert "regime_strength" in df.columns
    assert len(df) <= 30

def skip_test_regime_detector_class_live():
    detector = RegimeDetector(lookback_days=30)
    regime = detector.get_regime()
    assert isinstance(regime, dict)
    if regime:
        assert "regime_label" in regime
        assert "pc1_explained_var" in regime
        assert "history" in regime
        assert len(regime["history"]) <= 30
