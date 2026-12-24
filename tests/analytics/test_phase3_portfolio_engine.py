from __future__ import annotations

import datetime as dt
import pandas as pd
import pytest

from src.analytics.engines.portfolio_engine import (
    PortfolioEngine,
    parse_fx_pair,
    parse_option_ticker,
)
from src.pricing.multileg import InstrumentType, MultiLegTrade, StructureType, TradeLeg
from src.pricing.valuation_result import ValuationStatus


class _EmptyDAO:
    pass


def test_parse_fx_pair_handles_all_g10_and_asia_pairs_without_price_heuristic():
    assert parse_fx_pair("USDJPY") == ("USD", "JPY")
    assert parse_fx_pair("USDJPY Curncy") == ("USD", "JPY")
    assert parse_fx_pair("USDCNH") == ("USD", "CNH")
    assert parse_fx_pair("USDSGD") == ("USD", "SGD")
    assert parse_fx_pair("USDSGD Curncy") == ("USD", "SGD")
    assert parse_fx_pair("EURUSD") == ("EUR", "USD")
    assert parse_fx_pair("EUR/GBP") == ("EUR", "GBP")
    assert parse_fx_pair("AAPL US Equity") is None
    assert parse_fx_pair("SPX Index") is None
    assert parse_fx_pair("USOSFR2 Curncy") is None
    assert parse_fx_pair("USDUSD") is None


def test_parse_option_ticker_supports_iso_and_compact_formats():
    opt1 = parse_option_ticker("SPY 20261218 C 100")
    assert opt1 is not None
    assert opt1["expiry"] == "2026-12-18"
    assert opt1["type"] == "call"
    assert opt1["strike"] == 100.0

    opt2 = parse_option_ticker("SPX 2026-08-21 P7400")
    assert opt2 is not None
    assert opt2["expiry"] == "2026-08-21"
    assert opt2["type"] == "put"
    assert opt2["strike"] == 7400.0


def test_mark_to_market_converts_usdcnh_usdsgd_eurusd_and_cross_pairs(monkeypatch):
    eng = PortfolioEngine(data_access=_EmptyDAO())
    positions = pd.DataFrame(
        [
            {"position_id": 1, "ticker": "USDCNH", "quantity": 1_000_000.0, "average_cost": 7.00, "asset_class": "FX"},
            {"position_id": 2, "ticker": "USDSGD Curncy", "quantity": 1_000_000.0, "average_cost": 1.30, "asset_class": "FX"},
            {"position_id": 3, "ticker": "EURUSD", "quantity": 1_000_000.0, "average_cost": 1.08, "asset_class": "FX"},
            {"position_id": 4, "ticker": "EURGBP", "quantity": 1_000_000.0, "average_cost": 0.85, "asset_class": "FX"},
        ]
    )
    spot_map = {
        "USDCNH": 7.35,
        "USDSGD Curncy": 1.35,
        "EURUSD": 1.10,
        "EURGBP": 0.86,
        "GBPUSD": 1.25,
    }
    monkeypatch.setattr(eng, "get_positions", lambda pid: positions)
    monkeypatch.setattr(eng, "_get_latest_price", lambda tk: spot_map[tk])
    monkeypatch.setattr(eng, "_value_position_structurally", lambda *a, **k: None)

    mtm = eng.mark_to_market(1).set_index("ticker")

    exp_cnh_pnl = 1_000_000.0 * (7.35 - 7.00) / 7.35
    assert mtm.loc["USDCNH", "unrealized_pnl"] == pytest.approx(exp_cnh_pnl, rel=1e-6)
    assert mtm.loc["USDCNH", "market_value"] == pytest.approx(1_000_000.0 + exp_cnh_pnl, rel=1e-6)

    exp_sgd_pnl = 1_000_000.0 * (1.35 - 1.30) / 1.35
    assert mtm.loc["USDSGD Curncy", "unrealized_pnl"] == pytest.approx(exp_sgd_pnl, rel=1e-6)
    assert mtm.loc["USDSGD Curncy", "market_value"] == pytest.approx(1_000_000.0 + exp_sgd_pnl, rel=1e-6)

    assert mtm.loc["EURUSD", "unrealized_pnl"] == pytest.approx(20_000.0, rel=1e-6)
    assert mtm.loc["EURUSD", "market_value"] == pytest.approx(1_100_000.0, rel=1e-6)

    # EURGBP cross: MV_USD = 1M * 0.86 * 1.25 = 1,075,000; PnL_USD = 1M * (0.86 - 0.85) * 1.25 = 12,500
    assert mtm.loc["EURGBP", "unrealized_pnl"] == pytest.approx(12_500.0, rel=1e-6)
    assert mtm.loc["EURGBP", "market_value"] == pytest.approx(1_075_000.0, rel=1e-6)


def test_mark_to_market_cross_pair_fails_closed_when_quote_usd_missing(monkeypatch):
    eng = PortfolioEngine(data_access=_EmptyDAO())
    positions = pd.DataFrame(
        [{"position_id": 1, "ticker": "EURGBP", "quantity": 1_000_000.0, "average_cost": 0.85, "asset_class": "FX"}]
    )
    monkeypatch.setattr(eng, "get_positions", lambda pid: positions)
    monkeypatch.setattr(eng, "_get_latest_price", lambda tk: 0.86 if tk == "EURGBP" else None)
    monkeypatch.setattr(eng, "_value_position_structurally", lambda *a, **k: None)

    mtm = eng.mark_to_market(1).set_index("ticker")
    assert mtm.loc["EURGBP", "price_source"] == "Missing FX"
    assert mtm.loc["EURGBP", "market_value"] == 0.0
    assert mtm.loc["EURGBP", "unrealized_pnl"] == 0.0


def test_structural_option_and_greeks_apply_100x_contract_multiplier(monkeypatch):
    eng = PortfolioEngine()
    monkeypatch.setattr(eng, "_get_latest_price", lambda tk: 100.0)
    monkeypatch.setattr(eng, "_resolve_risk_free_rate", lambda ccy, d: 0.04)

    res = eng._value_position_structurally(
        "SPY 20261218 C 100", average_cost=5.0, quantity=10.0, date_val=dt.date(2026, 6, 15)
    )
    assert res is not None
    assert res["market_value"] == pytest.approx(res["price"] * 10.0 * 100.0, rel=1e-6)
    assert res["unrealized_pnl"] == pytest.approx((res["price"] - 5.0) * 10.0 * 100.0, rel=1e-6)

    # Verify compute_greeks applies 100x contract multiplier and uses _resolve_risk_free_rate
    eval_date = dt.date(2026, 6, 15)
    dates = pd.bdate_range(end=eval_date, periods=40)
    und_prices = [100.0 * (1.0 + (0.01 if i % 2 == 0 else -0.008)) for i in range(len(dates))]
    und_prices[-1] = 100.0
    hist_df = pd.DataFrame({"SPY US Equity": und_prices}, index=dates)

    positions = pd.DataFrame(
        [{"position_id": 1, "ticker": "SPY 20261218 C 100", "quantity": 10.0, "average_cost": 5.0, "asset_class": "Option"}]
    )
    monkeypatch.setattr(eng, "get_positions", lambda pid: positions)
    monkeypatch.setattr(eng, "_history", lambda tickers, start, end: hist_df)

    called_rates = []

    def _track_rf(ccy, d):
        called_rates.append((ccy, d))
        return 0.04

    monkeypatch.setattr(eng, "_resolve_risk_free_rate", _track_rf)
    greeks = eng.compute_greeks(1, as_of_date=eval_date).set_index("ticker")

    assert len(called_rates) >= 1
    # ATM call delta ~ 0.58; with spot=100, qty=10, multiplier=100 -> dollar delta ~ 58,400 (NOT ~584!)
    assert 40_000.0 < greeks.loc["SPY 20261218 C 100", "Delta"] < 75_000.0
    assert greeks.loc["SPY 20261218 C 100", "Vega"] > 100.0


def test_structural_future_applies_contract_multiplier(monkeypatch):
    eng = PortfolioEngine(data_access=_EmptyDAO())

    class _FakeBacktester:
        def __init__(self, *args, **kwargs):
            pass

        def _value_trade(self, trade_spec, d):
            assert trade_spec["trade_type"] == "Future"
            assert trade_spec["multiplier"] == 50.0
            return {"price": 7250.0, "npv": (7250.0 - 7200.0) * 50.0}

    import src.backtest.portfolio_backtester as pb_mod

    monkeypatch.setattr(pb_mod, "PortfolioBacktester", _FakeBacktester)
    res = eng._value_position_structurally(
        "ES1_TRADE", average_cost=7200.0, quantity=3.0, date_val=dt.date(2026, 6, 15)
    )
    assert res is not None
    assert res["price"] == pytest.approx(7250.0)
    assert res["market_value"] == pytest.approx(7250.0 * 3.0 * 50.0, rel=1e-6)
    assert res["unrealized_pnl"] == pytest.approx((7250.0 - 7200.0) * 3.0 * 50.0, rel=1e-6)


def test_missing_risk_free_rate_fails_closed(monkeypatch):
    eng = PortfolioEngine(data_access=_EmptyDAO())
    assert eng._resolve_risk_free_rate("ZZZ", dt.date(2026, 6, 15)) is None

    monkeypatch.setattr(eng, "_get_latest_price", lambda tk: 100.0)
    monkeypatch.setattr(eng, "_resolve_risk_free_rate", lambda ccy, d: None)

    # Structural valuation must fail closed (None), never synthesize rf_rate=0.05
    res = eng._value_position_structurally(
        "SPY 20261218 C 100", average_cost=5.0, quantity=10.0, date_val=dt.date(2026, 6, 15)
    )
    assert res is None

    # compute_greeks must NOT call ql_opt.van_opt with hardcoded rf_rate=0.05 when rf is None
    dates = pd.bdate_range(end=dt.date(2026, 6, 15), periods=40)
    hist_df = pd.DataFrame({"SPY US Equity": [100.0 + (i % 3) for i in range(len(dates))]}, index=dates)
    positions = pd.DataFrame(
        [{"position_id": 1, "ticker": "SPY 20261218 C 100", "quantity": 10.0, "average_cost": 5.0, "asset_class": "Option"}]
    )
    monkeypatch.setattr(eng, "get_positions", lambda pid: positions)
    monkeypatch.setattr(eng, "_history", lambda tickers, start, end: hist_df)

    from src.pricing.ql_opt import ql_opt

    def _forbid_van_opt(*args, **kwargs):
        raise AssertionError("ql_opt.van_opt must not be called when risk-free rate is unavailable")

    monkeypatch.setattr(ql_opt, "van_opt", _forbid_van_opt)
    greeks = eng.compute_greeks(1, as_of_date=dt.date(2026, 6, 15)).set_index("ticker")
    assert greeks.loc["SPY 20261218 C 100", "Vega"] == 0.0


def test_value_multileg_group_conserves_base_currency_and_fails_closed():
    eng = PortfolioEngine(data_access=_EmptyDAO())
    as_of = dt.date(2026, 6, 15)
    trade = MultiLegTrade(
        leg_group_id="EURUSD_STRADDLE_PE",
        structure_type=StructureType.STRADDLE,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="call_leg",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"strike": 1.10, "expiry_date": dt.date(2026, 9, 15), "option_type": "call"},
            ),
            TradeLeg(
                leg_id="put_leg",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"strike": 1.10, "expiry_date": dt.date(2026, 9, 15), "option_type": "put"},
            ),
        ],
    )
    vr_ok = eng.value_multileg_group(
        trade,
        as_of_date=as_of,
        market_ctx={"fx_spots": {"EURUSD": 1.10}, "rates": {"EUR": 0.025, "USD": 0.045}, "fx_vols": {"EURUSD": 0.08}},
    )
    assert vr_ok.status == ValuationStatus.OK
    assert vr_ok.value is not None
    assert vr_ok.value.base_currency == "USD"
    assert vr_ok.value.total_pv_base > 0.0
    assert vr_ok.value.total_pv_base == pytest.approx(
        sum(lv.present_value_base for lv in vr_ok.value.leg_valuations), rel=1e-9
    )

    vr_fail = eng.value_multileg_group(trade, as_of_date=as_of, market_ctx={})
    assert vr_fail.status == ValuationStatus.UNAVAILABLE
    assert vr_fail.value is None


def test_compute_greeks_preserves_ql_evaluation_date(monkeypatch):
    import QuantLib as ql

    sentinel = ql.Date(15, 1, 2025)
    ql.Settings.instance().evaluationDate = sentinel
    try:
        eng = PortfolioEngine()
        eval_date = dt.date(2026, 6, 15)
        dates = pd.bdate_range(end=eval_date, periods=40)
        und_prices = [100.0 * (1.0 + (0.01 if i % 2 == 0 else -0.008)) for i in range(len(dates))]
        und_prices[-1] = 100.0
        hist_df = pd.DataFrame({"SPY US Equity": und_prices}, index=dates)
        positions = pd.DataFrame(
            [{"position_id": 1, "ticker": "SPY 20261218 C 100", "quantity": 5.0, "average_cost": 5.0, "asset_class": "Option"}]
        )
        monkeypatch.setattr(eng, "get_positions", lambda pid: positions)
        monkeypatch.setattr(eng, "_history", lambda tickers, start, end: hist_df)
        monkeypatch.setattr(eng, "_get_latest_price", lambda tk: 100.0)
        monkeypatch.setattr(eng, "_resolve_risk_free_rate", lambda ccy, d: 0.04)

        greeks = eng.compute_greeks(1, as_of_date=eval_date)
        assert not greeks.empty
        assert ql.Settings.instance().evaluationDate == sentinel
    finally:
        ql.Settings.instance().evaluationDate = sentinel


def test_historical_as_of_date_propagates_to_cross_fx_mtm_and_multileg(monkeypatch):
    hist_date = dt.date(2025, 11, 14)
    recorded_ends: list[dt.date] = []

    class _HistDAO:
        class _Market:
            def history(self, **kwargs):
                return None

        market = _Market()

    eng = PortfolioEngine(data_access=_HistDAO())
    positions = pd.DataFrame(
        [{"position_id": 1, "ticker": "EURGBP", "quantity": 1_000_000.0, "average_cost": 0.85, "asset_class": "FX"}]
    )
    hist_series = {
        "EURGBP": 0.86,
        "GBPUSD": 1.30,
        "EURGBP Curncy": 0.86,
        "GBPUSD Curncy": 1.30,
        "ESTR Index": 2.5,
        "SONIA Index": 4.5,
        "USGG3M Index": 4.0,
    }

    def _fake_history(tickers, start, end):
        end_dt = end.date() if hasattr(end, "date") else end
        recorded_ends.append(end_dt)
        assert end_dt == hist_date, f"Expected historical end_date {hist_date}, got {end_dt}"
        cols = {tk: [hist_series[tk]] for tk in tickers if tk in hist_series}
        if not cols:
            return pd.DataFrame()
        return pd.DataFrame(cols, index=[pd.Timestamp(hist_date)])

    monkeypatch.setattr(eng, "get_positions", lambda pid: positions)
    monkeypatch.setattr(eng, "_history", _fake_history)
    monkeypatch.setattr(eng, "_value_position_structurally", lambda *a, **k: None)

    mtm = eng.mark_to_market(1, as_of_date=hist_date).set_index("ticker")
    assert mtm.loc["EURGBP", "market_value"] == pytest.approx(1_000_000.0 * 0.86 * 1.30, rel=1e-6)
    assert mtm.loc["EURGBP", "unrealized_pnl"] == pytest.approx(1_000_000.0 * 0.01 * 1.30, rel=1e-6)

    recorded_ends.clear()
    cross_trade = MultiLegTrade(
        leg_group_id="EURGBP_CROSS_SPOT",
        structure_type=StructureType.OUTRIGHT,
        base_currency="USD",
        entry_date=hist_date,
        legs=[
            TradeLeg(
                leg_id="eurgbp_leg",
                instrument_type=InstrumentType.FX_SPOT,
                symbol="EURGBP",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="GBP",
                contract_terms={"entry_price": 0.85},
            )
        ],
    )
    vr = eng.value_multileg_group(cross_trade, as_of_date=hist_date, market_ctx=None)
    assert vr.status == ValuationStatus.OK
    assert vr.value is not None
    assert vr.value.total_pv_base == pytest.approx(1_000_000.0 * (0.86 - 0.85) * 1.30, rel=1e-6)
    assert recorded_ends and all(d == hist_date for d in recorded_ends)
