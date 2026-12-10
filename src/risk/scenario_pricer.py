import numpy as np
from src.risk.scenario_engine import TradeIdea, ScenarioShock, ScenarioResult

def price_trade(trade: TradeIdea, scenarios: list[ScenarioShock]) -> ScenarioResult:
    """Price a trade across all scenarios"""
    pnl_by_scenario = {}
    
    for scenario in scenarios:
        # Exact match first
        shock = scenario.shocks.get(trade.instrument, None)
        
        # Fallback mapping if not exact match
        if shock is None:
            if trade.asset_class == "equity":
                shock = scenario.shocks.get("SPX", 0.0)
            elif trade.asset_class == "fx":
                shock = scenario.shocks.get("EURUSD", 0.0)
            elif trade.asset_class == "rates":
                shock = scenario.shocks.get("US10Y_bps", 0.0)
            elif trade.asset_class == "commodity":
                shock = scenario.shocks.get("XAU", 0.0)
            elif trade.asset_class == "vol":
                shock = scenario.shocks.get("VIX_pts", 0.0)
            elif trade.asset_class == "credit":
                shock = scenario.shocks.get("HY_OAS_bps", 0.0)
            else:
                shock = 0.0
        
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
            # Blend delta-gamma response with intrinsic payoff convexity
            pct_pnl = opt_delta * rel_move + 0.5 * abs(rel_move) * intrinsic_shift
            pnl = direction * notional * pct_pnl * sensitivity
        elif trade.asset_class in ["fx", "equity", "commodity"]:
            pnl = direction * notional * (shock / 100.0) * sensitivity
        elif trade.asset_class == "vol":
            if sens_unit == "vega":
                # Dollar vega per 1 vol point
                pnl = direction * sensitivity * shock
            else:
                # VIX_pts shock scaled relative to base volatility level (default 20.0 pts)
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
        pnl_by_scenario[scenario.name] = float(pnl)
    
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
    
    result = ScenarioResult(
        trade=trade,
        pnl_by_scenario=pnl_by_scenario,
        expected_pnl=expected_pnl,
        pnl_std=pnl_std,
        scenario_sharpe=scenario_sharpe
    )
    return result
