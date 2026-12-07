from datetime import date, datetime, timezone

import pandas as pd

from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine
from src.dash_app.tabs import macro_monitor_tab
from src.data.access import AccessPolicy, DataResult, DataStatus
from src.risk.market_driver_engine import MarketDriverEngine


class _Market:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def history(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


class _DAO:
    def __init__(self, result):
        self.market = _Market(result)


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


def test_fed_funds_curve_uses_unified_dao_history():
    symbols = [f"FF{i} Comdty" for i in range(1, 13)]
    frame = pd.DataFrame(
        {
            "trade_date": [pd.Timestamp("2026-07-27")] * len(symbols),
            "symbol": symbols,
            "close_price": [95.0 + i / 10 for i in range(len(symbols))],
        }
    )
    data_access = _DAO(_result(frame))

    actual = MacroMonitorEngine.fetch_fed_funds_futures(
        data_access=data_access,
        as_of=date(2026, 7, 28),
    )

    assert actual["Contract"].tolist() == symbols
    assert actual["Implied Rate"].iloc[0] == 5.0
    assert data_access.market.calls[0]["symbols"] == tuple(symbols)
    assert data_access.market.calls[0]["policy"] is AccessPolicy.BACKTEST


def test_inflation_monitor_uses_unified_dao_history():
    symbols = (
        "CPI YOY Index",
        "PCE CMOM Index",
        "USGGBE10 Index",
        "USGGBE05 Index",
        "USGGBE02 Index",
    )
    dates = pd.date_range("2026-05-01", periods=3, freq="MS")
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "symbol": symbol,
                    "close_price": [2.0, 2.1, 2.2],
                }
            )
            for symbol in symbols
        ],
        ignore_index=True,
    )
    data_access = _DAO(_result(frame))

    actual = MacroMonitorEngine.fetch_inflation_metrics(
        data_access=data_access,
        as_of=date(2026, 7, 28),
    )

    assert set(actual.columns) == {
        "CPI Headline (YoY %)",
        "Core PCE (MoM %)",
        "10Y Breakeven (%)",
        "5Y Breakeven (%)",
        "2Y Breakeven (%)",
    }
    assert len(actual) == 3
    requested_groups = [call["symbols"] for call in data_access.market.calls]
    assert requested_groups == [
        ("CPI YOY Index",),
        ("PCE CMOM Index",),
        ("USGGBE10 Index", "USGGBE05 Index", "USGGBE02 Index"),
    ]


def test_macro_market_inputs_return_empty_when_canonical_data_is_unavailable():
    data_access = _DAO(_result(None, DataStatus.UNAVAILABLE))

    assert MacroMonitorEngine.fetch_fed_funds_futures(
        data_access=data_access,
        as_of=date(2026, 7, 28),
    ).empty
    assert MacroMonitorEngine.fetch_inflation_metrics(
        data_access=data_access,
        as_of=date(2026, 7, 28),
    ).empty


def test_fci_model_uses_canonical_market_proxies():
    symbols = (
        "USGG2YR Index",
        "USGG10YR Index",
        "LF98OAS Index",
        "SPX Index",
        "DXY Curncy",
    )
    dates = pd.bdate_range("2025-01-02", periods=320)
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "symbol": symbol,
                    "close_price": [
                        base + index * slope for index in range(len(dates))
                    ],
                }
            )
            for symbol, base, slope in (
                ("USGG2YR Index", 4.0, 0.001),
                ("USGG10YR Index", 4.3, 0.0005),
                ("LF98OAS Index", 3.0, -0.001),
                ("SPX Index", 5_000, 1.0),
                ("DXY Curncy", 102, -0.002),
            )
        ],
        ignore_index=True,
    )
    data_access = _DAO(_result(frame))

    actual = MacroMonitorEngine.get_fci_data(
        60,
        data_access=data_access,
        as_of=date(2026, 7, 28),
    )

    assert actual.columns.tolist() == [
        "FCI",
        "Short_Rates_Contrib",
        "Long_Rates_Contrib",
        "Credit_Contrib",
        "Equity_Contrib",
        "FX_Contrib",
    ]
    expected_requested = (
        "USGG2YR Index",
        "USGG10YR Index",
        "LF98OAS Index",
        "HYG US Equity",
        "SPX Index",
        "DXY Curncy",
    )
    assert 1 <= len(actual) <= 60
    assert data_access.market.calls[0]["symbols"] == expected_requested


def test_regime_model_uses_canonical_market_proxies():
    symbols = (
        "SPX Index",
        "HYG US Equity",
        "VIX Index",
        "USGG10YR Index",
    )
    dates = pd.bdate_range("2025-01-02", periods=320)
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "symbol": symbol,
                    "close_price": [
                        base + index * slope for index in range(len(dates))
                    ],
                }
            )
            for symbol, base, slope in (
                ("SPX Index", 5_000, 1.0),
                ("HYG US Equity", 75, 0.01),
                ("VIX Index", 20, -0.005),
                ("USGG10YR Index", 4.3, 0.0005),
            )
        ],
        ignore_index=True,
    )
    data_access = _DAO(_result(frame))

    actual = MacroMonitorEngine.get_regime_probabilities(
        60,
        data_access=data_access,
        as_of=date(2026, 7, 28),
    )

    probability_columns = [
        "Recovery",
        "Expansion",
        "Slowdown",
        "Contraction",
    ]
    assert 1 <= len(actual) <= 60
    assert actual[probability_columns].sum(axis=1).round(8).eq(1.0).all()
    assert actual["Dominant_Regime"].notna().all()
    assert actual.attrs.get("inflation_source") == "nominal_equity_proxy"
    assert data_access.market.calls[0]["symbols"] == (*symbols, "USGGBE10 Index")


def test_market_driver_attribution_uses_unified_dao(monkeypatch):
    target = "KRW Curncy"
    factors = tuple(MarketDriverEngine().default_factors.values())
    symbols = (target, *factors)
    dates = pd.bdate_range("2026-01-02", periods=120)
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "symbol": symbol,
                    "close_price": [
                        base + index * 0.01 for index in range(len(dates))
                    ],
                }
            )
            for base, symbol in enumerate(symbols, start=100)
        ],
        ignore_index=True,
    )
    data_access = _DAO(_result(frame))
    expected = pd.DataFrame(
        {"SPX": [0.6], "Unexplained": [0.4]},
        index=[dates[-1]],
    )
    monkeypatch.setattr(
        MarketDriverEngine,
        "decompose_drivers",
        lambda self, target_returns, factor_returns, window: expected,
    )

    actual = MacroMonitorEngine.compute_market_drivers(
        target,
        60,
        data_access=data_access,
        as_of=date(2026, 7, 28),
    )

    pd.testing.assert_frame_equal(actual, expected)
    assert data_access.market.calls[0]["symbols"] == symbols


def test_macro_data_does_not_invent_a_cycle_phase(monkeypatch):
    monkeypatch.setattr(
        MacroMonitorEngine,
        "fetch_fed_funds_futures",
        lambda: pd.DataFrame(),
    )
    monkeypatch.setattr(
        MacroMonitorEngine,
        "fetch_inflation_metrics",
        lambda: pd.DataFrame(),
    )
    monkeypatch.setattr(
        MacroMonitorEngine,
        "get_regime_probabilities",
        lambda _lookback: pd.DataFrame(),
    )

    rendered = str(
        macro_monitor_tab.render_macro_monitor_content("tab-macro-data")
    )

    assert "Regime model data unavailable" in rendered
    assert "Current Estimated Phase" not in rendered


def test_empty_macro_model_tabs_render_warnings(monkeypatch):
    monkeypatch.setattr(
        MacroMonitorEngine,
        "get_regime_probabilities",
        lambda _lookback: pd.DataFrame(),
    )
    monkeypatch.setattr(
        MacroMonitorEngine,
        "get_fci_data",
        lambda _lookback: pd.DataFrame(),
    )

    regime = str(
        macro_monitor_tab.render_macro_monitor_content("tab-regime-model")
    )
    fci = str(macro_monitor_tab.render_macro_monitor_content("tab-fci-model"))

    assert "Regime model data unavailable" in regime
    assert "Financial conditions data unavailable" in fci
