# -*- coding: utf-8 -*-
"""Unit tests for Interest Rate Options (Black-76 IR future option & Bachelier Swaption)."""

from __future__ import annotations

import math

import pytest
import QuantLib as ql
from scipy.stats import norm

from src.pricing.swaption_pricer import SwaptionPricer


def _black76_option_price(forward: float, strike: float, vol: float, tau: float, df: float, is_call: bool) -> float:
    """Closed-form Black-76 formula for options on interest rate futures."""
    std = vol * math.sqrt(tau)
    d1 = (math.log(forward / strike) + 0.5 * std * std) / std
    d2 = d1 - std
    if is_call:
        return df * (forward * norm.cdf(d1) - strike * norm.cdf(d2))
    return df * (strike * norm.cdf(-d2) - forward * norm.cdf(-d1))


def test_interest_rate_future_option_pricing():
    """Verify Black-76 IR future option pricing: QuantLib parity, put-call parity, and vol monotonicity."""
    forward = 95.50  # e.g., SOFR 3M future implying 4.50% rate
    strike = 95.25
    tau = 0.5
    r = 0.045
    vol_low, vol_high = 0.012, 0.025
    df = math.exp(-r * tau)

    call_payoff = ql.PlainVanillaPayoff(ql.Option.Call, strike)
    put_payoff = ql.PlainVanillaPayoff(ql.Option.Put, strike)
    call_calc = ql.BlackCalculator(call_payoff, forward, vol_low * math.sqrt(tau), df)
    put_calc = ql.BlackCalculator(put_payoff, forward, vol_low * math.sqrt(tau), df)

    ref_call = _black76_option_price(forward, strike, vol_low, tau, df, is_call=True)
    ref_put = _black76_option_price(forward, strike, vol_low, tau, df, is_call=False)

    assert call_calc.value() == pytest.approx(ref_call, rel=1e-10)
    assert put_calc.value() == pytest.approx(ref_put, rel=1e-10)

    # Exact put-call parity: C - P == df * (F - K)
    assert (call_calc.value() - put_calc.value()) == pytest.approx(df * (forward - strike), abs=1e-10)

    # Intrinsic lower bound & strict volatility monotonicity
    assert call_calc.value() > df * max(forward - strike, 0.0)
    call_high = ql.BlackCalculator(call_payoff, forward, vol_high * math.sqrt(tau), df)
    assert call_high.value() > call_calc.value()
    assert call_calc.vega(tau) > 0.0


def test_swaption_pricing_valuation_result():
    """Verify SwaptionPricer conforms to ValuationResult contract, Bachelier parity, and 1bp vega."""
    pricer = SwaptionPricer()

    notional = 10_000_000.0
    fwd = 0.045
    strike = 0.040
    expiry = 1.0
    tenor = 5.0
    vol_bps = 85.0

    payer_res = pricer.price_swaption(
        notional=notional, strike=strike, fwd_rate=fwd,
        expiry_years=expiry, tenor_years=tenor, payer=True, vol_bps=vol_bps,
    )
    rec_res = pricer.price_swaption(
        notional=notional, strike=strike, fwd_rate=fwd,
        expiry_years=expiry, tenor_years=tenor, payer=False, vol_bps=vol_bps,
    )

    assert payer_res["status"] == "OK"
    assert rec_res["status"] == "OK"
    assert payer_res["premium"] > rec_res["premium"] > 0.0

    # Discounted forward swap annuity must be strictly less than undiscounted tenor_years
    implied_annuity = (payer_res["premium"] - rec_res["premium"]) / (notional * (fwd - strike))
    assert 3.5 < implied_annuity < tenor

    # Finite-difference 1bp vega parity
    up = pricer.price_swaption(notional, strike, fwd, expiry, tenor, payer=True, vol_bps=vol_bps + 0.5)
    dn = pricer.price_swaption(notional, strike, fwd, expiry, tenor, payer=True, vol_bps=vol_bps - 0.5)
    assert payer_res["vega"] == pytest.approx(up["premium"] - dn["premium"], rel=0.02)

    # Default vol grid lookup when vol_bps=None returns OK with positive vol & premium
    auto_res = pricer.price_swaption(
        notional=notional, strike=0.03, fwd_rate=0.03,
        expiry_years=1.0, tenor_years=5.0, payer=True, vol_bps=None,
    )
    assert auto_res["status"] == "OK"
    assert auto_res["vol_bps"] > 0.0 and auto_res["premium"] > 0.0
