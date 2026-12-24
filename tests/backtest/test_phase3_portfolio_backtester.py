from __future__ import annotations

import datetime as dt
import pytest

from src.backtest.portfolio_backtester import PortfolioBacktester
from src.pricing.multileg import InstrumentType, MultiLegTrade, StructureType, TradeLeg


class _EmptyDAO:
    pass


def test_fx_forward_converts_quote_pv_to_usd_at_live_spot_and_discounts():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 3)
    pb = PortfolioBacktester(start, end, data_access=_EmptyDAO())
    prices = {
        "USDJPY Curncy": {dt.date(2026, 6, 1): 150.0, dt.date(2026, 6, 2): 153.0, dt.date(2026, 6, 3): 153.0},
        "USDJPY1M Curncy": {dt.date(2026, 6, 1): 0.0, dt.date(2026, 6, 2): 0.0, dt.date(2026, 6, 3): 0.0},
        "USDJPY3M Curncy": {dt.date(2026, 6, 1): 0.0, dt.date(2026, 6, 2): 0.0, dt.date(2026, 6, 3): 0.0},
    }
    pb.get_historical_price = lambda tk, d: prices[tk][d]
    trade = {
        "spot_ticker": "USDJPY Curncy",
        "p1m_ticker": "USDJPY1M Curncy",
        "p3m_ticker": "USDJPY3M Curncy",
        "entry_date": start,
        "expiry": dt.date(2026, 7, 1),
        "contract_rate": 150.0,
        "notional": 10_000_000.0,
        "direction": "long",
        "funding_rate": 0.01,
    }
    v = pb._value_fx(trade, dt.date(2026, 6, 2))
    # Native JPY PV = 10M * (153 - 150) * DF_jpy; USD PV = native_jpy / 153.0
    assert v["npv_native"] == pytest.approx(v["npv"] * 153.0, rel=1e-6)
    assert 195_000.0 < v["npv"] < 197_000.0  # ~$196,078 discounted, NOT 30,000,000 JPY!


def test_fx_forward_spread_discounts_converts_usd_and_applies_direction_to_financing():
    pb = PortfolioBacktester(dt.date(2026, 6, 5), dt.date(2026, 6, 10), data_access=_EmptyDAO())
    pb.data_cache = {
        "USDSGD Curncy": {dt.date(2026, 6, 5): 1.3500, dt.date(2026, 6, 8): 1.3550},
        "USDSGD3M Curncy": {dt.date(2026, 6, 5): -50.0, dt.date(2026, 6, 8): -45.0},
        "USDSGD6M Curncy": {dt.date(2026, 6, 5): -90.0, dt.date(2026, 6, 8): -75.0},
    }
    common = {
        "spot_ticker": "USDSGD Curncy",
        "near_points_ticker": "USDSGD3M Curncy",
        "far_points_ticker": "USDSGD6M Curncy",
        "notional_usd": 50_000_000.0,
        "entry_date": dt.date(2026, 6, 5),
        "pip_scale": 10000.0,
        "quote_rate": 0.03,
        "tn_rate_diff_bps": 20.0,
    }
    pb.add_trade("long_sp", "fx_forward_spread", {**common, "direction": "long"})
    pb.add_trade("short_sp", "fx_forward_spread", {**common, "direction": "short"})
    v_long = pb._value_fx_forward_spread(pb.trades[0], dt.date(2026, 6, 8))
    v_short = pb._value_fx_forward_spread(pb.trades[1], dt.date(2026, 6, 8))

    # Native SGD roll = 50,000 SGD; USD discounted roll ~ 50,000 * df / 1.3550 ~ $36,350
    assert v_long["pnl_curve_roll_native"] == pytest.approx(50_000.0, abs=1e-2)
    assert 35_000.0 < v_long["pnl_curve_roll"] < 37_000.0
    assert v_long["pnl_financing"] == pytest.approx(-v_short["pnl_financing"], rel=1e-9)
    assert v_long["pnl_financing"] != 0.0


def test_sofr_ois_swap_does_not_double_count_accrued_and_pnl_decay_sign_correct():
    start, end = dt.date(2026, 9, 14), dt.date(2026, 10, 15)
    pb = PortfolioBacktester(start, end, data_access=_EmptyDAO())
    curve_prices = {
        "USOSFR1 Curncy": 3.85, "USOSFR2 Curncy": 3.75, "USOSFR3 Curncy": 3.70,
        "USOSFR5 Curncy": 3.78, "USOSFR7 Curncy": 3.88, "USOSFR10 Curncy": 4.02,
        "USOSFR30 Curncy": 4.25, "SOFRRATE Index": 3.86,
    }
    pb.get_historical_price = lambda tk, d: curve_prices.get(tk, 3.80)
    trade = {
        "trade_type": "swap", "currency": "USD", "index": "SOFR", "swap_type": "ois",
        "type": "receiver", "notional": 100_000_000.0, "fixed_rate": 4.0, "tenor": 5.0,
        "entry_date": start, "effective_date": start, "maturity_date": dt.date(2031, 9, 14),
        "s1_ticker": "USOSFR1 Curncy", "s2_ticker": "USOSFR2 Curncy", "s3_ticker": "USOSFR3 Curncy",
        "s5_ticker": "USOSFR5 Curncy", "s7_ticker": "USOSFR7 Curncy", "s10_ticker": "USOSFR10 Curncy",
        "s30_ticker": "USOSFR30 Curncy", "fixing_ticker": "SOFRRATE Index",
    }
    pb.add_trade("sofr_5y", "SWAP", trade)
    pb.run_backtest()
    v = pb._value_swap(pb.trades[0], end)
    # Dirty NPV == swap.NPV(), Clean NPV == Dirty NPV - net_accrued (no double counting!)
    assert v["dirty_npv"] - v["clean_npv"] == pytest.approx(v["net_accrued"], abs=1e-4)
    assert v["npv"] == pytest.approx(v["dirty_npv"], abs=1e-6)
    # Receiver of 4.0% when market is 3.78% earns POSITIVE carry/decay as maturity shortens
    hist = pb.trades[0]["history"]
    assert sum(h["pnl_decay"] for h in hist[1:]) > 0.0


def test_value_option_has_no_sin_mock_and_respects_direction():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 5)
    pb = PortfolioBacktester(start, end, data_access=_EmptyDAO())
    pb.get_historical_price = lambda tk, d: 100.0 if tk == "SPX Index" else None
    t_missing_vol = {
        "spot_ticker": "SPX Index", "entry_date": start, "expiry": dt.date(2026, 7, 1),
        "strike": 100.0, "option_type": "call", "notional": 100.0, "direction": "long",
        "vol_mode": "walk", "rf": 0.04,
    }
    # Missing vol must fail closed (None), NEVER synthesize 0.15 + 0.003 * sin(...)!
    assert pb._value_option(t_missing_vol, dt.date(2026, 6, 2)) is None

    # Explicit vol & rate honors direction cleanly
    v_long = pb._value_option({**t_missing_vol, "vol": 0.20, "direction": "long"}, dt.date(2026, 6, 2))
    v_short = pb._value_option({**t_missing_vol, "vol": 0.20, "direction": "short"}, dt.date(2026, 6, 2))
    assert v_long is not None and v_short is not None
    assert v_long["npv"] > 0.0
    assert v_short["npv"] == pytest.approx(-v_long["npv"], rel=1e-9)

    # Missing rf (when rf_ticker returns None and no explicit rf) must also fail closed
    t_missing_rf = {k: v for k, v in t_missing_vol.items() if k != "rf"}
    t_missing_rf["vol"] = 0.20
    t_missing_rf["rf_ticker"] = "MISSING_RF"
    assert pb._value_option(t_missing_rf, dt.date(2026, 6, 2)) is None


def test_fx_translation_pnl_and_base_converted_reconciliation():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 4)
    pb = PortfolioBacktester(start, end, data_access=_EmptyDAO())
    prices = {
        "USDJPY Curncy": {
            dt.date(2026, 6, 1): 150.0,
            dt.date(2026, 6, 2): 152.0,
            dt.date(2026, 6, 3): 155.0,
            dt.date(2026, 6, 4): 151.0,
        },
        "USDJPY1M Curncy": {d: 0.0 for d in [dt.date(2026, 6, 1), dt.date(2026, 6, 2), dt.date(2026, 6, 3), dt.date(2026, 6, 4)]},
        "USDJPY3M Curncy": {d: 0.0 for d in [dt.date(2026, 6, 1), dt.date(2026, 6, 2), dt.date(2026, 6, 3), dt.date(2026, 6, 4)]},
    }
    pb.get_historical_price = lambda tk, d: prices[tk][d]
    pb.add_trade("jpy_fwd", "FX", {
        "spot_ticker": "USDJPY Curncy",
        "p1m_ticker": "USDJPY1M Curncy",
        "p3m_ticker": "USDJPY3M Curncy",
        "entry_date": start,
        "expiry": dt.date(2026, 7, 15),
        "contract_rate": 148.0,
        "notional": 10_000_000.0,
        "direction": "long",
        "funding_rate": 0.01,
    })
    pb.run_backtest()
    vec = pb.get_pnl_vector(initial_capital=1_000_000.0, reporting_currency="USD")

    assert vec["data_status"].eq("BASE_CONVERTED").all()
    assert vec["native_currency"].eq("JPY").all()
    # Day 2 onward has non-zero native PV on day 1, so moving spot creates non-zero FX translation PnL
    assert vec["daily_fx_conversion_pnl"].iloc[1:].abs().sum() > 0.0
    components = vec[
        [
            "daily_spot_pnl",
            "daily_carry_pnl",
            "daily_curve_pnl",
            "daily_roll_pnl",
            "daily_transaction_cost",
            "daily_fx_conversion_pnl",
            "daily_residual_pnl",
        ]
    ].sum(axis=1)
    assert components.tolist() == pytest.approx(vec["daily_total_pnl"].tolist(), abs=1e-6)


def test_incremental_analysis_normalizes_sharpe_by_capital_base():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 5)
    pb = PortfolioBacktester(start, end, data_access=_EmptyDAO())
    spots = {
        dt.date(2026, 6, 1): 1.1000,
        dt.date(2026, 6, 2): 1.1050,
        dt.date(2026, 6, 3): 1.1020,
        dt.date(2026, 6, 4): 1.1090,
        dt.date(2026, 6, 5): 1.1140,
    }
    pb.get_historical_price = lambda tk, d: spots[d] if tk == "EURUSD Curncy" else 0.0
    pb.add_trade("eur_fwd", "FX", {
        "spot_ticker": "EURUSD Curncy",
        "p1m_ticker": "EUR1M Curncy",
        "p3m_ticker": "EUR3M Curncy",
        "entry_date": start,
        "expiry": dt.date(2026, 7, 15),
        "contract_rate": 1.1000,
        "notional": 1_000_000.0,
        "direction": "long",
        "funding_rate": 0.02,
    })

    res_10m = pb.run_incremental_analysis(initial_capital=10_000_000.0)
    res_1m = pb.run_incremental_analysis(initial_capital=1_000_000.0)
    assert len(res_10m) == 1
    assert res_1m[0]["total_return"] == pytest.approx(10.0 * res_10m[0]["total_return"], rel=1e-9)
    assert res_1m[0]["annualized_vol"] == pytest.approx(10.0 * res_10m[0]["annualized_vol"], rel=1e-9)
    # Sharpe ratio is scale-invariant under fixed capital normalization
    assert res_1m[0]["sharpe_ratio"] == pytest.approx(res_10m[0]["sharpe_ratio"], rel=1e-9)
    # Default capital_base falls back to sum of trade notionals (1_000_000.0)
    res_default = pb.run_incremental_analysis()
    assert res_default[0]["total_return"] == pytest.approx(res_1m[0]["total_return"], rel=1e-9)


def test_add_multileg_trade_and_accounting_ledger_reconciliation():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 4)
    pb = PortfolioBacktester(start, end, data_access=_EmptyDAO())
    trade = MultiLegTrade(
        leg_group_id="EURUSD_STRADDLE",
        structure_type=StructureType.STRADDLE,
        base_currency="USD",
        entry_date=start,
        legs=[
            TradeLeg(
                leg_id="call_leg",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={
                    "strike": 1.10,
                    "expiry_date": dt.date(2026, 9, 1),
                    "option_type": "call",
                },
            ),
            TradeLeg(
                leg_id="put_leg",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={
                    "strike": 1.10,
                    "expiry_date": dt.date(2026, 9, 1),
                    "option_type": "put",
                },
            ),
        ],
    )
    spot_map = {
        dt.date(2026, 6, 1): 1.1000,
        dt.date(2026, 6, 2): 1.1120,
        dt.date(2026, 6, 3): 1.0950,
        dt.date(2026, 6, 4): 1.1080,
    }
    for d, spot in spot_map.items():
        pb.set_market_context(d, {
            "fx_spots": {"EURUSD": spot},
            "rates": {"EUR": 0.025, "USD": 0.045},
            "fx_vols": {"EURUSD": 0.08},
        })

    pb.add_multileg_trade(trade)
    pb.run_backtest()

    ledger = pb.ledgers["EURUSD_STRADDLE"]
    recon = ledger.reconcile()
    assert recon["all_reconciled"] is True
    assert recon["max_abs_residual"] <= 1e-6

    vec = pb.get_pnl_vector(initial_capital=1_000_000.0, reporting_currency="USD")
    assert len(vec) == 4
    assert vec["daily_total_pnl"].sum() == pytest.approx(vec["cumulative_total_pnl"].iloc[-1], abs=1e-6)
    components = vec[
        [
            "daily_spot_pnl",
            "daily_carry_pnl",
            "daily_curve_pnl",
            "daily_roll_pnl",
            "daily_transaction_cost",
            "daily_fx_conversion_pnl",
            "daily_residual_pnl",
        ]
    ].sum(axis=1)
    assert components.tolist() == pytest.approx(vec["daily_total_pnl"].tolist(), abs=1e-6)


def test_seasoned_ois_swap_uses_full_historical_fixing_schedule():
    effective = dt.date(2026, 9, 1)
    start = dt.date(2026, 9, 14)
    end = dt.date(2026, 9, 16)
    pb_low = PortfolioBacktester(start, end, data_access=_EmptyDAO())
    pb_high = PortfolioBacktester(start, end, data_access=_EmptyDAO())

    curve_prices = {
        "USOSFR1 Curncy": 3.85, "USOSFR2 Curncy": 3.75, "USOSFR3 Curncy": 3.70,
        "USOSFR5 Curncy": 3.78, "USOSFR7 Curncy": 3.88, "USOSFR10 Curncy": 4.02,
        "USOSFR30 Curncy": 4.25,
    }
    # Same current fixing on 2026-09-16 (3.86%), different historical fixings on 2026-09-01..2026-09-15
    pb_low.get_historical_price = lambda tk, d: (2.00 if d < end else 3.86) if tk == "SOFRRATE Index" else curve_prices.get(tk)
    pb_high.get_historical_price = lambda tk, d: (5.50 if d < end else 3.86) if tk == "SOFRRATE Index" else curve_prices.get(tk)

    trade = {
        "trade_type": "swap", "currency": "USD", "index": "SOFR", "swap_type": "ois",
        "type": "receiver", "notional": 100_000_000.0, "fixed_rate": 4.0, "tenor": 5.0,
        "entry_date": start, "effective_date": effective, "maturity_date": dt.date(2031, 9, 1),
        "s1_ticker": "USOSFR1 Curncy", "s2_ticker": "USOSFR2 Curncy", "s3_ticker": "USOSFR3 Curncy",
        "s5_ticker": "USOSFR5 Curncy", "s7_ticker": "USOSFR7 Curncy", "s10_ticker": "USOSFR10 Curncy",
        "s30_ticker": "USOSFR30 Curncy", "fixing_ticker": "SOFRRATE Index",
    }
    v_low = pb_low._value_swap(dict(trade), end)
    v_high = pb_high._value_swap(dict(trade), end)
    # Receiver pays floating SOFR: lower historical SOFR fixings yield strictly higher NPV!
    assert v_low["npv"] > v_high["npv"] + 10_000.0


def test_option_entry_tc_conserved_across_multiday_backtest():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 5)
    pb = PortfolioBacktester(start, end, data_access=_EmptyDAO())
    spots = {
        dt.date(2026, 6, 1): 100.0,
        dt.date(2026, 6, 2): 102.0,
        dt.date(2026, 6, 3): 101.0,
        dt.date(2026, 6, 4): 104.0,
        dt.date(2026, 6, 5): 103.5,
    }
    pb.get_historical_price = lambda tk, d: spots[d] if tk == "SPX Index" else None
    pb.add_trade("opt_tc", "Option", {
        "spot_ticker": "SPX Index",
        "entry_date": start,
        "expiry": dt.date(2026, 7, 15),
        "strike": 100.0,
        "option_type": "call",
        "multiplier": 100.0,
        "direction": "long",
        "vol": 0.20,
        "rf": 0.04,
        "slippage_bps": 50.0,
        "bid_ask_spread_bps": 20.0,
    })
    pb.run_backtest()

    hist = pb.trades[0]["history"]
    entry_tc = hist[0]["transaction_cost"]
    assert entry_tc > 0.0
    assert hist[0]["daily_pnl"] == pytest.approx(-entry_tc, abs=1e-9)
    assert hist[0]["pnl_tc"] == pytest.approx(-entry_tc, abs=1e-9)
    assert sum(h["daily_pnl"] for h in hist) == pytest.approx(
        (hist[-1]["npv"] - hist[0]["npv"]) - entry_tc, abs=1e-9
    )


def test_resolve_fx_discount_factor_restricts_usso3z_fallback_to_usd(monkeypatch):
    import src.backtest.portfolio_backtester as pb_mod

    d = dt.date(2026, 6, 1)
    expiry = dt.date(2026, 7, 1)
    pb = PortfolioBacktester(d, expiry, data_access=_EmptyDAO())
    pb.data_cache = {"USSO3Z Curncy": {d: 4.50}}
    monkeypatch.setattr(
        pb_mod,
        "get_discount_factor",
        lambda *a, **k: (_ for _ in ()).throw(LookupError("no curve in DB")),
    )

    # Non-USD quote currencies must fail closed (None), never borrow USSO3Z Curncy
    assert pb._resolve_fx_discount_factor({}, "JPY", d, expiry, 30) is None
    assert pb._resolve_fx_discount_factor({}, "CNH", d, expiry, 30) is None
    # USD quote currency may still fall back to USSO3Z Curncy
    df_usd = pb._resolve_fx_discount_factor({}, "USD", d, expiry, 30)
    assert df_usd is not None and 0.99 < df_usd < 1.0


def test_fx_forward_spread_preserves_zero_par_entry_points():
    entry_d = dt.date(2026, 6, 1)
    val_d = dt.date(2026, 6, 4)
    pb = PortfolioBacktester(entry_d, val_d, data_access=_EmptyDAO())
    pb.data_cache = {
        "USDSGD Curncy": {entry_d: 1.35, val_d: 1.35},
        "USDSGD3M Curncy": {entry_d: 0.0, val_d: 10.0},
        "USDSGD6M Curncy": {entry_d: 0.0, val_d: 30.0},
    }
    pb.add_trade("zero_entry_sp", "fx_forward_spread", {
        "spot_ticker": "USDSGD Curncy",
        "near_points_ticker": "USDSGD3M Curncy",
        "far_points_ticker": "USDSGD6M Curncy",
        "notional_usd": 10_000_000.0,
        "entry_date": entry_d,
        "pip_scale": 10000.0,
        "quote_rate": 0.03,
        "direction": "long",
    })
    res = pb._value_fx_forward_spread(pb.trades[0], val_d)
    assert res is not None
    # Spread moved from (0 - 0) = 0 pts to (30 - 10) = 20 pts -> +$20,000 native SGD roll gain
    assert res["pnl_curve_roll_native"] == pytest.approx(20_000.0, abs=1e-9)
