from __future__ import annotations

import inspect

import pandas as pd

from src.data.access.types import DataResult, DataStatus
from src.risk import cb_policy_monitor


def test_cb_policy_has_no_import_time_engine_or_static_fed_snapshot():
    source = inspect.getsource(cb_policy_monitor)

    assert "get_pooled_engine" not in source
    assert "from sqlalchemy" not in source
    assert "FED_SNAPSHOT" not in source


def test_fed_snapshot_comes_from_typed_dataset(monkeypatch):
    expected = {
        "current_rate": 4.25,
        "next_meeting": "2026-09-16",
        "source": "licensed_feed",
    }

    class _Datasets:
        def load(self, dataset_id, **kwargs):
            assert dataset_id == "macro.central_bank_policy.latest"
            assert kwargs["filters"] == {"central_bank": "FED"}
            return DataResult(
                data=pd.DataFrame([expected]),
                status=DataStatus.VALID,
            )

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(cb_policy_monitor, "dao", _DAO(), raising=False)

    assert cb_policy_monitor.get_fed_rate_snapshot() == expected


def test_breakeven_history_uses_market_namespace(monkeypatch):
    class _Market:
        def history(self, **kwargs):
            assert set(kwargs["symbols"]) == {
                "USGGBE02 Index",
                "USGGBE05 Index",
                "USGGBE10 Index",
                "USGGBE30 Index",
            }
            return DataResult(
                data=pd.DataFrame(
                    [
                        {
                            "trade_date": "2026-07-27",
                            "symbol": symbol,
                            "close_price": value,
                        }
                        for symbol, value in (
                            ("USGGBE02 Index", 2.1),
                            ("USGGBE05 Index", 2.2),
                            ("USGGBE10 Index", 2.3),
                            ("USGGBE30 Index", 2.4),
                        )
                    ]
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        market = _Market()

    monkeypatch.setattr(cb_policy_monitor, "dao", _DAO(), raising=False)

    frame = cb_policy_monitor.fetch_breakeven_rates(days=30)

    assert list(frame.columns) == ["2Y", "5Y", "10Y", "30Y"]
