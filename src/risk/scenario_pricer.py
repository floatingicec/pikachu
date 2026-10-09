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

        if trade.asset_class in ["fx", "equity", "commodity"]:
            pnl = direction * notional * (shock / 100.0) * sensitivity
        elif trade.asset_class == "rates":
            pnl = direction * sensitivity * shock * notional / 10000.0
        else:
            pnl = 0.0
        
        if not np.isfinite(pnl):
            pnl = 0.0
        pnl_by_scenario[scenario.name] = float(pnl)
    
    pnls = np.array(list(pnl_by_scenario.values()))
    probs = np.array([s.probability for s in scenarios])
    
    expected_pnl = np.sum(probs * pnls)
    pnl_std = np.sqrt(np.sum(probs * (pnls - expected_pnl) ** 2))
    scenario_sharpe = expected_pnl / pnl_std if pnl_std > 0 else 0.0
    
    result = ScenarioResult(
        trade=trade,
        pnl_by_scenario=pnl_by_scenario,
        expected_pnl=expected_pnl,
        pnl_std=pnl_std,
        scenario_sharpe=scenario_sharpe
    )
    return result
