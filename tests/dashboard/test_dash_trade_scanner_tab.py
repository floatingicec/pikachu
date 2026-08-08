import pandas as pd

from src.dash_app.tabs import trade_scanner_tab


class _FakeDAO:
    def __init__(self, carry: pd.DataFrame, signals: pd.DataFrame | None = None):
        self._carry = carry
        self._signals = signals if signals is not None else pd.DataFrame()

    def load_latest_carry(self) -> pd.DataFrame:
        return self._carry

    def load_signal_log(self, limit: int = 200) -> pd.DataFrame:
        return self._signals


def _extract_table_data(component):
    table = component.children[1]
    return table.data


def test_trade_scanner_maps_dao_carry_columns_to_display_rows(monkeypatch):
    carry = pd.DataFrame(
        {
            "pair": ["USDCNH"],
            "analysis_date": ["2026-07-19"],
            "carry_bps": [23.4],
            "carry_zscore": [1.7],
            "fwd_zscore": [0.5],
            "basis_zscore": [0.2],
        }
    )
    monkeypatch.setattr(trade_scanner_tab, "dao", _FakeDAO(carry))

    result = trade_scanner_tab.compute_trade_scanner(1, None)
    data = _extract_table_data(result)

    assert data[0]["Asset"] == "USDCNH"
    assert data[0]["Metric"] == "23.4 bps"
    assert data[0]["Conviction Base"] == 17.0


def test_trade_scanner_maps_dao_signal_columns_to_display_rows(monkeypatch):
    signals = pd.DataFrame(
        {
            "pair": ["USDJPY"],
            "direction": ["SHORT"],
            "strategy": ["Mean Reversion"],
            "confidence": [72.0],
        }
    )
    monkeypatch.setattr(trade_scanner_tab, "dao", _FakeDAO(pd.DataFrame(), signals))

    result = trade_scanner_tab.compute_trade_scanner(1, None)
    data = _extract_table_data(result)

    assert data[0]["Asset"] == "USDJPY"
    assert data[0]["Type"] == "Mean Reversion"
    assert data[0]["Direction"] == "SHORT"
    assert data[0]["Conviction Base"] == 72.0
