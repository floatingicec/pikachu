"""Canonical atomic MultiLegTrade schema, base-currency pricer, and neutral leg-weight solver."""
from __future__ import annotations

import datetime as dt
from enum import Enum
import math
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, Union

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.backtest.matrix.gk_pricer import gk_price_and_greeks, reprice_fixed_strike_mtm
from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.ql_opt import ql_opt
from src.pricing.swap_pricer import SwapPricer
from src.pricing.swaption_pricer import SwaptionPricer
from src.pricing.valuation_result import (
    ValuationResult,
    ValuationStatus,
    audit_valuation_result,
    compute_inputs_hash,
    make_error_result,
    make_stale_result,
    make_unavailable_result,
)


class InstrumentType(str, Enum):
    """Supported atomic instrument types for multi-leg structures."""

    FX_SPOT = "FX_SPOT"
    FX_FORWARD = "FX_FORWARD"
    FX_SWAP = "FX_SWAP"
    FX_OPTION = "FX_OPTION"
    FX_DNT = "FX_DNT"
    IR_SWAP = "IR_SWAP"
    SWAPTION = "SWAPTION"
    FUTURE = "FUTURE"
    EQUITY = "EQUITY"


class StructureType(str, Enum):
    """Canonical multi-leg strategy structure classifications."""

    OUTRIGHT = "OUTRIGHT"
    FX_FWD_SPREAD = "FX_FWD_SPREAD"
    STRADDLE = "STRADDLE"
    RISK_REVERSAL = "RISK_REVERSAL"
    BUTTERFLY = "BUTTERFLY"
    STEEPENER = "STEEPENER"
    RATES_FLY = "RATES_FLY"
    XCCY_SPREAD = "XCCY_SPREAD"
    CUSTOM_BASKET = "CUSTOM_BASKET"


class WeightRule(str, Enum):
    """Per-leg neutral sizing rules for multi-leg weight calibration."""

    FIXED = "FIXED"
    DV01_NEUTRAL = "DV01_NEUTRAL"
    DELTA_NEUTRAL = "DELTA_NEUTRAL"
    VEGA_NEUTRAL = "VEGA_NEUTRAL"


_NEUTRAL_RULE_ORDER: Tuple[Tuple[WeightRule, str], ...] = (
    (WeightRule.VEGA_NEUTRAL, "vega"),
    (WeightRule.DV01_NEUTRAL, "dv01"),
    (WeightRule.DELTA_NEUTRAL, "delta"),
)


class TradeLeg(BaseModel):
    """Atomic single leg inside a canonical MultiLegTrade."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    leg_id: str
    instrument_type: InstrumentType
    symbol: str
    direction: float = 1.0
    notional: float
    notional_currency: str = "USD"
    quote_currency: str = "USD"
    contract_terms: Dict[str, Any] = Field(default_factory=dict)
    weight_rule: WeightRule = WeightRule.FIXED

    @field_validator("notional_currency", "quote_currency")
    @classmethod
    def _norm_ccy_field(cls, val: str) -> str:
        return str(val or "USD").strip().upper()

    @field_validator("direction")
    @classmethod
    def _validate_direction(cls, val: float) -> float:
        fval = float(val)
        if not math.isfinite(fval) or fval == 0.0:
            raise ValueError(f"direction must be finite and non-zero, got {val!r}")
        return fval

    @field_validator("notional")
    @classmethod
    def _validate_notional(cls, val: float) -> float:
        fval = float(val)
        if not math.isfinite(fval) or fval < 0.0:
            raise ValueError(f"notional must be finite and non-negative, got {val!r}")
        return fval


class MultiLegTrade(BaseModel):
    """Canonical multi-leg trade package priced atomically into base_currency."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    leg_group_id: str
    structure_type: StructureType
    legs: List[TradeLeg]
    base_currency: str = "USD"
    entry_date: dt.date
    roll_policy: Optional[Union[str, Dict[str, Any]]] = None
    hedge_policy: Optional[Union[str, Dict[str, Any]]] = None

    @field_validator("base_currency")
    @classmethod
    def _norm_base_ccy(cls, val: str) -> str:
        return str(val or "USD").strip().upper()

    @field_validator("legs")
    @classmethod
    def _validate_non_empty_legs(cls, val: List[TradeLeg]) -> List[TradeLeg]:
        if not val:
            raise ValueError("MultiLegTrade must contain at least one TradeLeg.")
        return val


class LegValuation(BaseModel):
    """Per-leg valuation in both native and base currencies."""

    leg_id: str
    instrument_type: InstrumentType
    symbol: str
    direction: float
    notional: float
    native_currency: str
    base_currency: str
    fx_rate_to_base: float
    present_value_native: float
    present_value_base: float
    clean_value_base: float = 0.0
    accrued_value_base: float = 0.0
    greeks_native: Dict[str, float] = Field(default_factory=dict)
    greeks_base: Dict[str, float] = Field(default_factory=dict)
    pricing_model: str = ""


class MultiLegValuation(BaseModel):
    """Aggregated multi-leg valuation strictly conserved in base_currency."""

    leg_group_id: str
    structure_type: StructureType
    base_currency: str
    leg_valuations: List[LegValuation]
    total_pv_base: float
    total_clean_value_base: float = 0.0
    total_accrued_value_base: float = 0.0
    greeks_base: Dict[str, float] = Field(default_factory=dict)


def _pos_finite(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return None
    return fval if math.isfinite(fval) and fval > 0.0 else None


def _finite_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return None
    return fval if math.isfinite(fval) else None


def _norm_pair_map(raw_map: Optional[Mapping[str, Any]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    if not raw_map:
        return out
    for k, v in raw_map.items():
        num = _pos_finite(v)
        if num is not None:
            out[FXForwardPricer._clean_pair(str(k))] = num
    return out


def _direct_fx_rate_to_base(
    n: str, b: str, spots: Mapping[str, float], rates: Mapping[str, float]
) -> Optional[float]:
    if n == b:
        return 1.0
    for mapping in (spots, rates):
        if f"{n}{b}" in mapping:
            return mapping[f"{n}{b}"]
        if f"{b}{n}" in mapping:
            return 1.0 / mapping[f"{b}{n}"]
    if b == "USD" and n in rates:
        return rates[n]
    if n == "USD" and b in rates:
        return 1.0 / rates[b]
    return None


def resolve_fx_rate_to_base(
    native_ccy: str,
    base_ccy: str,
    market_ctx: Mapping[str, Any],
) -> Optional[float]:
    """Resolve units of ``base_ccy`` per 1 unit of ``native_ccy``; fail closed (None) if missing."""
    n = str(native_ccy or "").strip().upper()
    b = str(base_ccy or "").strip().upper()
    if not n or not b:
        return None
    spots = _norm_pair_map(market_ctx.get("fx_spots"))
    rates = _norm_pair_map(market_ctx.get("fx_rates"))
    direct = _direct_fx_rate_to_base(n, b, spots, rates)
    if direct is not None:
        return direct
    if n != "USD" and b != "USD" and math.isclose(rates.get("USD", 1.0), 1.0, rel_tol=1e-9):
        n_usd = _direct_fx_rate_to_base(n, "USD", spots, rates)
        b_usd = _direct_fx_rate_to_base(b, "USD", spots, rates)
        if n_usd is not None and b_usd is not None:
            return n_usd / b_usd
    return None


def _resolve_pair_ccys(symbol: str, leg: TradeLeg) -> Optional[Tuple[str, str, str]]:
    clean = FXForwardPricer._clean_pair(symbol)
    if len(clean) >= 6:
        return clean[:6], clean[:3], clean[3:6]
    b = str(leg.notional_currency or "").strip().upper()
    q = str(leg.quote_currency or "").strip().upper()
    if len(b) == 3 and len(q) == 3 and b != q:
        return f"{b}{q}", b, q
    return None


def _resolve_pair_spot(
    pair: str, pair_base: str, pair_quote: str, terms: Mapping[str, Any], market_ctx: Mapping[str, Any]
) -> Optional[float]:
    spot = _pos_finite(terms.get("spot"))
    if spot is not None:
        return spot
    spots = _norm_pair_map(market_ctx.get("fx_spots"))
    if pair in spots:
        return spots[pair]
    inv = f"{pair_quote}{pair_base}"
    if inv in spots:
        return 1.0 / spots[inv]
    return resolve_fx_rate_to_base(pair_base, pair_quote, market_ctx)


def _resolve_rate_from_ctx(ccy: str, market_ctx: Mapping[str, Any]) -> Optional[float]:
    rates = market_ctx.get("rates") or {}
    for key, val in rates.items():
        if str(key).strip().upper() == ccy:
            return _finite_float(val)
    return None


def _resolve_tau(
    terms: Mapping[str, Any],
    as_of_date: dt.date,
    *,
    tau_keys: Tuple[str, ...] = ("tau", "tenor_years"),
    days_key: str = "days",
    expiry_key: str = "expiry_date",
) -> Optional[float]:
    for key in tau_keys:
        val = _finite_float(terms.get(key))
        if val is not None and val >= 0.0:
            return val
    days_val = _finite_float(terms.get(days_key))
    if days_val is not None and days_val >= 0.0:
        return days_val / 365.0
    exp_raw = terms.get(expiry_key)
    if exp_raw is not None:
        exp_dt = exp_raw if isinstance(exp_raw, dt.date) else dt.date.fromisoformat(str(exp_raw)[:10])
        return max((exp_dt - as_of_date).days, 0) / 365.0
    return None


def _parse_maturity_years(terms: Mapping[str, Any]) -> Optional[int]:
    if terms.get("maturity_years") is not None:
        val = _finite_float(terms.get("maturity_years"))
        return int(round(val)) if val is not None and val > 0 else None
    token = str(terms.get("maturity") or terms.get("tenor") or "").strip().upper()
    if token.endswith("Y") and token[:-1].isdigit():
        return int(token[:-1])
    return None


def _extract_fx_vol(
    pair: str, symbol: str, terms: Mapping[str, Any], market_ctx: Mapping[str, Any]
) -> Optional[Dict[str, Any]]:
    direct = _pos_finite(terms.get("vol") if terms.get("vol") is not None else terms.get("atm_vol"))
    if direct is not None:
        return {
            "atm": direct, "rr25": _finite_float(terms.get("rr25")),
            "bf25": _finite_float(terms.get("bf25")), "rr10": _finite_float(terms.get("rr10")),
            "bf10": _finite_float(terms.get("bf10")),
            "quote_convention": str(terms.get("quote_convention", "malz")),
        }
    fx_vols = market_ctx.get("fx_vols") or {}
    entry = fx_vols.get(pair) or fx_vols.get(symbol)
    if entry is None:
        for k, v in fx_vols.items():
            if FXForwardPricer._clean_pair(str(k)) == pair:
                entry = v
                break
    if isinstance(entry, (int, float)) and not isinstance(entry, bool):
        atm = _pos_finite(entry)
        return {"atm": atm, "rr25": None, "bf25": None, "rr10": None, "bf10": None, "quote_convention": "malz"} if atm else None
    if isinstance(entry, Mapping):
        atm = _pos_finite(entry.get("atm") if entry.get("atm") is not None else entry.get("atm_vol"))
        if atm is None:
            return None
        return {
            "atm": atm, "rr25": _finite_float(entry.get("rr25")),
            "bf25": _finite_float(entry.get("bf25")), "rr10": _finite_float(entry.get("rr10")),
            "bf10": _finite_float(entry.get("bf10")),
            "quote_convention": str(entry.get("quote_convention", terms.get("quote_convention", "malz"))),
        }
    return None


def _build_leg_val(
    leg: TradeLeg,
    native_ccy: str,
    base_currency: str,
    fx_rate: float,
    pv_native: float,
    greeks_native: Dict[str, float],
    pricing_model: str,
    as_of_date: dt.date,
    *,
    clean_native: Optional[float] = None,
    accrued_native: float = 0.0,
) -> ValuationResult[LegValuation]:
    pv_base = float(pv_native) * float(fx_rate)
    clean_base = (pv_native if clean_native is None else float(clean_native)) * float(fx_rate)
    accrued_base = float(accrued_native) * float(fx_rate)
    greeks_base = {k: float(v) * float(fx_rate) for k, v in greeks_native.items()}
    lv = LegValuation(
        leg_id=leg.leg_id, instrument_type=leg.instrument_type, symbol=leg.symbol,
        direction=leg.direction, notional=leg.notional, native_currency=native_ccy,
        base_currency=base_currency, fx_rate_to_base=float(fx_rate),
        present_value_native=float(pv_native), present_value_base=pv_base,
        clean_value_base=clean_base, accrued_value_base=accrued_base,
        greeks_native=greeks_native, greeks_base=greeks_base, pricing_model=pricing_model,
    )
    return audit_valuation_result(ValuationResult(
        status=ValuationStatus.OK, value=lv, present_value=float(pv_native),
        currency=native_ccy, base_currency=base_currency, fx_rate_to_base=float(fx_rate),
        present_value_base=pv_base, clean_value=clean_base, accrued_value=accrued_base,
        greeks=greeks_base, pricing_model=pricing_model, valuation_date=as_of_date,
    ))


def _propagate_leg_failure(
    vr: ValuationResult[Any],
    leg_id: str,
    native_ccy: str,
    base_currency: str,
    as_of_date: dt.date,
    model: str,
    *,
    inputs_hash: str = "",
    execution_time_ms: float = 0.0,
) -> ValuationResult[Any]:
    msg = f"Leg '{leg_id}' ({vr.status.value}): {vr.message}"
    eff_ccy = vr.currency or native_ccy
    fn = make_stale_result if vr.status == ValuationStatus.STALE else (
        make_error_result if vr.status == ValuationStatus.ERROR else make_unavailable_result
    )
    return fn(
        msg,
        pricing_model=model or vr.pricing_model,
        currency=eff_ccy,
        base_currency=base_currency,
        valuation_date=as_of_date,
        inputs_hash=inputs_hash or vr.inputs_hash,
        execution_time_ms=execution_time_ms or vr.execution_time_ms,
    )


class _NullMarketAccess:
    """Fail-closed market access used when market_ctx omits explicit data_access."""

    def history(self, *args: Any, **kwargs: Any) -> Any:
        raise LookupError("UNAVAILABLE: No market_ctx curve or data_access provided.")


class _NullDAO:
    """Fail-closed DAO placeholder preventing implicit live DB fallback."""

    market = _NullMarketAccess()


def _value_ir_swap_leg(
    leg: TradeLeg, as_of_date: dt.date, market_ctx: Mapping[str, Any], base_currency: str
) -> ValuationResult[LegValuation]:
    terms = leg.contract_terms
    ccy = str(terms.get("currency") or leg.notional_currency or "USD").strip().upper()
    fx_rate = resolve_fx_rate_to_base(ccy, base_currency, market_ctx)
    if fx_rate is None:
        return make_unavailable_result(f"Missing FX conversion rate from {ccy} to {base_currency} for leg '{leg.leg_id}'.", pricing_model="SwapPricer", currency=ccy, base_currency=base_currency, valuation_date=as_of_date)
    mat_yrs = _parse_maturity_years(terms)
    fixed_rate = _finite_float(terms.get("fixed_rate"))
    if mat_yrs is None or fixed_rate is None:
        return make_unavailable_result(f"Missing maturity_years or fixed_rate for IR_SWAP leg '{leg.leg_id}'.", pricing_model="SwapPricer", currency=ccy, base_currency=base_currency, valuation_date=as_of_date)
    payer = bool(terms["payer"]) if "payer" in terms else (leg.direction >= 0.0)
    qty_scale = float(leg.direction) if "payer" in terms else abs(float(leg.direction))
    par_curves = market_ctx.get("swap_par_curves")
    disc_h = terms.get("discount_curve_handle") or (market_ctx.get("discount_curve_handles") or {}).get(ccy)
    fc_h = terms.get("forecast_curve_handle") or (market_ctx.get("forecast_curve_handles") or {}).get(ccy)
    dao_arg = market_ctx.get("data_access") or (None if market_ctx.get("allow_live_dao") else _NullDAO())
    vr = SwapPricer(curve_data=par_curves, data_access=dao_arg).price_vanilla_swap_result(
        notional=leg.notional, fixed_rate=fixed_rate, maturity_years=mat_yrs, currency=ccy,
        as_of_date=as_of_date, par_rate=terms.get("par_rate"), payer=payer,
        rate_unit=str(terms.get("rate_unit", "decimal")), swap_type=terms.get("swap_type"),
        discount_curve_handle=disc_h, forecast_curve_handle=fc_h,
        par_curve=(par_curves or {}).get(ccy) if isinstance(par_curves, Mapping) else None,
        base_currency=base_currency, fx_rate_to_base=fx_rate,
    )
    if not vr.is_valid():
        return _propagate_leg_failure(vr, leg.leg_id, ccy, base_currency, as_of_date, "SwapPricer")
    pv_native = float(vr.present_value) * qty_scale
    greeks_native = {"dv01": float(vr.greeks["dv01"]) * qty_scale}
    return _build_leg_val(leg, ccy, base_currency, fx_rate, pv_native, greeks_native, vr.pricing_model, as_of_date)


def _value_swaption_leg(
    leg: TradeLeg, as_of_date: dt.date, market_ctx: Mapping[str, Any], base_currency: str
) -> ValuationResult[LegValuation]:
    terms = leg.contract_terms
    ccy = str(terms.get("currency") or leg.notional_currency or "USD").strip().upper()
    fx_rate = resolve_fx_rate_to_base(ccy, base_currency, market_ctx)
    if fx_rate is None:
        return make_unavailable_result(f"Missing FX conversion rate from {ccy} to {base_currency} for leg '{leg.leg_id}'.", pricing_model="SwaptionPricer", currency=ccy, base_currency=base_currency, valuation_date=as_of_date)
    strike = _finite_float(terms.get("strike"))
    fwd = _finite_float(terms.get("fwd_rate") if terms.get("fwd_rate") is not None else (market_ctx.get("swaption_fwd_rates") or {}).get(leg.symbol))
    exp_yr, ten_yr = _finite_float(terms.get("expiry_years")), _finite_float(terms.get("tenor_years"))
    vol_data = terms.get("vol_data") if "vol_data" in terms else market_ctx.get("swaption_vol_cube")
    vol_bps = _finite_float(terms.get("vol_bps"))
    if strike is None or fwd is None or exp_yr is None or ten_yr is None or (vol_bps is None and vol_data is None):
        return make_unavailable_result(f"Missing swaption terms or vol cube for leg '{leg.leg_id}'.", pricing_model="SwaptionPricer", currency=ccy, base_currency=base_currency, valuation_date=as_of_date)

    pricer = SwaptionPricer(vol_data=vol_data if vol_data is not None else pd.DataFrame())
    vr = pricer.price_swaption_result(
        notional=leg.notional, strike=strike, fwd_rate=fwd, expiry_years=exp_yr, tenor_years=ten_yr,
        payer=bool(terms.get("payer", True)), vol_bps=vol_bps, rate_unit=str(terms.get("rate_unit", "decimal")),
        currency=ccy, valuation_date=as_of_date,
        discount_curve_handle=terms.get("discount_curve_handle") or (market_ctx.get("discount_curve_handles") or {}).get(ccy),
        forecast_curve_handle=terms.get("forecast_curve_handle") or (market_ctx.get("forecast_curve_handles") or {}).get(ccy),
        base_currency=base_currency, fx_rate_to_base=fx_rate,
    )
    if not vr.is_valid():
        return _propagate_leg_failure(vr, leg.leg_id, ccy, base_currency, as_of_date, "SwaptionPricer")
    qty = float(leg.direction)
    # SwaptionPricer reports Bachelier normal-vol vega strictly per 1 bp of normal vol.
    vega_bp = float(vr.greeks["vega"]) * qty
    greeks_native = {"vega": vega_bp, "vega_bp": vega_bp, "annuity": float(vr.greeks["annuity"]) * qty}
    return _build_leg_val(leg, ccy, base_currency, fx_rate, float(vr.present_value) * qty, greeks_native, vr.pricing_model, as_of_date)


def _resolve_fx_leg_inputs(
    leg: TradeLeg, market_ctx: Mapping[str, Any], base_currency: str, model: str, as_of_date: dt.date
) -> Union[Tuple[str, str, str, float, float, float, float, float], ValuationResult[LegValuation]]:
    pair_info = _resolve_pair_ccys(leg.symbol, leg)
    if pair_info is None:
        return make_unavailable_result(f"Invalid FX pair symbol '{leg.symbol}' on leg '{leg.leg_id}'.", pricing_model=model, base_currency=base_currency, valuation_date=as_of_date)
    pair, p_base, p_quote = pair_info
    spot = _resolve_pair_spot(pair, p_base, p_quote, leg.contract_terms, market_ctx)
    r_base, r_quote = _resolve_rate_from_ctx(p_base, market_ctx), _resolve_rate_from_ctx(p_quote, market_ctx)
    if spot is None or r_base is None or r_quote is None:
        return make_unavailable_result(f"Missing spot or rates ({p_base}/{p_quote}) for leg '{leg.leg_id}'.", pricing_model=model, currency=p_quote, base_currency=base_currency, valuation_date=as_of_date)
    fx_q_to_base = resolve_fx_rate_to_base(p_quote, base_currency, market_ctx)
    if fx_q_to_base is None:
        return make_unavailable_result(f"Missing FX conversion rate from {p_quote} to {base_currency} for leg '{leg.leg_id}'.", pricing_model=model, currency=p_quote, base_currency=base_currency, valuation_date=as_of_date)
    conv = 1.0 if leg.notional_currency == p_base else resolve_fx_rate_to_base(leg.notional_currency, p_base, market_ctx)
    if conv is None:
        return make_unavailable_result(f"Missing notional FX conversion from {leg.notional_currency} to {p_base} for leg '{leg.leg_id}'.", pricing_model=model, currency=p_quote, base_currency=base_currency, valuation_date=as_of_date)
    return pair, p_base, p_quote, spot, r_base, r_quote, fx_q_to_base, leg.notional * conv


def _value_fx_forward_leg(
    leg: TradeLeg, as_of_date: dt.date, market_ctx: Mapping[str, Any], base_currency: str
) -> ValuationResult[LegValuation]:
    ctx = _resolve_fx_leg_inputs(leg, market_ctx, base_currency, "FXForwardPricer.CIP", as_of_date)
    if isinstance(ctx, ValuationResult):
        return ctx
    pair, _, p_quote, spot, r_base, r_quote, fx_rate, notional_base = ctx
    terms = leg.contract_terms
    strike = _pos_finite(terms.get("strike_outright") or terms.get("strike") or terms.get("forward_rate"))
    tau = _resolve_tau(terms, as_of_date)
    if strike is None or tau is None:
        return make_unavailable_result(f"Missing strike_outright or tenor for FX_FORWARD leg '{leg.leg_id}'.", pricing_model="FXForwardPricer.CIP", currency=p_quote, base_currency=base_currency, valuation_date=as_of_date)
    vr = FXForwardPricer.price_forward_result(
        spot, strike, r_base, r_quote, tau, pair, notional_base=notional_base,
        direction=leg.direction, base_currency=base_currency, fx_rate_quote_to_base=fx_rate,
        valuation_date=as_of_date, days=_finite_float(terms.get("days")),
    )
    if not vr.is_valid():
        return _propagate_leg_failure(vr, leg.leg_id, p_quote, base_currency, as_of_date, "FXForwardPricer.CIP")
    greeks_native = {"delta": float(vr.greeks["delta_quote"])}
    return _build_leg_val(leg, p_quote, base_currency, fx_rate, float(vr.present_value), greeks_native, vr.pricing_model, as_of_date)


def _value_fx_swap_leg(
    leg: TradeLeg, as_of_date: dt.date, market_ctx: Mapping[str, Any], base_currency: str
) -> ValuationResult[LegValuation]:
    ctx = _resolve_fx_leg_inputs(leg, market_ctx, base_currency, "FXForwardPricer.CIP", as_of_date)
    if isinstance(ctx, ValuationResult):
        return ctx
    pair, _, p_quote, spot, r_base, r_quote, fx_rate, notional_base = ctx
    terms = leg.contract_terms
    near_k = _pos_finite(terms.get("near_outright") or terms.get("near_strike"))
    far_k = _pos_finite(terms.get("far_outright") or terms.get("far_strike"))
    near_tau = _resolve_tau(terms, as_of_date, tau_keys=("near_tenor_years", "near_tau"), days_key="near_days", expiry_key="near_date")
    far_tau = _resolve_tau(terms, as_of_date, tau_keys=("far_tenor_years", "far_tau"), days_key="far_days", expiry_key="far_date")
    if near_k is None or far_k is None or near_tau is None or far_tau is None:
        return make_unavailable_result(f"Missing near/far outrights or tenors for FX_SWAP leg '{leg.leg_id}'.", pricing_model="FXForwardPricer.CIP", currency=p_quote, base_currency=base_currency, valuation_date=as_of_date)
    vr_n = FXForwardPricer.price_forward_result(
        spot, near_k, r_base, r_quote, near_tau, pair, notional_base=notional_base,
        direction=-leg.direction, base_currency=base_currency, fx_rate_quote_to_base=fx_rate,
        valuation_date=as_of_date, days=_finite_float(terms.get("near_days")),
    )
    vr_f = FXForwardPricer.price_forward_result(
        spot, far_k, r_base, r_quote, far_tau, pair, notional_base=notional_base,
        direction=leg.direction, base_currency=base_currency, fx_rate_quote_to_base=fx_rate,
        valuation_date=as_of_date, days=_finite_float(terms.get("far_days")),
    )
    for vr in (vr_n, vr_f):
        if not vr.is_valid():
            return _propagate_leg_failure(vr, leg.leg_id, p_quote, base_currency, as_of_date, "FXForwardPricer.CIP")
    pv_native = float(vr_n.present_value) + float(vr_f.present_value)
    greeks_native = {"delta": float(vr_n.greeks["delta_quote"]) + float(vr_f.greeks["delta_quote"])}
    return _build_leg_val(leg, p_quote, base_currency, fx_rate, pv_native, greeks_native, "FXForwardPricer.CIP", as_of_date)


def _value_fx_option_leg(
    leg: TradeLeg, as_of_date: dt.date, market_ctx: Mapping[str, Any], base_currency: str
) -> ValuationResult[LegValuation]:
    ctx = _resolve_fx_leg_inputs(leg, market_ctx, base_currency, "gk_pricer", as_of_date)
    if isinstance(ctx, ValuationResult):
        return ctx
    pair, _, p_quote, spot, r_base, r_quote, fx_rate, notional_base = ctx
    terms = leg.contract_terms
    strike, tau = _pos_finite(terms.get("strike")), _resolve_tau(terms, as_of_date)
    opt_tok = str(terms.get("option_type") or "").strip().lower()
    vol_info = _extract_fx_vol(pair, leg.symbol, terms, market_ctx)
    if strike is None or tau is None or opt_tok not in ("call", "c", "put", "p") or vol_info is None:
        return make_unavailable_result(f"Missing FX_OPTION terms or fx_vols for leg '{leg.leg_id}'.", pricing_model="gk_pricer", currency=p_quote, base_currency=base_currency, valuation_date=as_of_date)
    is_call = opt_tok in ("call", "c")
    if vol_info["rr25"] is not None or vol_info["bf25"] is not None:
        res = reprice_fixed_strike_mtm(
            spot, strike, tau, r_quote, r_base, vol_info["atm"],
            vol_info["rr25"] or 0.0, vol_info["bf25"] or 0.0, is_call,
            rr10=vol_info["rr10"], bf10=vol_info["bf10"],
            include_full_greeks=True,
            quote_convention=vol_info["quote_convention"],
        )
        model = "gk_pricer.reprice_fixed_strike_mtm"
    else:
        res = gk_price_and_greeks(spot, strike, tau, r_quote, r_base, vol_info["atm"], is_call)
        model = "gk_pricer.gk_price_and_greeks"
    qty = float(leg.direction) * notional_base
    pv_unit = _finite_float(res.get("price"))
    if pv_unit is None:
        return make_error_result(f"Non-finite FX_OPTION valuation on leg '{leg.leg_id}'.", pricing_model=model, currency=p_quote, base_currency=base_currency, valuation_date=as_of_date)
    # Unified gk_pricer returns vega per 1% implied vol and theta per calendar day (matching FX_DNT).
    greeks_native = {
        "delta": float(res["delta"]) * qty,
        "gamma": float(res["gamma"]) * qty,
        "vega": float(res["vega"]) * qty,
        "theta": float(res["theta"]) * qty,
    }
    return _build_leg_val(leg, p_quote, base_currency, fx_rate, pv_unit * qty, greeks_native, model, as_of_date)


def _value_fx_dnt_leg(
    leg: TradeLeg, as_of_date: dt.date, market_ctx: Mapping[str, Any], base_currency: str
) -> ValuationResult[LegValuation]:
    pair_info = _resolve_pair_ccys(leg.symbol, leg)
    if pair_info is None:
        return make_unavailable_result(f"Invalid FX pair '{leg.symbol}' on leg '{leg.leg_id}'.", pricing_model="ql.AnalyticDoubleBarrierBinaryEngine", base_currency=base_currency, valuation_date=as_of_date)
    pair, p_base, p_quote = pair_info
    terms = leg.contract_terms
    payout_ccy = str(terms.get("payout_currency") or leg.quote_currency or p_quote).strip().upper()
    fx_rate = resolve_fx_rate_to_base(payout_ccy, base_currency, market_ctx)
    conv = 1.0 if leg.notional_currency == payout_ccy else resolve_fx_rate_to_base(leg.notional_currency, payout_ccy, market_ctx)
    spot = _resolve_pair_spot(pair, p_base, p_quote, terms, market_ctx)
    r_base, r_quote = _resolve_rate_from_ctx(p_base, market_ctx), _resolve_rate_from_ctx(p_quote, market_ctx)
    lb, ub, tau = _pos_finite(terms.get("lower_barrier")), _pos_finite(terms.get("upper_barrier")), _resolve_tau(terms, as_of_date)
    vol_info = _extract_fx_vol(pair, leg.symbol, terms, market_ctx)
    if fx_rate is None or conv is None or spot is None or r_base is None or r_quote is None or lb is None or ub is None or tau is None or vol_info is None:
        return make_unavailable_result(f"Missing FX_DNT inputs or FX conversion rate ({leg.notional_currency}->{payout_ccy}->{base_currency}) for leg '{leg.leg_id}'.", pricing_model="ql.AnalyticDoubleBarrierBinaryEngine", currency=payout_ccy, base_currency=base_currency, valuation_date=as_of_date)
    eff_notional = float(leg.notional) * float(conv)
    vr = ql_opt.price_dnt_result(
        spot=spot, lower_barrier=lb, upper_barrier=ub, rd=r_quote, rf=r_base,
        vol=vol_info["atm"], tau=tau, notional=eff_notional,
        rate_unit=str(terms.get("rate_unit", "decimal")), as_of_date=as_of_date,
        rr25=vol_info["rr25"], bf25=vol_info["bf25"],
        monitoring_dt_years=float(terms.get("monitoring_dt_years", 0.0)),
        currency=payout_ccy, base_currency=base_currency, fx_rate_to_base=fx_rate,
    )
    if not vr.is_valid():
        return _propagate_leg_failure(vr, leg.leg_id, payout_ccy, base_currency, as_of_date, "ql.AnalyticDoubleBarrierBinaryEngine")
    scale = float(leg.direction) * eff_notional
    greeks_native = {k: float(v) * scale for k, v in vr.greeks.items()}
    return _build_leg_val(leg, payout_ccy, base_currency, fx_rate, float(vr.present_value) * float(leg.direction), greeks_native, vr.pricing_model, as_of_date)


def _resolve_mark_price(leg: TradeLeg, market_ctx: Mapping[str, Any]) -> Optional[float]:
    terms = leg.contract_terms
    mark = _finite_float(terms.get("mark") if terms.get("mark") is not None else terms.get("spot"))
    if mark is not None:
        return mark
    for bucket in ("prices", "marks", "equity_prices", "future_prices"):
        mapping = market_ctx.get(bucket) or {}
        if leg.symbol in mapping:
            return _finite_float(mapping[leg.symbol])
    return None


def _value_spot_mtm_leg(
    leg: TradeLeg, as_of_date: dt.date, market_ctx: Mapping[str, Any], base_currency: str
) -> ValuationResult[LegValuation]:
    terms = leg.contract_terms
    mult = _finite_float(terms.get("multiplier", 1.0))
    entry = _finite_float(terms.get("entry_price"))
    if leg.instrument_type == InstrumentType.FX_SPOT:
        pair_info = _resolve_pair_ccys(leg.symbol, leg)
        if pair_info is None:
            return make_unavailable_result(f"Invalid FX_SPOT symbol '{leg.symbol}' on leg '{leg.leg_id}'.", pricing_model="MTM.Spot", base_currency=base_currency, valuation_date=as_of_date)
        pair, p_base, p_quote = pair_info
        native_ccy = p_quote
        mark = _resolve_pair_spot(pair, p_base, p_quote, terms, market_ctx)
        conv = 1.0 if leg.notional_currency == p_base else resolve_fx_rate_to_base(leg.notional_currency, p_base, market_ctx)
        eff_notional = None if conv is None else leg.notional * conv
    else:
        native_ccy = str(terms.get("currency") or leg.quote_currency or leg.notional_currency).strip().upper()
        mark = _resolve_mark_price(leg, market_ctx)
        eff_notional = leg.notional
    fx_rate = resolve_fx_rate_to_base(native_ccy, base_currency, market_ctx)
    if fx_rate is None or mark is None or entry is None or eff_notional is None or mult is None:
        return make_unavailable_result(f"Missing mark, entry_price, or FX rate ({native_ccy}->{base_currency}) for leg '{leg.leg_id}'.", pricing_model=f"MTM.{leg.instrument_type.value}", currency=native_ccy, base_currency=base_currency, valuation_date=as_of_date)
    pv_native = (mark - entry) * float(leg.direction) * float(eff_notional) * float(mult)
    delta_native = float(leg.direction) * float(eff_notional) * float(mult)
    return _build_leg_val(leg, native_ccy, base_currency, fx_rate, pv_native, {"delta": delta_native}, f"MTM.{leg.instrument_type.value}", as_of_date)


_LEG_VALUATORS: Dict[
    InstrumentType, Callable[[TradeLeg, dt.date, Mapping[str, Any], str], ValuationResult[LegValuation]]
] = {
    InstrumentType.IR_SWAP: _value_ir_swap_leg,
    InstrumentType.SWAPTION: _value_swaption_leg,
    InstrumentType.FX_FORWARD: _value_fx_forward_leg,
    InstrumentType.FX_SWAP: _value_fx_swap_leg,
    InstrumentType.FX_OPTION: _value_fx_option_leg,
    InstrumentType.FX_DNT: _value_fx_dnt_leg,
    InstrumentType.FX_SPOT: _value_spot_mtm_leg,
    InstrumentType.FUTURE: _value_spot_mtm_leg,
    InstrumentType.EQUITY: _value_spot_mtm_leg,
}


def _value_single_leg(
    leg: TradeLeg, as_of_date: dt.date, market_ctx: Mapping[str, Any], base_currency: str
) -> ValuationResult[LegValuation]:
    fn = _LEG_VALUATORS.get(leg.instrument_type)
    if fn is None:
        return make_error_result(f"Unsupported instrument_type: {leg.instrument_type}", currency=leg.quote_currency, base_currency=base_currency, valuation_date=as_of_date)
    return fn(leg, as_of_date, market_ctx, base_currency)


def _find_anchor_index(trade: MultiLegTrade) -> int:
    for idx, leg in enumerate(trade.legs):
        if leg.contract_terms.get("is_anchor"):
            return idx
    if trade.structure_type == StructureType.RATES_FLY and len(trade.legs) == 3:
        return 1
    for idx, leg in enumerate(trade.legs):
        if leg.weight_rule == WeightRule.FIXED:
            return idx
    return 0


def _leg_greek_base(
    leg: TradeLeg,
    greek_key: str,
    as_of_date: dt.date,
    market_ctx: Mapping[str, Any],
    base_currency: str,
    *,
    required: bool = True,
) -> float:
    vr = _value_single_leg(leg, as_of_date, market_ctx, base_currency)
    if not vr.is_valid() or vr.value is None:
        raise ValueError(f"UNAVAILABLE: Cannot value leg '{leg.leg_id}' for weight solving: {vr.message}")
    if greek_key not in vr.value.greeks_base:
        if required:
            raise ValueError(f"UNAVAILABLE: Leg '{leg.leg_id}' missing greek '{greek_key}' required by {leg.weight_rule.value}.")
        return 0.0
    return float(vr.value.greeks_base[greek_key])


def _validate_vega_neutral_family(legs: List[TradeLeg]) -> None:
    if not any(lg.weight_rule == WeightRule.VEGA_NEUTRAL for lg in legs):
        return
    has_swaption = any(lg.instrument_type == InstrumentType.SWAPTION for lg in legs)
    has_fx_vol = any(lg.instrument_type in (InstrumentType.FX_OPTION, InstrumentType.FX_DNT) for lg in legs)
    if has_swaption and has_fx_vol:
        raise ValueError(
            "Cannot solve cross-family VEGA_NEUTRAL mixing normal-vol SWAPTION (vega_bp) "
            "with lognormal FX_OPTION/FX_DNT (per-1% vega)."
        )


def solve_neutral_leg_weights(
    trade: MultiLegTrade,
    as_of_date: dt.date,
    market_ctx: Mapping[str, Any],
) -> MultiLegTrade:
    """Solve neutral leg notionals in deterministic order (VEGA -> DV01 -> DELTA) in base_currency."""
    neutral_indices = [i for i, lg in enumerate(trade.legs) if lg.weight_rule != WeightRule.FIXED]
    if not neutral_indices:
        return trade.model_copy(deep=True)
    _validate_vega_neutral_family(trade.legs)
    anchor_idx = _find_anchor_index(trade)
    updated = [lg.model_copy(deep=True) for lg in trade.legs]
    for rule, greek_key in _NEUTRAL_RULE_ORDER:
        idxs = [i for i in neutral_indices if i != anchor_idx and updated[i].weight_rule == rule]
        if not idxs:
            continue
        fixed_total = sum(
            _leg_greek_base(updated[i], greek_key, as_of_date, market_ctx, trade.base_currency, required=False)
            for i in range(len(updated)) if i not in idxs
        )
        target_per_leg = -fixed_total / float(len(idxs))
        for idx in idxs:
            leg = updated[idx]
            probe_n = leg.notional if leg.notional > 0.0 else 1_000_000.0
            probe_leg = leg.model_copy(update={"notional": probe_n})
            g_per_unit = _leg_greek_base(probe_leg, greek_key, as_of_date, market_ctx, trade.base_currency, required=True) / probe_n
            if abs(g_per_unit) < 1e-18:
                raise ValueError(f"Zero sensitivity '{greek_key}' on leg '{leg.leg_id}'; cannot neutralize.")
            raw_n = target_per_leg / g_per_unit
            new_dir = leg.direction if raw_n >= 0.0 else -leg.direction
            updated[idx] = leg.model_copy(update={"notional": abs(raw_n), "direction": new_dir})
    return trade.model_copy(update={"legs": updated})


def _summarize_ctx_value(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str, dt.date, dt.datetime)):
        return val
    if isinstance(val, Mapping):
        return {str(k): _summarize_ctx_value(v) for k, v in sorted(val.items(), key=lambda x: str(x[0]))}
    if isinstance(val, (list, tuple)):
        return [_summarize_ctx_value(x) for x in val]
    if hasattr(val, "to_dict") and callable(val.to_dict):
        return val.to_dict(orient="records")
    return type(val).__name__


def value_multileg_trade(
    trade: MultiLegTrade,
    as_of_date: dt.date,
    market_ctx: Mapping[str, Any],
) -> ValuationResult[MultiLegValuation]:
    """Value every leg atomically into ``trade.base_currency``, failing closed on any missing input."""
    t0 = time.perf_counter()
    inputs_hash = compute_inputs_hash({
        "trade": trade.model_dump(mode="json"),
        "as_of_date": as_of_date,
        "market_ctx": _summarize_ctx_value(market_ctx),
    })
    leg_vals: List[LegValuation] = []
    greeks_base: Dict[str, float] = {}
    for leg in trade.legs:
        vr = _value_single_leg(leg, as_of_date, market_ctx, trade.base_currency)
        if not vr.is_valid() or vr.value is None:
            return _propagate_leg_failure(
                vr, leg.leg_id, leg.quote_currency, trade.base_currency, as_of_date, vr.pricing_model,
                inputs_hash=inputs_hash, execution_time_ms=(time.perf_counter() - t0) * 1000.0,
            )
        lv = vr.value
        leg_vals.append(lv)
        for gk, gv in lv.greeks_base.items():
            greeks_base[gk] = greeks_base.get(gk, 0.0) + float(gv)
    total_pv = sum(lv.present_value_base for lv in leg_vals)
    total_clean = sum(lv.clean_value_base for lv in leg_vals)
    total_accrued = sum(lv.accrued_value_base for lv in leg_vals)
    ml_val = MultiLegValuation(
        leg_group_id=trade.leg_group_id, structure_type=trade.structure_type,
        base_currency=trade.base_currency, leg_valuations=leg_vals,
        total_pv_base=total_pv, total_clean_value_base=total_clean,
        total_accrued_value_base=total_accrued, greeks_base=greeks_base,
    )
    model_str = "+".join(sorted({lv.pricing_model for lv in leg_vals if lv.pricing_model}))
    return audit_valuation_result(ValuationResult(
        status=ValuationStatus.OK, value=ml_val, present_value=total_pv,
        currency=trade.base_currency, base_currency=trade.base_currency, fx_rate_to_base=1.0,
        present_value_base=total_pv, clean_value=total_clean, accrued_value=total_accrued,
        greeks=greeks_base, pricing_model=model_str, valuation_date=as_of_date,
        inputs_hash=inputs_hash, execution_time_ms=(time.perf_counter() - t0) * 1000.0,
    ))
