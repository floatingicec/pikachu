import numpy as np
from src.risk.scenario_engine import TradeIdea, ScenarioShock, ScenarioResult

def price_trade(trade: TradeIdea, scenarios: list[ScenarioShock]) -> ScenarioResult:
    """Price a trade across all scenarios"""
    pnl_by_scenario = {}
    
    for scenario in scenarios:
        shock = scenario.shocks.get(trade.instrument, 0.0)
        
        if trade.asset_class in ["fx", "equity", "commodity"]:
            pnl = trade.direction * trade.notional * shock
        elif trade.asset_class == "rates":
            pnl = trade.direction * trade.sensitivity * shock * trade.notional / 10000
        else:
            pnl = 0.0
        
        pnl_by_scenario[scenario.name] = pnl
    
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
