from __future__ import annotations

import numpy as np
import pandas as pd

from src.data.access.types import DataResult, DataStatus
from src.risk import regime_detector


def test_regime_history_accepts_wide_canonical_market_data(monkeypatch):
    index = pd.date_range("2024-01-01", periods=180, freq="B")
    values = {
        symbol: 100.0 + np.arange(len(index)) * (0.1 + position * 0.01)
        for position, symbol in enumerate(regime_detector.SYMBOLS)
    }

    class _Market:
        def history(self, **kwargs):
            assert kwargs["symbols"] == tuple(regime_detector.SYMBOLS)
            return DataResult(data=pd.DataFrame(values, index=index), status=DataStatus.VALID)

    class _DAO:
        market = _Market()

    monkeypatch.setattr(regime_detector, "dao", _DAO())

    result = regime_detector.get_regime_history(lookback_days=90)

    assert not result.empty
    assert {"date", "regime_label", "pc1_score", "regime_strength"}.issubset(result.columns)
    assert set(result["regime_label"]).issubset({"Risk-On", "Risk-Off", "Divergent"})
