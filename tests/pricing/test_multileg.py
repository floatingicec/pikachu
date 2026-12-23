from __future__ import annotations

import datetime as dt
import math

import pandas as pd
import pytest

from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.multileg import (
    InstrumentType,
    MultiLegTrade,
    StructureType,
    TradeLeg,
    WeightRule,
    resolve_fx_rate_to_base,
    solve_neutral_leg_weights,
    value_multileg_trade,
)
from src.pricing.ql_opt import ql_opt
from src.pricing.valuation_result import ValuationStatus


def test_multileg_rates_fly_dv01_neutral_weights_and_valuation():
    as_of = dt.date(2026, 6, 15)
    market_ctx = {
        "fx_rates": {"USD": 1.0},
        "swap_par_curves": {
            "USD": {"2Y": 0.039, "5Y": 0.041, "10Y": 0.044},
        },
    }
    fly = MultiLegTrade(
        leg_group_id="usd_2s5s10s_fly",
        structure_type=StructureType.RATES_FLY,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="wing_2y",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="USD_2Y",
                direction=-1.0,
                notional=10_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={"maturity_years": 2, "fixed_rate": 0.039, "currency": "USD"},
                weight_rule=WeightRule.DV01_NEUTRAL,
            ),
            TradeLeg(
                leg_id="belly_5y",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="USD_5Y",
                direction=1.0,
                notional=20_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={"maturity_years": 5, "fixed_rate": 0.041, "currency": "USD", "is_anchor": True},
                weight_rule=WeightRule.FIXED,
            ),
            TradeLeg(
                leg_id="wing_10y",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="USD_10Y",
                direction=-1.0,
                notional=10_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={"maturity_years": 10, "fixed_rate": 0.044, "currency": "USD"},
                weight_rule=WeightRule.DV01_NEUTRAL,
            ),
        ],
    )
    weighted = solve_neutral_leg_weights(fly, as_of, market_ctx)
    vr = value_multileg_trade(weighted, as_of, market_ctx)
    assert vr.is_valid()
    assert abs(vr.greeks["dv01"]) < 25.0  # DV01-neutral across 2Y/5Y/10Y
    # 2Y notional must be much larger than 10Y notional to match half of 5Y belly DV01
    n_2y = weighted.legs[0].notional
    n_10y = weighted.legs[2].notional
    assert n_2y > n_10y * 3.0


def test_multileg_fx_straddle_and_cross_currency_base_conversion():
    as_of = dt.date(2026, 6, 15)
    market_ctx = {
        "fx_spots": {"USDJPY": 150.0},
        "fx_rates": {"USD": 1.0, "JPY": 1.0 / 150.0},
        "rates": {"USD": 0.05, "JPY": 0.005},
        "fx_vols": {"USDJPY": {"atm": 0.10, "rr25": -0.01, "bf25": 0.004}},
    }
    straddle = MultiLegTrade(
        leg_group_id="usdjpy_straddle",
        structure_type=StructureType.STRADDLE,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="call_leg",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="USDJPY",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="USD",
                quote_currency="JPY",
                contract_terms={"strike": 150.0, "tau": 30.0 / 365.0, "option_type": "call"},
            ),
            TradeLeg(
                leg_id="put_leg",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="USDJPY",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="USD",
                quote_currency="JPY",
                contract_terms={"strike": 150.0, "tau": 30.0 / 365.0, "option_type": "put"},
            ),
        ],
    )
    vr = value_multileg_trade(straddle, as_of, market_ctx)
    assert vr.is_valid()
    assert vr.currency == "USD"
    assert vr.present_value > 0.0
    assert vr.value.total_pv_base == pytest.approx(vr.present_value, rel=1e-12)
    # Sum of leg base PVs equals total PV identically
    assert sum(lv.present_value_base for lv in vr.value.leg_valuations) == pytest.approx(
        vr.present_value, rel=1e-12
    )


def test_multileg_fails_closed_when_fx_conversion_rate_missing():
    as_of = dt.date(2026, 6, 15)
    trade = MultiLegTrade(
        leg_group_id="missing_fx",
        structure_type=StructureType.OUTRIGHT,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="hkd_swap",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="HKD_5Y",
                direction=1.0,
                notional=10_000_000.0,
                notional_currency="HKD",
                quote_currency="HKD",
                contract_terms={"maturity_years": 5, "fixed_rate": 0.035, "currency": "HKD"},
            )
        ],
    )
    vr = value_multileg_trade(
        trade, as_of, {"swap_par_curves": {"HKD": {"5Y": 0.038}}}
    )
    assert vr.status == ValuationStatus.UNAVAILABLE
    assert "HKD" in vr.message


def test_resolve_fx_rate_to_base_direct_inverse_and_missing():
    ctx = {"fx_spots": {"USDJPY": 150.0, "EURUSD": 1.10}, "fx_rates": {"USD": 1.0, "SGD": 1.0 / 1.35}}
    assert resolve_fx_rate_to_base("USD", "USD", {}) == pytest.approx(1.0)
    assert resolve_fx_rate_to_base("JPY", "USD", ctx) == pytest.approx(1.0 / 150.0)
    assert resolve_fx_rate_to_base("EUR", "USD", ctx) == pytest.approx(1.10)
    assert resolve_fx_rate_to_base("SGD", "USD", ctx) == pytest.approx(1.0 / 1.35)
    assert resolve_fx_rate_to_base("JPY", "EUR", ctx) == pytest.approx((1.0 / 150.0) / 1.10)
    assert resolve_fx_rate_to_base("THB", "USD", ctx) is None


def test_multileg_fx_forward_and_fx_swap_base_conversion():
    as_of = dt.date(2026, 6, 15)
    spot = 150.0
    r_usd, r_jpy = 0.05, 0.005
    market_ctx = {
        "fx_spots": {"USDJPY": spot},
        "rates": {"USD": r_usd, "JPY": r_jpy},
    }
    fair_3m = FXForwardPricer.cip_theoretical_forward(spot, r_usd, r_jpy, 90.0 / 365.0, pair="USDJPY", days=90)
    fair_6m = FXForwardPricer.cip_theoretical_forward(spot, r_usd, r_jpy, 180.0 / 365.0, pair="USDJPY", days=180)

    fwd_trade = MultiLegTrade(
        leg_group_id="usdjpy_fwd",
        structure_type=StructureType.OUTRIGHT,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="fwd_6m",
                instrument_type=InstrumentType.FX_FORWARD,
                symbol="USDJPY",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="USD",
                quote_currency="JPY",
                contract_terms={"strike_outright": fair_6m - 1.5, "tenor_years": 180.0 / 365.0, "days": 180},
            )
        ],
    )
    vr_fwd = value_multileg_trade(fwd_trade, as_of, market_ctx)
    assert vr_fwd.is_valid()
    df_jpy = 1.0 / (1.0 + r_jpy * (180.0 / 360.0))
    expected_usd = 1_000_000.0 * 1.5 * df_jpy / spot
    assert vr_fwd.present_value == pytest.approx(expected_usd, rel=1e-9)

    swap_trade = MultiLegTrade(
        leg_group_id="usdjpy_swap_3m6m",
        structure_type=StructureType.FX_FWD_SPREAD,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="fx_swap_3m6m",
                instrument_type=InstrumentType.FX_SWAP,
                symbol="USDJPY",
                direction=1.0,
                notional=2_000_000.0,
                notional_currency="USD",
                quote_currency="JPY",
                contract_terms={
                    "near_outright": fair_3m,
                    "near_tenor_years": 90.0 / 365.0,
                    "near_days": 90,
                    "far_outright": fair_6m - 0.5,
                    "far_tenor_years": 180.0 / 365.0,
                    "far_days": 180,
                },
            )
        ],
    )
    vr_swap = value_multileg_trade(swap_trade, as_of, market_ctx)
    assert vr_swap.is_valid()
    assert vr_swap.present_value == pytest.approx(2_000_000.0 * 0.5 * df_jpy / spot, rel=1e-9)


def test_multileg_fx_dnt_with_bgk_and_vanna_volga():
    as_of = dt.date(2026, 6, 15)
    market_ctx = {
        "fx_spots": {"EURUSD": 1.10},
        "rates": {"EUR": 0.03, "USD": 0.04},
        "fx_vols": {"EURUSD": {"atm": 0.08, "rr25": -0.015, "bf25": 0.008}},
    }
    trade = MultiLegTrade(
        leg_group_id="eurusd_dnt",
        structure_type=StructureType.OUTRIGHT,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="dnt_leg",
                instrument_type=InstrumentType.FX_DNT,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={
                    "lower_barrier": 1.07,
                    "upper_barrier": 1.13,
                    "tau": 30.0 / 365.0,
                    "monitoring_dt_years": 1.0 / 252.0,
                },
            )
        ],
    )
    vr = value_multileg_trade(trade, as_of, market_ctx)
    ref = ql_opt.price_dnt_result(
        spot=1.10,
        lower_barrier=1.07,
        upper_barrier=1.13,
        rd=0.04,
        rf=0.03,
        vol=0.08,
        tau=30.0 / 365.0,
        notional=1_000_000.0,
        as_of_date=as_of,
        rr25=-0.015,
        bf25=0.008,
        monitoring_dt_years=1.0 / 252.0,
        currency="USD",
        base_currency="USD",
        fx_rate_to_base=1.0,
    )
    assert vr.is_valid()
    assert vr.present_value == pytest.approx(ref.present_value_base, rel=1e-12)
    assert vr.greeks["vega"] == pytest.approx(ref.greeks["vega"] * 1_000_000.0, rel=1e-12)


def test_multileg_fx_spot_future_equity_mtm_and_missing_entry_fails_closed():
    as_of = dt.date(2026, 6, 15)
    market_ctx = {
        "fx_spots": {"EURUSD": 1.10, "USDJPY": 150.0},
        "fx_rates": {"USD": 1.0, "EUR": 1.10, "JPY": 1.0 / 150.0, "HKD": 1.0 / 7.8},
        "prices": {"NK1": 39_500.0, "0700.HK": 400.0},
    }
    basket = MultiLegTrade(
        leg_group_id="macro_basket",
        structure_type=StructureType.CUSTOM_BASKET,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="eur_spot",
                instrument_type=InstrumentType.FX_SPOT,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"entry_price": 1.08},
            ),
            TradeLeg(
                leg_id="nikkei_fut",
                instrument_type=InstrumentType.FUTURE,
                symbol="NK1",
                direction=-1.0,
                notional=10.0,
                notional_currency="JPY",
                quote_currency="JPY",
                contract_terms={"entry_price": 39_000.0, "multiplier": 500.0},
            ),
            TradeLeg(
                leg_id="tencent_eq",
                instrument_type=InstrumentType.EQUITY,
                symbol="0700.HK",
                direction=1.0,
                notional=1_000.0,
                notional_currency="HKD",
                quote_currency="HKD",
                contract_terms={"entry_price": 380.0, "multiplier": 1.0},
            ),
        ],
    )
    vr = value_multileg_trade(basket, as_of, market_ctx)
    assert vr.is_valid()
    exp_eur = (1.10 - 1.08) * 1_000_000.0
    exp_nk = (39_500.0 - 39_000.0) * (-1.0) * 10.0 * 500.0 / 150.0
    exp_eq = (400.0 - 380.0) * 1_000.0 / 7.8
    assert vr.present_value == pytest.approx(exp_eur + exp_nk + exp_eq, rel=1e-12)

    missing_entry = MultiLegTrade(
        leg_group_id="missing_entry",
        structure_type=StructureType.OUTRIGHT,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="eq_no_entry",
                instrument_type=InstrumentType.EQUITY,
                symbol="0700.HK",
                direction=1.0,
                notional=100.0,
                notional_currency="HKD",
                quote_currency="HKD",
                contract_terms={},
            )
        ],
    )
    vr_fail = value_multileg_trade(missing_entry, as_of, market_ctx)
    assert vr_fail.status == ValuationStatus.UNAVAILABLE


def test_multileg_delta_neutral_and_vega_neutral_solvers():
    as_of = dt.date(2026, 6, 15)
    market_ctx = {
        "fx_spots": {"EURUSD": 1.10},
        "rates": {"EUR": 0.03, "USD": 0.045},
        "fx_vols": {"EURUSD": {"atm": 0.09, "rr25": -0.01, "bf25": 0.004}},
    }
    # 1) DELTA_NEUTRAL: long 1M EURUSD call + delta-hedge FX_SPOT leg
    dn_trade = MultiLegTrade(
        leg_group_id="eurusd_delta_hedged",
        structure_type=StructureType.CUSTOM_BASKET,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="call_opt",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"strike": 1.11, "tau": 60.0 / 365.0, "option_type": "call", "is_anchor": True},
                weight_rule=WeightRule.FIXED,
            ),
            TradeLeg(
                leg_id="spot_hedge",
                instrument_type=InstrumentType.FX_SPOT,
                symbol="EURUSD",
                direction=-1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"entry_price": 1.10},
                weight_rule=WeightRule.DELTA_NEUTRAL,
            ),
        ],
    )
    dn_weighted = solve_neutral_leg_weights(dn_trade, as_of, market_ctx)
    vr_dn = value_multileg_trade(dn_weighted, as_of, market_ctx)
    assert vr_dn.is_valid()
    assert abs(vr_dn.greeks["delta"]) < 1e-6
    assert 0.0 < dn_weighted.legs[1].notional < 1_000_000.0

    # 2) VEGA_NEUTRAL: swaption calendar / curve vega spread
    swaption_cube = pd.DataFrame(
        [
            {"Expiry": "1Y", "Tenor": "5Y", "NormalVol_bps": 80.0, "RR_25_bps": -5.0, "BF_25_bps": 4.0},
            {"Expiry": "2Y", "Tenor": "5Y", "NormalVol_bps": 84.0, "RR_25_bps": -5.0, "BF_25_bps": 4.0},
            {"Expiry": "1Y", "Tenor": "10Y", "NormalVol_bps": 78.0, "RR_25_bps": -4.0, "BF_25_bps": 3.0},
            {"Expiry": "2Y", "Tenor": "10Y", "NormalVol_bps": 82.0, "RR_25_bps": -4.0, "BF_25_bps": 3.0},
        ]
    )
    swp_ctx = {"fx_rates": {"USD": 1.0}, "swaption_vol_cube": swaption_cube}
    vn_trade = MultiLegTrade(
        leg_group_id="usd_swaption_vega_spread",
        structure_type=StructureType.CUSTOM_BASKET,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="swp_1y5y",
                instrument_type=InstrumentType.SWAPTION,
                symbol="USD_1Y5Y",
                direction=1.0,
                notional=10_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={
                    "strike": 0.04,
                    "fwd_rate": 0.04,
                    "expiry_years": 1.0,
                    "tenor_years": 5.0,
                    "payer": True,
                    "is_anchor": True,
                },
                weight_rule=WeightRule.FIXED,
            ),
            TradeLeg(
                leg_id="swp_2y10y",
                instrument_type=InstrumentType.SWAPTION,
                symbol="USD_2Y10Y",
                direction=-1.0,
                notional=10_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={
                    "strike": 0.042,
                    "fwd_rate": 0.042,
                    "expiry_years": 2.0,
                    "tenor_years": 10.0,
                    "payer": True,
                },
                weight_rule=WeightRule.VEGA_NEUTRAL,
            ),
        ],
    )
    vn_weighted = solve_neutral_leg_weights(vn_trade, as_of, swp_ctx)
    vr_vn = value_multileg_trade(vn_weighted, as_of, swp_ctx)
    assert vr_vn.is_valid()
    assert abs(vr_vn.greeks["vega"]) < 1e-6
    assert not math.isclose(vn_weighted.legs[1].notional, 10_000_000.0)


def test_multileg_xccy_spread_dv01_neutral_base_conversion():
    as_of = dt.date(2026, 6, 15)
    market_ctx = {
        "fx_spots": {"EURUSD": 1.10},
        "fx_rates": {"USD": 1.0, "EUR": 1.10},
        "swap_par_curves": {
            "USD": {"5Y": 0.042},
            "EUR": {"5Y": 0.030},
        },
    }
    xccy = MultiLegTrade(
        leg_group_id="usd_eur_5y_spread",
        structure_type=StructureType.XCCY_SPREAD,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="usd_5y",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="USD_5Y",
                direction=1.0,
                notional=10_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={"maturity_years": 5, "fixed_rate": 0.040, "currency": "USD", "is_anchor": True},
                weight_rule=WeightRule.FIXED,
            ),
            TradeLeg(
                leg_id="eur_5y",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="EUR_5Y",
                direction=-1.0,
                notional=10_000_000.0,
                notional_currency="EUR",
                quote_currency="EUR",
                contract_terms={"maturity_years": 5, "fixed_rate": 0.031, "currency": "EUR"},
                weight_rule=WeightRule.DV01_NEUTRAL,
            ),
        ],
    )
    weighted = solve_neutral_leg_weights(xccy, as_of, market_ctx)
    vr = value_multileg_trade(weighted, as_of, market_ctx)
    assert vr.is_valid()
    assert abs(vr.greeks["dv01"]) < 1e-4
    # EUR leg PV converted to USD at 1.10
    eur_lv = vr.value.leg_valuations[1]
    assert eur_lv.native_currency == "EUR"
    assert eur_lv.fx_rate_to_base == pytest.approx(1.10)
    assert eur_lv.present_value_base == pytest.approx(eur_lv.present_value_native * 1.10, rel=1e-12)


def test_multileg_inputs_hash_sensitivity_and_partial_leg_failure():
    as_of = dt.date(2026, 6, 15)
    ctx_a = {
        "fx_spots": {"USDJPY": 150.0},
        "fx_rates": {"USD": 1.0, "JPY": 1.0 / 150.0},
        "rates": {"USD": 0.05, "JPY": 0.005},
        "fx_vols": {"USDJPY": 0.10},
        "swap_par_curves": {"USD": {"5Y": 0.041}},
    }
    ctx_b = {**ctx_a, "fx_spots": {"USDJPY": 152.0}, "fx_rates": {"USD": 1.0, "JPY": 1.0 / 152.0}}
    trade = MultiLegTrade(
        leg_group_id="hash_check",
        structure_type=StructureType.CUSTOM_BASKET,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="usd_5y",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="USD_5Y",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={"maturity_years": 5, "fixed_rate": 0.040, "currency": "USD"},
            ),
            TradeLeg(
                leg_id="jpy_opt",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="USDJPY",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="USD",
                quote_currency="JPY",
                contract_terms={"strike": 150.0, "tau": 30.0 / 365.0, "option_type": "call"},
            ),
        ],
    )
    vr_a = value_multileg_trade(trade, as_of, ctx_a)
    vr_b = value_multileg_trade(trade, as_of, ctx_b)
    assert vr_a.is_valid() and vr_b.is_valid()
    assert vr_a.inputs_hash != vr_b.inputs_hash

    # Missing curve for USD on leg 1 must fail closed for the entire MultiLegTrade
    ctx_missing_curve = {**ctx_a, "swap_par_curves": {}}
    vr_fail = value_multileg_trade(trade, as_of, ctx_missing_curve)
    assert vr_fail.status == ValuationStatus.UNAVAILABLE
    assert "usd_5y" in vr_fail.message

    # Missing fx_vols on leg 2 must also fail closed for the entire MultiLegTrade
    ctx_missing_vol = {**ctx_a, "fx_vols": {}}
    vr_fail_vol = value_multileg_trade(trade, as_of, ctx_missing_vol)
    assert vr_fail_vol.status == ValuationStatus.UNAVAILABLE
    assert "jpy_opt" in vr_fail_vol.message


def test_multileg_multi_rule_vega_then_delta_neutral_and_mixed_ir_swap():
    as_of = dt.date(2026, 6, 15)
    market_ctx = {
        "fx_spots": {"EURUSD": 1.10},
        "fx_rates": {"USD": 1.0, "EUR": 1.10},
        "rates": {"EUR": 0.03, "USD": 0.045},
        "fx_vols": {"EURUSD": {"atm": 0.09, "rr25": -0.01, "bf25": 0.004}},
        "swap_par_curves": {"USD": {"5Y": 0.042}},
    }
    # 1) Combined FIXED option + VEGA_NEUTRAL option + DELTA_NEUTRAL spot hedge
    combo = MultiLegTrade(
        leg_group_id="eurusd_vega_delta_neutral",
        structure_type=StructureType.CUSTOM_BASKET,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="short_date_call",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"strike": 1.11, "tau": 30.0 / 365.0, "option_type": "call", "is_anchor": True},
                weight_rule=WeightRule.FIXED,
            ),
            TradeLeg(
                leg_id="long_date_put",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=-1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"strike": 1.09, "tau": 90.0 / 365.0, "option_type": "put"},
                weight_rule=WeightRule.VEGA_NEUTRAL,
            ),
            TradeLeg(
                leg_id="spot_hedge",
                instrument_type=InstrumentType.FX_SPOT,
                symbol="EURUSD",
                direction=-1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"entry_price": 1.10},
                weight_rule=WeightRule.DELTA_NEUTRAL,
            ),
        ],
    )
    weighted = solve_neutral_leg_weights(combo, as_of, market_ctx)
    vr = value_multileg_trade(weighted, as_of, market_ctx)
    assert vr.is_valid()
    assert abs(vr.greeks["vega"]) < 1e-6
    assert abs(vr.greeks["delta"]) < 1e-6

    # 2) Mixed FIXED IR_SWAP + FIXED FX_OPTION + DELTA_NEUTRAL FX_SPOT
    mixed = MultiLegTrade(
        leg_group_id="mixed_swap_fx_delta",
        structure_type=StructureType.CUSTOM_BASKET,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="usd_swap",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="USD_5Y",
                direction=1.0,
                notional=10_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={"maturity_years": 5, "fixed_rate": 0.040, "currency": "USD", "is_anchor": True},
                weight_rule=WeightRule.FIXED,
            ),
            TradeLeg(
                leg_id="eur_call",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"strike": 1.10, "tau": 60.0 / 365.0, "option_type": "call"},
                weight_rule=WeightRule.FIXED,
            ),
            TradeLeg(
                leg_id="eur_spot_hedge",
                instrument_type=InstrumentType.FX_SPOT,
                symbol="EURUSD",
                direction=-1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"entry_price": 1.10},
                weight_rule=WeightRule.DELTA_NEUTRAL,
            ),
        ],
    )
    mixed_w = solve_neutral_leg_weights(mixed, as_of, market_ctx)
    vr_mixed = value_multileg_trade(mixed_w, as_of, market_ctx)
    assert vr_mixed.is_valid()
    assert abs(vr_mixed.greeks["delta"]) < 1e-6


def test_multileg_fx_dnt_usdjpy_notional_conversion_and_unit_consistency():
    as_of = dt.date(2026, 6, 15)
    spot = 150.0
    market_ctx = {
        "fx_spots": {"USDJPY": spot},
        "fx_rates": {"USD": 1.0, "JPY": 1.0 / spot},
        "rates": {"USD": 0.05, "JPY": 0.005},
        "fx_vols": {"USDJPY": {"atm": 0.10}},
    }
    dnt = MultiLegTrade(
        leg_group_id="usdjpy_dnt_usd_notional",
        structure_type=StructureType.OUTRIGHT,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="dnt_usdjpy",
                instrument_type=InstrumentType.FX_DNT,
                symbol="USDJPY",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="USD",
                quote_currency="JPY",
                contract_terms={
                    "lower_barrier": 144.0,
                    "upper_barrier": 156.0,
                    "tau": 30.0 / 365.0,
                    "payout_currency": "JPY",
                },
            )
        ],
    )
    vr_dnt = value_multileg_trade(dnt, as_of, market_ctx)
    assert vr_dnt.is_valid()
    # Exact USD PV parity: 1M USD notional converted to 150M JPY, valued, and converted back at 1/150
    assert 10_000.0 < vr_dnt.present_value < 1_000_000.0
    ref_unit = ql_opt.price_dnt_option(
        spot=spot, lower_barrier=144.0, upper_barrier=156.0,
        rd=0.005, rf=0.05, vol=0.10, tau=30.0 / 365.0, notional=1.0, as_of_date=as_of,
    )
    assert vr_dnt.present_value == pytest.approx(ref_unit["price"] * 1_000_000.0, rel=1e-9)

    # FX_OPTION vega must be per 1% vol and theta per calendar day (matching FX_DNT FD bumps)
    opt_trade = MultiLegTrade(
        leg_group_id="usdjpy_opt_units",
        structure_type=StructureType.OUTRIGHT,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="opt_1m",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="USDJPY",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="USD",
                quote_currency="JPY",
                contract_terms={"strike": 150.0, "tau": 30.0 / 365.0, "option_type": "call"},
            )
        ],
    )
    vr0 = value_multileg_trade(opt_trade, as_of, market_ctx)
    vr_vup = value_multileg_trade(opt_trade, as_of, {**market_ctx, "fx_vols": {"USDJPY": {"atm": 0.11}}})
    vr_vdn = value_multileg_trade(opt_trade, as_of, {**market_ctx, "fx_vols": {"USDJPY": {"atm": 0.09}}})
    fd_vega_1pct = (vr_vup.present_value - vr_vdn.present_value) / 2.0
    assert vr0.greeks["vega"] == pytest.approx(fd_vega_1pct, rel=1e-3)

    opt_1d_shorter = opt_trade.model_copy(
        update={"legs": [opt_trade.legs[0].model_copy(update={"contract_terms": {"strike": 150.0, "tau": 29.0 / 365.0, "option_type": "call"}})]}
    )
    vr_t1 = value_multileg_trade(opt_1d_shorter, as_of, market_ctx)
    fd_theta_1d = vr_t1.present_value - vr0.present_value
    assert vr0.greeks["theta"] == pytest.approx(fd_theta_1d, rel=0.05)


def test_multileg_cross_family_vega_neutral_rejected_and_failure_metadata_preserved():
    as_of = dt.date(2026, 6, 15)
    swp_cube = pd.DataFrame(
        [{"Expiry": "1Y", "Tenor": "5Y", "NormalVol_bps": 80.0, "RR_25_bps": 0.0, "BF_25_bps": 0.0}]
    )
    ctx = {
        "fx_spots": {"EURUSD": 1.10},
        "fx_rates": {"USD": 1.0, "EUR": 1.10},
        "rates": {"EUR": 0.03, "USD": 0.045},
        "fx_vols": {"EURUSD": {"atm": 0.09}},
        "swaption_vol_cube": swp_cube,
    }
    cross_family = MultiLegTrade(
        leg_group_id="cross_family_vega",
        structure_type=StructureType.CUSTOM_BASKET,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="swp",
                instrument_type=InstrumentType.SWAPTION,
                symbol="USD_1Y5Y",
                direction=1.0,
                notional=10_000_000.0,
                notional_currency="USD",
                quote_currency="USD",
                contract_terms={"strike": 0.04, "fwd_rate": 0.04, "expiry_years": 1.0, "tenor_years": 5.0, "is_anchor": True},
                weight_rule=WeightRule.FIXED,
            ),
            TradeLeg(
                leg_id="fxo",
                instrument_type=InstrumentType.FX_OPTION,
                symbol="EURUSD",
                direction=-1.0,
                notional=1_000_000.0,
                notional_currency="EUR",
                quote_currency="USD",
                contract_terms={"strike": 1.10, "tau": 60.0 / 365.0, "option_type": "call"},
                weight_rule=WeightRule.VEGA_NEUTRAL,
            ),
        ],
    )
    with pytest.raises(ValueError, match="cross-family VEGA_NEUTRAL"):
        solve_neutral_leg_weights(cross_family, as_of, ctx)

    # Failure metadata preservation (currency + non-empty inputs_hash + execution_time_ms)
    fail_trade = MultiLegTrade(
        leg_group_id="fail_meta",
        structure_type=StructureType.OUTRIGHT,
        base_currency="USD",
        entry_date=as_of,
        legs=[
            TradeLeg(
                leg_id="bad_hkd",
                instrument_type=InstrumentType.IR_SWAP,
                symbol="HKD_5Y",
                direction=1.0,
                notional=1_000_000.0,
                notional_currency="HKD",
                quote_currency="HKD",
                contract_terms={"maturity_years": 5, "fixed_rate": 0.035, "currency": "HKD"},
            )
        ],
    )
    vr_fail = value_multileg_trade(fail_trade, as_of, {"swap_par_curves": {"HKD": {"5Y": 0.038}}})
    assert vr_fail.status == ValuationStatus.UNAVAILABLE
    assert vr_fail.currency == "HKD"
    assert len(vr_fail.inputs_hash) == 16
    assert vr_fail.execution_time_ms >= 0.0
