# -*- coding: utf-8 -*-
"""FX and Volatility domain capabilities (9 DAO-first engines)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict

from src.core.capabilities.registry import (
    CapabilityRegistry,
    CapabilitySpec,
    extract_close_series,
    format_df_markdown,
    format_kv_markdown,
    parse_csv_or_list,
)


def _fx_carry_model(args: Dict[str, Any]) -> str:
    from src.analytics.engines.fx_carry_engine import FXCarryEngine

    df = FXCarryEngine.fetch_latest_fx_carry(lookback_days=int(args.get("lookback_days", 365)))
    return format_df_markdown(df, title="FX Carry Model")


def _fx_forward_scanner(args: Dict[str, Any]) -> str:
    from src.analytics.engines.fx_points_engine import FXPointsEngine

    pair = str(args["pair"]).strip().upper()
    res = FXPointsEngine().get_forward_scanner_analysis(
        pair,
        shock_spot_pct=float(args.get("shock_spot_pct", 0.0)),
        shock_rate_bps=int(args.get("shock_rate_bps", 0)),
        imply_leg=str(args.get("imply_leg", "quote")),
    )
    if not res:
        return f"DataStatus.UNAVAILABLE: No forward scanner result for {pair}."
    summary = {k: v for k, v in res.items() if not hasattr(v, "empty")}
    return format_kv_markdown(f"FX Forward Scanner ({pair})", summary)


def _fx_forward_cip(args: Dict[str, Any]) -> str:
    from src.pricing.fx_forward_pricer import FXForwardPricer

    pair = str(args.get("pair", "USDJPY")).strip().upper()
    spot = float(args["spot"])
    r_base = float(args["r_base"])
    r_quote = float(args["r_quote"])
    tenor_years = float(args["tenor_years"])
    fwd = FXForwardPricer.cip_theoretical_forward(
        spot, r_base, r_quote, tenor_years, pair=pair
    )
    pts = FXForwardPricer.outright_to_points(spot, fwd, pair)
    pip = FXForwardPricer.pip_scale(pair)
    return format_kv_markdown(
        f"FX CIP Forward ({pair})",
        {
            "Spot": spot,
            "Forward Outright": round(float(fwd), 6),
            "Forward Points": round(float(pts), 4),
            "Pip Scale": pip,
            "r_base": r_base,
            "r_quote": r_quote,
            "Tenor (Years)": tenor_years,
        },
    )


def _fx_cfets_index(args: Dict[str, Any]) -> str:
    from src.analytics.engines.cfets_engine import CFETSEngine

    raw = CFETSEngine.fetch_raw_prices(allow_ingest=False)
    if raw is None or getattr(raw, "empty", True):
        return "DataStatus.UNAVAILABLE: No CFETS basket FX prices in DAO."
    piv = CFETSEngine.pivot_and_convert(raw)
    idx = CFETSEngine.compute_cfets_index(piv)
    if idx is None or getattr(idx, "empty", True):
        return "DataStatus.UNAVAILABLE: CFETS index series could not be computed."
    tail = idx.dropna().tail(int(args.get("tail_rows", 10)))
    return format_kv_markdown(
        "CFETS RMB Index",
        {
            "Latest Date": str(tail.index[-1])[:10],
            "Latest Index": round(float(tail.iloc[-1]), 4),
            "Min (window)": round(float(tail.min()), 4),
            "Max (window)": round(float(tail.max()), 4),
            "Observations": int(len(idx.dropna())),
        },
    )


def _fx_trade_scanner(args: Dict[str, Any]) -> str:
    from src.analytics.engines.fx_scanner_engine import FXScannerEngine

    res = FXScannerEngine().run_fx_scan(
        max_staleness_hours=float(args.get("max_staleness_hours", 24.0)),
        risk_budget_usd=float(args.get("risk_budget_usd", 1000.0)),
    )
    if res is None:
        return "DataStatus.UNAVAILABLE: FX trade scanner returned no result."
    if isinstance(res, dict):
        return format_kv_markdown("FX Trade Scanner", res)
    trades = getattr(res, "trades", None) or getattr(res, "candidates", None)
    if trades is not None:
        return format_df_markdown(trades, title="FX Trade Scanner Candidates")
    return format_kv_markdown("FX Trade Scanner", vars(res))


def _vol_dnt_pricer(args: Dict[str, Any]) -> str:
    from src.pricing.ql_opt import price_dnt_option

    res = price_dnt_option(
        spot=float(args["spot"]),
        lower_barrier=float(args["lower_barrier"]),
        upper_barrier=float(args["upper_barrier"]),
        rd=float(args["rd"]),
        rf=float(args["rf"]),
        vol=float(args["vol"]),
        tau=float(args["tau"]),
        notional=float(args.get("notional", 10_000_000.0)),
        rr25=args.get("rr25"),
        bf25=args.get("bf25"),
    )
    return format_kv_markdown(
        "Double No-Touch (DNT) Option",
        {
            "Price": res.get("price"),
            "Premium Pct": res.get("premium_pct"),
            "Survival Prob": res.get("survival_prob"),
            "VV Adjustment": res.get("vv_adjustment"),
            "Delta": res.get("delta"),
            "Gamma": res.get("gamma"),
            "Vega": res.get("vega"),
            "Theta": res.get("theta"),
        },
    )


def _vol_gk_smile(args: Dict[str, Any]) -> str:
    import QuantLib as ql
    from src.pricing.ql_opt import ql_opt

    val_date = ql.Date.todaysDate()
    expiry = val_date + int(args["expiry_days"])
    res = ql_opt.calibrate_gk_smile(
        spot=float(args["spot"]),
        expiry=expiry,
        val_date=val_date,
        rf_rate=float(args["rf_rate"]),
        div_yield=float(args["div_yield"]),
        atm_vol=float(args["atm_vol"]),
        rr25=float(args["rr25"]),
        bf25=float(args["bf25"]),
        rr10=args.get("rr10"),
        bf10=args.get("bf10"),
        delta_type=str(args.get("delta_type", "spot")),
    )
    return format_kv_markdown(
        "Garman-Kohlhagen FX Vol Smile",
        {
            "convention": res.get("convention"),
            "delta_type": res.get("delta_type"),
            "k_atm": res.get("k_atm"),
            "k_25p": res.get("k_25p"),
            "k_25c": res.get("k_25c"),
            "vol_atm": res.get("vol_atm"),
            "vol_25p": res.get("vol_25p"),
            "vol_25c": res.get("vol_25c"),
            "strangle_price_error": res.get("strangle_price_error"),
        },
    )


def _vol_fx_term_structure(args: Dict[str, Any]) -> str:
    from src.analytics.engines.fxvol_engine import FxVolEngine

    pairs = parse_csv_or_list(args.get("pairs", "EURUSD,USDJPY,GBPUSD,AUDUSD"))
    df = FxVolEngine.compute_term_structure_cross_section(
        pairs=pairs, lookback_years=float(args.get("lookback_years", 1.0))
    )
    return format_df_markdown(df, title="FX Vol Term Structure Cross-Section")


def _vol_hmm_regime(args: Dict[str, Any]) -> str:
    import numpy as np
    from src.data import unified_dao
    from src.risk.cross_asset_vol import detect_vol_regime

    symbol = str(args["symbol"]).strip().upper()
    days = int(args.get("days", 252))
    end_d = date.today()
    start_d = end_d - timedelta(days=max(60, days))
    res = unified_dao.market.ensure_history(
        [symbol], start_date=start_d, end_date=end_d, fields=("close_price",), allow_ingest=True
    )
    df = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", res)
    prices = extract_close_series(df, symbol)
    rets = np.log(prices / prices.shift(1)).dropna()
    rv = (rets.rolling(21).std() * (252.0 ** 0.5)).dropna()
    if len(rv) < 20:
        return f"DataStatus.UNAVAILABLE: Insufficient return history ({len(rv)} pts) for HMM vol regime on {symbol}."
    regimes = detect_vol_regime(rv, method=str(args.get("method", "hmm")))
    if regimes is None or regimes.empty:
        return f"DataStatus.UNAVAILABLE: HMM vol regime detection returned empty for {symbol}."
    return format_kv_markdown(
        f"Vol Regime ({symbol})",
        {
            "Current Regime": regimes.iloc[-1],
            "Latest 21d RV": round(float(rv.iloc[-1]), 4),
            "Observations": int(len(regimes)),
            "Method": str(args.get("method", "hmm")),
        },
    )


def register_fx_vol_capabilities(registry: CapabilityRegistry) -> None:
    """Register the 9 FX and Volatility capabilities."""
    specs = [
        CapabilitySpec(
            capability_id="fx.carry_model",
            domain="fx",
            title="FX Carry Model",
            description="Fetch latest G10/EM FX carry, vol, and carry-to-vol ratios via FXCarryEngine.",
            parameters={
                "type": "object",
                "properties": {"lookback_days": {"type": "integer", "default": 365, "description": "Lookback window in calendar days"}},
            },
            handler=_fx_carry_model,
            tags=("fx", "carry", "yield", "g10", "em"),
        ),
        CapabilitySpec(
            capability_id="fx.forward_scanner",
            domain="fx",
            title="FX Forward Scanner",
            description="Analyze FX forward points curve, spot/rate shocks, and turn pricing for a pair.",
            parameters={
                "type": "object",
                "properties": {
                    "pair": {"type": "string", "description": "FX pair e.g. USDJPY"},
                    "shock_spot_pct": {"type": "number", "default": 0.0, "description": "Spot shock in %"},
                    "shock_rate_bps": {"type": "integer", "default": 0, "description": "Rate shock in bps"},
                    "imply_leg": {"type": "string", "default": "quote", "description": "'quote' or 'base'"},
                },
                "required": ["pair"],
            },
            handler=_fx_forward_scanner,
            tags=("fx", "forward", "points", "turn", "scanner"),
        ),
        CapabilitySpec(
            capability_id="fx.forward_cip",
            domain="fx",
            title="FX CIP Theoretical Forward Pricer",
            description="Compute Covered Interest Parity (CIP) theoretical FX outright forward and forward points.",
            parameters={
                "type": "object",
                "properties": {
                    "pair": {"type": "string", "default": "USDJPY", "description": "Currency pair"},
                    "spot": {"type": "number", "description": "Spot FX rate"},
                    "r_base": {"type": "number", "description": "Base currency rate (decimal)"},
                    "r_quote": {"type": "number", "description": "Quote currency rate (decimal)"},
                    "tenor_years": {"type": "number", "description": "Tenor in years (e.g. 0.25 for 3M)"},
                },
                "required": ["spot", "r_base", "r_quote", "tenor_years"],
            },
            handler=_fx_forward_cip,
            tags=("fx", "cip", "forward", "points", "pricer"),
        ),
        CapabilitySpec(
            capability_id="fx.cfets_index",
            domain="fx",
            title="CFETS RMB Basket Index",
            description="Compute the CFETS CNY basket index from governed DAO FX rates.",
            parameters={
                "type": "object",
                "properties": {"tail_rows": {"type": "integer", "default": 10, "description": "Trailing days window"}},
            },
            handler=_fx_cfets_index,
            tags=("fx", "cfets", "cny", "cnh", "china", "basket"),
        ),
        CapabilitySpec(
            capability_id="fx.trade_scanner",
            domain="fx",
            title="FX Relative-Value Trade Scanner",
            description="Run cross-pair FX trade scanner with staleness checks and risk-budget sizing.",
            parameters={
                "type": "object",
                "properties": {
                    "max_staleness_hours": {"type": "number", "default": 24.0},
                    "risk_budget_usd": {"type": "number", "default": 1000.0},
                },
            },
            handler=_fx_trade_scanner,
            tags=("fx", "scanner", "zscore", "signals", "rv"),
        ),
        CapabilitySpec(
            capability_id="vol.dnt_pricer",
            domain="vol",
            title="Double No-Touch (DNT) Barrier Option Pricer",
            description="Price an FX Double No-Touch barrier option with Vanna-Volga adjustment and Greeks.",
            parameters={
                "type": "object",
                "properties": {
                    "spot": {"type": "number"},
                    "lower_barrier": {"type": "number"},
                    "upper_barrier": {"type": "number"},
                    "rd": {"type": "number", "description": "Domestic rate"},
                    "rf": {"type": "number", "description": "Foreign rate"},
                    "vol": {"type": "number", "description": "ATM volatility (decimal)"},
                    "tau": {"type": "number", "description": "Time to expiry in years"},
                    "notional": {"type": "number", "default": 10000000.0},
                    "rr25": {"type": "number", "description": "Optional 25d risk reversal"},
                    "bf25": {"type": "number", "description": "Optional 25d butterfly"},
                },
                "required": ["spot", "lower_barrier", "upper_barrier", "rd", "rf", "vol", "tau"],
            },
            handler=_vol_dnt_pricer,
            tags=("vol", "dnt", "barrier", "exotic", "option", "pricer"),
        ),
        CapabilitySpec(
            capability_id="vol.gk_smile",
            domain="vol",
            title="Garman-Kohlhagen FX Vol Smile Calibrator",
            description="Calibrate 25d/10d FX volatility smile strikes and vols using QuantLib Garman-Kohlhagen.",
            parameters={
                "type": "object",
                "properties": {
                    "spot": {"type": "number"},
                    "expiry_days": {"type": "integer", "description": "Days to expiry"},
                    "rf_rate": {"type": "number", "description": "Domestic risk-free rate (decimal)"},
                    "div_yield": {"type": "number", "description": "Foreign rate / dividend yield (decimal)"},
                    "atm_vol": {"type": "number", "description": "ATM vol (decimal)"},
                    "rr25": {"type": "number", "description": "25d risk reversal (decimal)"},
                    "bf25": {"type": "number", "description": "25d butterfly (decimal)"},
                    "rr10": {"type": "number"},
                    "bf10": {"type": "number"},
                    "delta_type": {"type": "string", "default": "spot"},
                },
                "required": ["spot", "expiry_days", "rf_rate", "div_yield", "atm_vol", "rr25", "bf25"],
            },
            handler=_vol_gk_smile,
            tags=("vol", "smile", "gk", "garman", "kohlhagen", "rr25", "bf25"),
        ),
        CapabilitySpec(
            capability_id="vol.fx_term_structure",
            domain="vol",
            title="FX Vol Term Structure Cross-Section",
            description="Compute cross-sectional implied volatility term structure across FX pairs.",
            parameters={
                "type": "object",
                "properties": {
                    "pairs": {"type": "string", "default": "EURUSD,USDJPY,GBPUSD,AUDUSD", "description": "Comma-separated FX pairs"},
                    "lookback_years": {"type": "number", "default": 1.0},
                },
            },
            handler=_vol_fx_term_structure,
            tags=("vol", "term", "structure", "fx", "iv"),
        ),
        CapabilitySpec(
            capability_id="vol.hmm_regime",
            domain="vol",
            title="HMM Volatility Regime Detector",
            description="Detect current volatility regime (HMM or percentile) on a DAO market series.",
            parameters={
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Asset ticker e.g. EURUSD or SPX Index"},
                    "days": {"type": "integer", "default": 252},
                    "method": {"type": "string", "default": "hmm"},
                },
                "required": ["symbol"],
            },
            handler=_vol_hmm_regime,
            tags=("vol", "hmm", "regime", "clustering"),
        ),
    ]
    for spec in specs:
        registry.register(spec)
