# -*- coding: utf-8 -*-
"""Rates and Macro domain capabilities (11 DAO-first engines)."""

from __future__ import annotations

from typing import Any, Dict

from src.core.capabilities.registry import (
    CapabilityRegistry,
    CapabilitySpec,
    format_df_markdown,
    format_kv_markdown,
)


def _rates_yield_curve(args: Dict[str, Any]) -> str:
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine

    ccy = str(args["ccy"]).strip().upper()
    rates, source = RatesCurveEngine().fetch_rates(
        ccy,
        include_live_bbg=False,
        allow_static_fallback=False,
        max_tenor_years=args.get("max_tenor_years"),
        force_refresh=False,
    )
    if not rates:
        return f"DataStatus.UNAVAILABLE: No DAO yield curve rates for {ccy}."
    payload: Dict[str, Any] = {"source": source}
    payload.update({k: round(float(v), 6) for k, v in rates.items()})
    return format_kv_markdown(f"{ccy} Yield Curve", payload)


def _rates_rv_scan(args: Dict[str, Any]) -> str:
    from src.analytics.engines.rates_rv_scanner_engine import RatesRVScannerEngine

    result = RatesRVScannerEngine.load_rates_rv_scan(
        currency=str(args["currency"]).strip().upper(),
        curve_key=str(args.get("curve_key", "GOVT")).strip(),
        lookback=int(args.get("lookback", 252)),
        forward_months=int(args.get("forward_months", 3)),
        weighting_scheme=str(args.get("weighting_scheme", "Duration-Weighted")),
        repo_rate_bps=float(args.get("repo_rate_bps", 0.0)),
        dislocation_mode=str(args.get("dislocation_mode", "pca_3f")),
        min_residual_bps=float(args.get("min_residual_bps", 2.0)),
    )
    candidates = result[0] if isinstance(result, tuple) and result else result
    return format_df_markdown(candidates, title=f"Rates RV Scan ({args['currency']})")


def _rates_xccy_basis(args: Dict[str, Any]) -> str:
    from src.analytics.engines.rates_rv_scanner_engine import compute_xccy_forward_basis_matrix

    pair = str(args["pair"]).strip().upper()
    res = compute_xccy_forward_basis_matrix(pair)
    if not res:
        return f"DataStatus.UNAVAILABLE: No cross-currency basis matrix for {pair}."
    summary = {k: v for k, v in res.items() if not hasattr(v, "empty")}
    return format_kv_markdown(f"Cross-Currency Forward Basis ({pair})", summary)


def _rates_price_swap(args: Dict[str, Any]) -> str:
    from src.pricing.swap_pricer import SwapPricer

    res = SwapPricer().price_vanilla_swap(
        notional=float(args["notional"]),
        fixed_rate=float(args["fixed_rate"]),
        maturity_years=int(args["maturity_years"]),
        currency=str(args.get("currency", "USD")).strip().upper(),
        par_rate=args.get("par_rate"),
        payer=bool(args.get("payer", True)),
        rate_unit=str(args.get("rate_unit", "decimal")),
    )
    return format_kv_markdown(
        f"Vanilla IRS ({res.get('currency')} {res.get('maturity')})",
        {
            "Status": res.get("status"),
            "Par Rate": res.get("par_rate"),
            "Fixed Rate": res.get("fixed_rate"),
            "NPV": res.get("npv"),
            "DV01": res.get("dv01"),
            "Fixed Leg BPS": res.get("fixed_leg_bps"),
            "Fair Spread": res.get("fair_spread"),
            "Dual Curve": res.get("is_dual_curve"),
        },
    )


def _rates_price_swaption(args: Dict[str, Any]) -> str:
    import pandas as pd
    from src.pricing.swaption_pricer import SwaptionPricer

    vol_bps = args.get("vol_bps")
    vol_data = pd.DataFrame() if vol_bps is not None else None
    pricer = SwaptionPricer(vol_data=vol_data)
    res = pricer.price_swaption(
        notional=float(args.get("notional", 10_000_000.0)),
        strike=float(args["strike"]),
        fwd_rate=float(args["fwd_rate"]),
        expiry_years=float(args["expiry_years"]),
        tenor_years=float(args["tenor_years"]),
        payer=bool(args.get("payer", True)),
        vol_bps=float(vol_bps) if vol_bps is not None else None,
        rate_unit=str(args.get("rate_unit", "decimal")),
        currency=str(args.get("currency", "USD")).strip().upper(),
    )
    return format_kv_markdown(
        f"Bachelier Swaption ({res.get('currency')} {res.get('expiry')}x{res.get('tenor')})",
        {
            "Type": res.get("type"),
            "Vol (bps)": res.get("vol_bps"),
            "Premium": res.get("premium"),
            "Vega (per 1bp)": res.get("vega"),
            "Annuity": res.get("annuity"),
            "Strike": res.get("strike"),
            "Forward Rate": res.get("fwd_rate"),
        },
    )


def _rates_bond_asw(args: Dict[str, Any]) -> str:
    from src.pricing.bond_rv import BondRVEngine

    asw_bps = BondRVEngine().compute_asw(
        bond_price=float(args["bond_price"]),
        coupon=float(args["coupon"]),
        maturity_years=float(args["maturity_years"]),
        swap_rate=float(args["swap_rate"]),
    )
    return format_kv_markdown(
        "Bond Asset Swap Spread (ASW)",
        {
            "ASW (bps)": round(float(asw_bps), 4),
            "Bond Price": float(args["bond_price"]),
            "Coupon": float(args["coupon"]),
            "Maturity (Years)": float(args["maturity_years"]),
            "Swap Rate": float(args["swap_rate"]),
        },
    )


def _macro_unified_regime(args: Dict[str, Any]) -> str:
    from src.analytics.engines.macro_monitor_engine import get_unified_macro_regime
    from src.data import unified_dao

    res = get_unified_macro_regime(
        lookback_days=int(args.get("lookback_days", 365)),
        data_access=unified_dao,
    )
    if not res:
        return "DataStatus.UNAVAILABLE: Unified macro regime returned empty."
    summary = {k: v for k, v in res.items() if not hasattr(v, "empty")}
    return format_kv_markdown("Unified Macro Regime", summary)


def _macro_surprise(_args: Dict[str, Any]) -> str:
    from src.analytics.engines.macro_surprise_engine import MacroSurpriseEngine

    result = MacroSurpriseEngine.fetch_all_data(force_refresh=False)
    if not result:
        return "DataStatus.UNAVAILABLE: Macro surprise engine returned no data."
    first = result[0] if isinstance(result, tuple) else result
    if hasattr(first, "empty"):
        return format_df_markdown(first, title="Macro Surprise Monitor")
    return format_kv_markdown("Macro Surprise Monitor", {"result": str(first)[:1200]})


def _macro_taylor_rule(args: Dict[str, Any]) -> str:
    from src.risk.taylor_rule_engine import TaylorRuleEngine

    cc = str(args["country_code"]).strip().upper()
    variant = str(args.get("variant", "classic")).strip().lower()
    res = TaylorRuleEngine().compute_taylor_rate(cc, variant=variant)
    if not res:
        return f"DataStatus.UNAVAILABLE: Taylor Rule unavailable for {cc}."
    return format_kv_markdown(f"Taylor Rule ({cc} / {variant})", res)


def _macro_fomc_path(args: Dict[str, Any]) -> str:
    from src.risk.cb_policy_monitor import get_fomc_meeting_path

    df = get_fomc_meeting_path(num_meetings=int(args.get("num_meetings", 6)))
    return format_df_markdown(df, title="FOMC Implied Meeting Path")


def _macro_funding_stress(_args: Dict[str, Any]) -> str:
    from src.risk.funding_stress_composite import get_latest_stress

    res = get_latest_stress()
    if not res:
        return "DataStatus.UNAVAILABLE: Funding stress composite unavailable."
    return format_kv_markdown("Funding Stress Composite", res)


def register_rates_macro_capabilities(registry: CapabilityRegistry) -> None:
    """Register the 11 Rates and Macro capabilities."""
    specs = [
        CapabilitySpec(
            capability_id="rates.yield_curve",
            domain="rates",
            title="Sovereign & Swap Yield Curve",
            description="Fetch live governed yield curve tenors for a currency from UnifiedDAO.",
            parameters={
                "type": "object",
                "properties": {
                    "ccy": {"type": "string", "description": "Currency code e.g. USD, EUR, JPY"},
                    "max_tenor_years": {"type": "number"},
                },
                "required": ["ccy"],
            },
            handler=_rates_yield_curve,
            tags=("rates", "curve", "yield", "govt", "ois"),
        ),
        CapabilitySpec(
            capability_id="rates.rv_scan",
            domain="rates",
            title="Rates Relative-Value & Butterfly Scanner",
            description="Scan curve flies, carry/roll, and PCA 3F dislocations for a rates curve.",
            parameters={
                "type": "object",
                "properties": {
                    "currency": {"type": "string", "description": "Currency code e.g. USD"},
                    "curve_key": {"type": "string", "default": "GOVT"},
                    "lookback": {"type": "integer", "default": 252},
                    "forward_months": {"type": "integer", "default": 3},
                    "weighting_scheme": {"type": "string", "default": "Duration-Weighted"},
                    "repo_rate_bps": {"type": "number", "default": 0.0},
                    "dislocation_mode": {"type": "string", "default": "pca_3f"},
                    "min_residual_bps": {"type": "number", "default": 2.0},
                },
                "required": ["currency"],
            },
            handler=_rates_rv_scan,
            tags=("rates", "rv", "butterfly", "pca", "carry", "scanner"),
        ),
        CapabilitySpec(
            capability_id="rates.xccy_basis",
            domain="rates",
            title="Cross-Currency Forward Basis Matrix",
            description="Compute cross-currency forward basis matrix for an FX pair.",
            parameters={
                "type": "object",
                "properties": {"pair": {"type": "string", "description": "Currency pair e.g. EURUSD or USDJPY"}},
                "required": ["pair"],
            },
            handler=_rates_xccy_basis,
            tags=("rates", "xccy", "basis", "cross-currency"),
        ),
        CapabilitySpec(
            capability_id="rates.price_swap",
            domain="rates",
            title="Vanilla Interest Rate Swap (IRS) Pricer",
            description="Price a vanilla IRS with QuantLib: NPV, par rate, DV01, fair spread, and dual-curve flag.",
            parameters={
                "type": "object",
                "properties": {
                    "notional": {"type": "number", "default": 10000000.0},
                    "fixed_rate": {"type": "number", "description": "Fixed rate (decimal by default)"},
                    "maturity_years": {"type": "integer"},
                    "currency": {"type": "string", "default": "USD"},
                    "par_rate": {"type": "number"},
                    "payer": {"type": "boolean", "default": True},
                    "rate_unit": {"type": "string", "default": "decimal"},
                },
                "required": ["notional", "fixed_rate", "maturity_years"],
            },
            handler=_rates_price_swap,
            tags=("rates", "swap", "irs", "dv01", "pricer", "quantlib"),
        ),
        CapabilitySpec(
            capability_id="rates.price_swaption",
            domain="rates",
            title="Bachelier Swaption Pricer",
            description="Price a European payer/receiver swaption with normal vol (explicit vol_bps or DAO vol cube).",
            parameters={
                "type": "object",
                "properties": {
                    "notional": {"type": "number", "default": 10000000.0},
                    "strike": {"type": "number"},
                    "fwd_rate": {"type": "number"},
                    "expiry_years": {"type": "number"},
                    "tenor_years": {"type": "number"},
                    "payer": {"type": "boolean", "default": True},
                    "vol_bps": {"type": "number", "description": "Normal vol in bps; omit to load DAO vol cube"},
                    "rate_unit": {"type": "string", "default": "decimal"},
                    "currency": {"type": "string", "default": "USD"},
                },
                "required": ["strike", "fwd_rate", "expiry_years", "tenor_years"],
            },
            handler=_rates_price_swaption,
            tags=("rates", "swaption", "bachelier", "vega", "pricer"),
        ),
        CapabilitySpec(
            capability_id="rates.bond_asw",
            domain="rates",
            title="Bond Asset Swap Spread (ASW) Calculator",
            description="Compute bond asset swap spread in bps given clean price, coupon, maturity, and swap rate.",
            parameters={
                "type": "object",
                "properties": {
                    "bond_price": {"type": "number"},
                    "coupon": {"type": "number", "description": "Annual coupon (decimal)"},
                    "maturity_years": {"type": "number"},
                    "swap_rate": {"type": "number", "description": "Swap rate (decimal)"},
                },
                "required": ["bond_price", "coupon", "maturity_years", "swap_rate"],
            },
            handler=_rates_bond_asw,
            tags=("rates", "bond", "asw", "spread", "rv"),
        ),
        CapabilitySpec(
            capability_id="macro.unified_regime",
            domain="macro",
            title="Unified Macro Regime Classifier",
            description="Classify the current global macro regime across growth, inflation, policy, and risk via UnifiedDAO.",
            parameters={
                "type": "object",
                "properties": {"lookback_days": {"type": "integer", "default": 365}},
            },
            handler=_macro_unified_regime,
            tags=("macro", "regime", "growth", "inflation", "cycle"),
        ),
        CapabilitySpec(
            capability_id="macro.surprise",
            domain="macro",
            title="Macro Surprise Monitor",
            description="Fetch composite macroeconomic surprise indices and classifications.",
            parameters={"type": "object", "properties": {}},
            handler=_macro_surprise,
            tags=("macro", "surprise", "data", "economics"),
        ),
        CapabilitySpec(
            capability_id="macro.taylor_rule",
            domain="macro",
            title="Taylor Rule Policy Rate Model",
            description="Compute implied policy rate via Taylor Rule variants for a country code.",
            parameters={
                "type": "object",
                "properties": {
                    "country_code": {"type": "string", "description": "Country code e.g. US, EA, JP, UK, CN"},
                    "variant": {"type": "string", "default": "classic"},
                },
                "required": ["country_code"],
            },
            handler=_macro_taylor_rule,
            tags=("macro", "taylor", "rule", "central bank", "policy"),
        ),
        CapabilitySpec(
            capability_id="macro.fomc_path",
            domain="macro",
            title="FOMC Implied Meeting Path",
            description="Compute market-implied Fed policy rate path across upcoming FOMC meetings.",
            parameters={
                "type": "object",
                "properties": {"num_meetings": {"type": "integer", "default": 6}},
            },
            handler=_macro_fomc_path,
            tags=("macro", "fomc", "fed", "cb", "policy", "ois"),
        ),
        CapabilitySpec(
            capability_id="macro.funding_stress",
            domain="macro",
            title="Funding Stress Composite",
            description="Retrieve the latest composite money-market and cross-asset funding stress indicator.",
            parameters={"type": "object", "properties": {}},
            handler=_macro_funding_stress,
            tags=("macro", "funding", "stress", "liquidity", "repo"),
        ),
    ]
    for spec in specs:
        registry.register(spec)
