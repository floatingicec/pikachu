from __future__ import annotations

from datetime import date
import inspect

import pandas as pd
import pytest

from src.data.access import AccessPolicy, DataResult, DataStatus, DataUnavailableError
from src.analytics import dao_views
from src.analytics.engines import idea_engine, quantlib_dash_engine
from src.dash_app.tabs import quantamental_tab, variable_workshop_tab, vol_lab_tab


def test_close_history_projects_canonical_rows_to_wide_frame(monkeypatch):
    class _Market:
        def history(self, **kwargs):
            assert kwargs == {
                "symbols": ("SPX Index", "VIX Index"),
                "start": date(2026, 7, 1),
                "end": date(2026, 7, 28),
                "fields": ("close_price",),
                "policy": AccessPolicy.ANALYSIS,
            }
            return DataResult(
                data=pd.DataFrame(
                    [
                        {
                            "trade_date": date(2026, 7, 28),
                            "symbol": "SPX Index",
                            "close_price": 6400.0,
                        },
                        {
                            "trade_date": date(2026, 7, 28),
                            "symbol": "VIX Index",
                            "close_price": 15.0,
                        },
                    ]
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        market = _Market()

    monkeypatch.setattr(dao_views, "dao", _DAO())

    result = dao_views.close_history(
        ("SPX Index", "VIX Index"),
        start=date(2026, 7, 1),
        end=date(2026, 7, 28),
    )
    frame = result.require_usable()

    assert list(frame.columns) == ["SPX Index", "VIX Index"]
    assert frame.loc[pd.Timestamp("2026-07-28"), "SPX Index"] == 6400.0


def test_close_history_accepts_the_current_wide_dao_contract(monkeypatch):
    class _Market:
        def history(self, **_kwargs):
            return DataResult(
                data=pd.DataFrame(
                    {"SPX Index": [6400.0], "VIX Index": [15.0]},
                    index=pd.DatetimeIndex(["2026-07-28"], name="datetime"),
                ),
                status=DataStatus.VALID,
            )

    class _DAO:
        market = _Market()

    monkeypatch.setattr(dao_views, "dao", _DAO())

    result = dao_views.close_history(
        ("SPX Index", "VIX Index"),
        start=date(2026, 7, 1),
        end=date(2026, 7, 28),
    )

    frame = result.require_usable()
    assert list(frame.columns) == ["SPX Index", "VIX Index"]
    assert frame.loc[pd.Timestamp("2026-07-28"), "VIX Index"] == 15.0


def test_close_history_blocks_analysis_when_requested_symbol_is_missing(monkeypatch):
    class _Market:
        def history(self, **kwargs):
            return DataResult(
                data=pd.DataFrame(
                    [
                        {
                            "trade_date": date(2026, 7, 28),
                            "symbol": "SPX Index",
                            "close_price": 6400.0,
                        }
                    ]
                ),
                status=DataStatus.DEGRADED,
            )

    class _DAO:
        market = _Market()

    monkeypatch.setattr(dao_views, "dao", _DAO())

    with pytest.raises(DataUnavailableError) as exc_info:
        dao_views.close_history(
            ("SPX Index", "VIX Index"),
            start=date(2026, 7, 1),
            end=date(2026, 7, 28),
        ).require_usable()

    assert exc_info.value.warnings[0].code == "DASHBOARD_SYMBOLS_MISSING"
    assert exc_info.value.warnings[0].details["symbols"] == ("VIX Index",)


@pytest.mark.parametrize(
    "module",
    (
        quantamental_tab,
        variable_workshop_tab,
        vol_lab_tab,
        idea_engine,
        quantlib_dash_engine,
    ),
)
def test_migrated_menu_tabs_do_not_reference_legacy_data_loader(module):
    assert "data_loader.get_history" not in inspect.getsource(module)


def test_migrated_callbacks_do_not_fabricate_missing_market_inputs():
    assert "np.random" not in inspect.getsource(quantamental_tab.compute_vintage)
    assert "else 100.0" not in inspect.getsource(vol_lab_tab.calibrate_surface)
