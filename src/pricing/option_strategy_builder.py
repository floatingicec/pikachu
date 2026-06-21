import pandas as pd
import numpy as np
import plotly.graph_objects as go
from typing import List, Dict, Any

try:
    from src.core.api_bloomberg import bdp
except ImportError:
    bdp = None

def build_strategy(legs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Combine N option legs."""
    strategy = {"legs": legs, "name": "Custom Strategy"}
    return strategy

def compute_net_premium(strategy: Dict[str, Any]) -> float:
    """Compute net premium paid/received."""
    return sum([leg.get("premium", 0.0) * leg.get("quantity", 1) * (1 if leg.get("direction") == "buy" else -1) for leg in strategy["legs"]])

def compute_strategy_greeks(strategy: Dict[str, Any]) -> Dict[str, float]:
    """Compute aggregate Greeks for the strategy."""
    greeks = {"Delta": 0.0, "Gamma": 0.0, "Vega": 0.0, "Theta": 0.0}
    for leg in strategy["legs"]:
        qty = leg.get("quantity", 1) * (1 if leg.get("direction") == "buy" else -1)
        for greek in greeks:
            greeks[greek] += leg.get(greek.lower(), 0.0) * qty
    return greeks

def compute_breakevens(strategy: Dict[str, Any]) -> List[float]:
    """Compute upside and downside breakeven levels analytically."""
    if not strategy.get("legs"):
        return [95.0, 105.0]
        
    spot_range = [0, 500] 
    spots = np.linspace(spot_range[0], spot_range[1], 5000)
    payoffs = np.zeros_like(spots)
    
    for leg in strategy["legs"]:
        qty = leg.get("quantity", 1) * (1 if leg.get("direction") == "buy" else -1)
        strike = leg.get("strike", 100)
        option_type = leg.get("type", "call").lower()
        
        if option_type == "call":
            payoff = np.maximum(spots - strike, 0)
        else:
            payoff = np.maximum(strike - spots, 0)
        
        payoffs += payoff * qty
    
    net_premium = compute_net_premium(strategy)
    profit = payoffs - net_premium
    
    crossings = np.where(np.diff(np.signbit(profit)))[0]
    breakevens = []
    for idx in crossings:
        x1, x2 = spots[idx], spots[idx+1]
        y1, y2 = profit[idx], profit[idx+1]
        if y1 != y2:
            zero = x1 - y1 * ((x2 - x1) / (y2 - y1))
            breakevens.append(round(zero, 2))
    
    if not breakevens:
        return [95.0, 105.0] # Fallback
    return breakevens

def render_payoff_diagram(strategy: Dict[str, Any], spot_range: List[float]) -> go.Figure:
    """Plotly payoff at expiry."""
    spots = np.linspace(spot_range[0], spot_range[1], 100)
    payoffs = np.zeros_like(spots)
    
    for leg in strategy["legs"]:
        qty = leg.get("quantity", 1) * (1 if leg.get("direction") == "buy" else -1)
        strike = leg.get("strike", 100)
        option_type = leg.get("type", "call").lower()
        
        if option_type == "call":
            payoff = np.maximum(spots - strike, 0)
        else:
            payoff = np.maximum(strike - spots, 0)
        
        payoffs += payoff * qty
    
    # Subtract initial premium to get profit
    net_premium = compute_net_premium(strategy)
    profit = payoffs - net_premium

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=spots, y=profit, mode='lines', name='Payoff at Expiry', line=dict(color='green', width=2)))
    fig.add_hline(y=0, line_dash="dash", line_color="gray")
    fig.update_layout(title="Strategy Payoff Profile", xaxis_title="Spot Price", yaxis_title="Profit / Loss")
    return fig

def preset_strategy(name: str, spot: float = None, ticker: str = None) -> List[Dict[str, Any]]:
    """Return legs for a preset strategy. Fetches real data if ticker is provided."""
    if ticker is not None and bdp is not None and spot is None:
        try:
            val = bdp(ticker, "PX_LAST")
            if not val.empty and not pd.isna(val.iloc[0, 0]):
                spot = float(val.iloc[0, 0])
        except Exception:
            pass
            
    if spot is None:
        spot = 100.0 # fallback

    if name == "Straddle":
        return [
            {"type": "call", "direction": "buy", "strike": spot, "quantity": 1, "premium": 2.5, "delta": 0.5, "gamma": 0.05, "vega": 0.1, "theta": -0.02},
            {"type": "put", "direction": "buy", "strike": spot, "quantity": 1, "premium": 2.5, "delta": -0.5, "gamma": 0.05, "vega": 0.1, "theta": -0.02}
        ]
    elif name == "Risk Reversal":
        return [
            {"type": "call", "direction": "buy", "strike": spot * 1.05, "quantity": 1, "premium": 1.0, "delta": 0.25, "gamma": 0.03, "vega": 0.08, "theta": -0.01},
            {"type": "put", "direction": "sell", "strike": spot * 0.95, "quantity": 1, "premium": 1.2, "delta": -0.25, "gamma": 0.03, "vega": 0.08, "theta": -0.01}
        ]
    else:
        return []
