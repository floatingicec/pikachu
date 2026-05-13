import pandas as pd
from src.risk.scenario_engine import TradeIdea, ScenarioShock
from src.risk.scenario_pricer import price_trade

def rank_trades(trades: list[TradeIdea], scenarios: list[ScenarioShock]) -> pd.DataFrame:
    """Rank trades by scenario Sharpe score"""
    results = []
    
    for trade in trades:
        result = price_trade(trade, scenarios)
        results.append({
            "Trade": trade.name,
            "E[P&L]": result.expected_pnl,
            "P&L Std": result.pnl_std,
            "Scenario Sharpe": result.scenario_sharpe,
            "Best Scenario": max(result.pnl_by_scenario, key=result.pnl_by_scenario.get),
            "_result": result
        })
    
    df = pd.DataFrame(results)
    df = df.sort_values("Scenario Sharpe", ascending=False).reset_index(drop=True)
    return df
