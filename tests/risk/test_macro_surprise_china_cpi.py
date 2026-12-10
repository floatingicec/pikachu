"""
test_macro_surprise_china_cpi.py — Verify China Core CPI and Industrial Input Prices (PPIRM)
"""
import pandas as pd

from src.data.access.types import DataResult, DataStatus
from src.risk import macro_surprise_monitor
from src.risk.macro_surprise_monitor import CN_INDICATORS, fetch_chinese_macro_momentum


def test_chinese_indicators_contain_core_cpi_and_ppirm():
    assert "CN_CORE_CPI_YOY" in CN_INDICATORS
    assert "CN_PPI_RM_YOY" in CN_INDICATORS
    assert "CN_CPI_EX_FOOD_YOY" not in CN_INDICATORS
    assert CN_INDICATORS["CN_CORE_CPI_YOY"] == "Core CPI (ex Food & Energy YoY%)"
    assert CN_INDICATORS["CN_PPI_RM_YOY"] == "Industrial Input Prices (PPIRM YoY%)"


def test_chinese_macro_momentum_separates_core_cpi_and_ppirm(monkeypatch):
    class _Datasets:
        def load(self, dataset_id, *, filters):
            assert dataset_id == "macro.indicators.history"
            assert filters["country_code"] == "CN"
            return DataResult(
                data=pd.DataFrame(
                    [
                        {"indicator_code": "CN_CORE_CPI_YOY", "report_date": "2026-04-30", "metric_value": 0.5},
                        {"indicator_code": "CN_CORE_CPI_YOY", "report_date": "2026-05-31", "metric_value": 0.6},
                        {"indicator_code": "CN_PPI_RM_YOY", "report_date": "2026-09-30", "metric_value": 6.1},
                        {"indicator_code": "CN_PPI_RM_YOY", "report_date": "2026-10-31", "metric_value": 7.4},
                    ]
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        datasets = _Datasets()

    monkeypatch.setattr(macro_surprise_monitor, "dao", _DAO(), raising=False)
    df = fetch_chinese_macro_momentum(lookback_days=365 * 3)
    assert not df.empty

    core_cpi_row = df[df["sub_component"] == "Core CPI (ex Food & Energy YoY%)"]
    assert not core_cpi_row.empty
    core_val = float(core_cpi_row.iloc[0]["current_value"])
    assert 0.0 <= core_val <= 2.0, f"Expected realistic Core CPI between 0.0% and 2.0%, got {core_val}"
    assert core_val == 0.6

    ppirm_row = df[df["sub_component"] == "Industrial Input Prices (PPIRM YoY%)"]
    assert not ppirm_row.empty
    ppirm_val = float(ppirm_row.iloc[0]["current_value"])
    assert ppirm_val == 7.4
    assert core_val != ppirm_val
