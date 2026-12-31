import numpy as np
from src.risk.scenario_engine import TradeIdea, ScenarioShock, ScenarioResult

_INSTRUMENT_ALIASES: dict[str, str] = {
    # Rates
    "US10Y": "US10Y_bps",
    "USGG10YR": "US10Y_bps",
    "USGG10YR INDEX": "US10Y_bps",
    "USOSFR10 CURNCY": "US10Y_bps",
    "USSW10 CURNCY": "US10Y_bps",
    "US2Y": "US2Y_bps",
    "USGG2YR": "US2Y_bps",
    "USGG2YR INDEX": "US2Y_bps",
    "USOSFR2 CURNCY": "US2Y_bps",
    "DFII10": "DFII10_bps",
    "TIPS10Y": "DFII10_bps",
    "US10Y_REAL": "DFII10_bps",
    "GTII10": "DFII10_bps",
    "GTII10 GOVT": "DFII10_bps",
    # FX
    "USDCNH": "USD_CNH",
    "USD/CNH": "USD_CNH",
    "USDCNH CURNCY": "USD_CNH",
    "EUR/USD": "EURUSD",
    "EURUSD CURNCY": "EURUSD",
    "USD/JPY": "USDJPY",
    "USDJPY CURNCY": "USDJPY",
    "USD/INR": "USDINR",
    "USDINR CURNCY": "USDINR",
    "USD/KRW": "USDKRW",
    "USDKRW CURNCY": "USDKRW",
    # Commodities
    "GOLD": "XAU",
    "XAUUSD": "XAU",
    "XAU CURNCY": "XAU",
    "GC1": "XAU",
    "GC1 COMDTY": "XAU",
    "WTI": "CL1",
    "CRUDE": "CL1",
    "CL1 COMDTY": "CL1",
    "CO1 COMDTY": "CL1",
    # Equities / Vol / Credit
    "SPX INDEX": "SPX",
    "SPY": "SPX",
    "ES1 INDEX": "SPX",
    "VIX": "VIX_pts",
    "VIX INDEX": "VIX_pts",
    "HY_OAS": "HY_OAS_bps",
    "HY OAS": "HY_OAS_bps",
    "CDX_HY": "HY_OAS_bps",
}


def resolve_shock_key(instrument: str, shocks: dict[str, float]) -> str | None:
    """Resolve an instrument strictly to a matching shock key (zero cross-asset substitution)."""
    if not shocks or not instrument:
        return None
    if instrument in shocks:
        return instrument
    clean_upper = str(instrument).strip().upper()
    lower_map = {str(k).strip().upper(): k for k in shocks.keys()}
    if clean_upper in lower_map:
        return lower_map[clean_upper]
    alias = _INSTRUMENT_ALIASES.get(clean_upper)
    if alias and alias in shocks:
        return alias
    if alias and alias.upper() in lower_map:
        return lower_map[alias.upper()]
    return None


def price_trade(trade: TradeIdea, scenarios: list[ScenarioShock]) -> ScenarioResult:
    """Price a trade across all scenarios (fails closed to 0.0 on unmapped instruments)."""
    pnl_by_scenario: dict[str, float] = {}

    for idx, scenario in enumerate(scenarios):
        resolved_key = resolve_shock_key(trade.instrument, scenario.shocks)
        shock = scenario.shocks.get(resolved_key, 0.0) if resolved_key is not None else 0.0

        try:
            shock = float(shock)
            if not np.isfinite(shock):
                shock = 0.0
        except (ValueError, TypeError):
            shock = 0.0

        direction = float(trade.direction) if np.isfinite(trade.direction) else 0.0
        notional = float(trade.notional) if np.isfinite(trade.notional) else 0.0
        sensitivity = float(trade.sensitivity) if np.isfinite(trade.sensitivity) else 1.0
        sens_unit = str(getattr(trade, "sensitivity_unit", "duration") or "duration").strip().lower()
        inst_type = str(getattr(trade, "instrument_type", "Spot") or "Spot").strip().lower()

        if inst_type == "option":
            # Option scenario stress using delta-adjusted shock with nonlinear payoff floor for long options
            opt_type = str(getattr(trade, "option_type", "call") or "call").strip().lower()
            rel_move = shock / 100.0
            opt_delta = 0.5 if opt_type.startswith("c") else -0.5
            intrinsic_shift = max(rel_move, 0.0) if opt_type.startswith("c") else max(-rel_move, 0.0)
            pct_pnl = opt_delta * rel_move + 0.5 * abs(rel_move) * intrinsic_shift
            pnl = direction * notional * pct_pnl * sensitivity
        elif trade.asset_class in ["fx", "equity", "commodity"]:
            pnl = direction * notional * (shock / 100.0) * sensitivity
        elif trade.asset_class == "vol":
            if sens_unit == "vega":
                pnl = direction * sensitivity * shock
            else:
                base_vol = max(float(getattr(trade, "base_vol_level", 20.0) or 20.0), 1.0)
                pnl = direction * notional * (shock / base_vol) * sensitivity
        elif trade.asset_class == "rates":
            # Falling yields (<0 bps) generate POSITIVE P&L for long duration / receive-fixed (+1)
            if sens_unit == "dv01":
                pnl = -direction * sensitivity * shock
            else:
                pnl = -direction * sensitivity * shock * notional / 10000.0
        elif trade.asset_class == "credit":
            # Widening credit spreads (>0 bps) hurt long credit exposure
            if sens_unit == "dv01":
                pnl = -direction * sensitivity * shock
            else:
                pnl = -direction * sensitivity * shock * notional / 10000.0
        else:
            pnl = 0.0

        if not np.isfinite(pnl):
            pnl = 0.0
        key = scenario.name if scenario.name not in pnl_by_scenario else f"{scenario.name} (#{idx + 1})"
        pnl_by_scenario[key] = float(pnl)

    pnls = np.array(list(pnl_by_scenario.values()), dtype=float)
    probs = np.array([max(float(s.probability), 0.0) for s in scenarios], dtype=float)
    prob_sum = float(np.sum(probs))
    if prob_sum > 0.0 and abs(prob_sum - 1.0) > 1e-9:
        probs = probs / prob_sum
    elif prob_sum <= 0.0 and len(probs) > 0:
        probs = np.full(len(probs), 1.0 / len(probs), dtype=float)

    expected_pnl = float(np.sum(probs * pnls)) if len(pnls) > 0 else 0.0
    pnl_std = float(np.sqrt(max(0.0, float(np.sum(probs * (pnls - expected_pnl) ** 2))))) if len(pnls) > 0 else 0.0
    scenario_sharpe = expected_pnl / pnl_std if pnl_std > 0 else 0.0

    return ScenarioResult(
        trade=trade,
        pnl_by_scenario=pnl_by_scenario,
        expected_pnl=expected_pnl,
        pnl_std=pnl_std,
        scenario_sharpe=scenario_sharpe,
    )
