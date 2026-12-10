import pandas as pd
import numpy as np
import plotly.graph_objects as go
from loguru import logger
from typing import List, Dict, Any

try:
    from src.data import dao
except ImportError:
    bdp = None

AVAILABLE_STRATEGIES = [
    "Long Forward", "Short Forward", "Risk Reversal", "Call", "Put",
    "Binary Call", "Binary Put", "Call Spread", "Put Spread", "Call Fly",
    "Put Fly", "Call Spread Collar", "Put Spread Collar", "Call EKO",
    "Call EKI", "Put EKO", "Put EKI", "Binary Call Spread", "Binary Put Spread",
    "Covered Call", "Call KO", "Call KI", "Call WKO", "Call WKI",
    "Put KO", "Put KI", "Put WKO", "Put WKI", "Call Calendar Spread",
        "Put Calendar Spread", "Strangle", "Straddle", "Fly",
        "Digital Call", "Digital Put", "Dual Digital", "DNT", "Worst-Of Basket Digital", "Custom",
        "UBS Sample 1: 4m EURUSD Call Fly",
    "UBS Sample 2: 6M XAUUSD Digital Call KO",
    "UBS Sample 3: 3m Dual Digital AUDUSD/USDJPY",
    "UBS Sample 4: 3M USDCNH Call RKO",
    "UBS Sample 5: 3M USDKRW Call EKO"
]

def build_strategy(legs: List[Dict[str, Any]], validate: bool = True) -> Dict[str, Any]:
    """Combine N option legs with validation."""
    if validate:
        for leg in legs:
            strike = leg.get("strike", 100)
            if not isinstance(strike, (int, float)) or strike <= 0:
                logger.error(f"Invalid strike detected: {strike}")
                raise ValueError("Strike must be positive")
                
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

def compute_leg_payoff(leg: Dict[str, Any], spots: np.ndarray) -> np.ndarray:
    """Compute terminal payoff of a single leg across an array of spot prices."""
    qty = leg.get("quantity", 1) * (1 if leg.get("direction") == "buy" else -1)
    strike = leg.get("strike", 100)
    option_type = leg.get("type", "call").lower()
    barrier = leg.get("barrier", None)
    
    payoff = np.zeros_like(spots, dtype=float)
    
    if option_type == "call" or option_type == "call_ko" or option_type == "call_ki" or option_type == "call_eko" or option_type == "call_eki":
        payoff = np.maximum(spots - strike, 0.0)
    elif option_type == "put" or option_type == "put_ko" or option_type == "put_ki" or option_type == "put_eko" or option_type == "put_eki":
        payoff = np.maximum(strike - spots, 0.0)
    elif option_type == "dual_digital":
        strike1 = leg.get("strike1", 100)
        strike2 = leg.get("strike2", 100)
        payout = leg.get("payout", 100.0)
        payoff = np.where((spots >= strike1) & (spots >= strike2), payout, 0.0)
    elif option_type == "dnt":
        lower_bar = leg.get("lower_bar", 90)
        upper_bar = leg.get("upper_bar", 110)
        payout = leg.get("payout", 100.0)
        payoff = np.where((spots > lower_bar) & (spots < upper_bar), payout, 0.0)
    elif option_type == "digital_call_ko":
        payout = leg.get("payout", 100.0)
        payoff = np.where((spots >= strike) & (spots < barrier), payout, 0.0)
    elif option_type == "digital_call" or option_type == "binary_call":
        payout = leg.get("payout", 100.0)
        payoff = np.where(spots >= strike, payout, 0.0)
    elif option_type == "digital_put" or option_type == "binary_put":
        payout = leg.get("payout", 100.0)
        payoff = np.where(spots <= strike, payout, 0.0)
    elif option_type == "long_forward":
        payoff = spots - strike
    elif option_type == "short_forward":
        payoff = strike - spots
        
    # Apply barrier conditions for terminal payoff
    if barrier is not None:
        barrier_type = option_type.split("_")[-1] if "_" in option_type else ""
        if barrier_type in ["ko", "eko", "wko"]:
            if "call" in option_type:
                payoff = np.where(spots >= barrier, 0.0, payoff) # Up-and-out
            else:
                payoff = np.where(spots <= barrier, 0.0, payoff) # Down-and-out
        elif barrier_type in ["ki", "eki", "wki"]:
            if "call" in option_type:
                payoff = np.where(spots >= barrier, payoff, 0.0) # Up-and-in
            else:
                payoff = np.where(spots <= barrier, payoff, 0.0) # Down-and-in

    return payoff * qty

def compute_breakevens(strategy: Dict[str, Any]) -> List[float]:
    """Compute upside and downside breakeven levels analytically."""
    if not strategy.get("legs"):
        return [95.0, 105.0]
        
    spot_range = [0, 500] 
    spots = np.linspace(spot_range[0], spot_range[1], 5000)
    payoffs = np.zeros_like(spots)
    
    for leg in strategy["legs"]:
        payoffs += compute_leg_payoff(leg, spots)
    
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
    spots = np.linspace(spot_range[0], spot_range[1], 1000)
    payoffs = np.zeros_like(spots)
    
    for leg in strategy["legs"]:
        payoffs += compute_leg_payoff(leg, spots)
    
    net_premium = compute_net_premium(strategy)
    profit = payoffs - net_premium

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=spots, y=profit, mode='lines', name='Payoff at Expiry', line=dict(color='green', width=2)))
    fig.add_hline(y=0, line_dash="dash", line_color="gray")
    fig.update_layout(title="Strategy Payoff Profile", xaxis_title="Spot Price", yaxis_title="Profit / Loss")
    return fig

def preset_strategy(name: str, spot: float = None, ticker: str = None) -> List[Dict[str, Any]]:
    """Return legs for all 36 strategies based on standard heuristics."""
    if spot is None:
        spot = 100.0 # fallback

    # Common offsets for generic structuring
    OTM = 1.02
    ITM = 0.98
    FAR_OTM = 1.05
    FAR_ITM = 0.95
    BARRIER_UP = 1.08
    BARRIER_DN = 0.92

    legs = []

    # Vanilla / Outrights
    if name == "Long Forward":
        legs = [{"type": "long_forward", "direction": "buy", "strike": spot, "quantity": 1}]
    elif name == "Short Forward":
        legs = [{"type": "short_forward", "direction": "buy", "strike": spot, "quantity": 1}]
    elif name == "Call":
        legs = [{"type": "call", "direction": "buy", "strike": spot, "quantity": 1}]
    elif name == "Put":
        legs = [{"type": "put", "direction": "buy", "strike": spot, "quantity": 1}]

    # Spreads / Straddles
    elif name == "Call Spread":
        legs = [
            {"type": "call", "direction": "buy", "strike": spot, "quantity": 1},
            {"type": "call", "direction": "sell", "strike": spot * OTM, "quantity": 1}
        ]
    elif name == "Put Spread":
        legs = [
            {"type": "put", "direction": "buy", "strike": spot, "quantity": 1},
            {"type": "put", "direction": "sell", "strike": spot * ITM, "quantity": 1}
        ]
    elif name == "Strangle":
        legs = [
            {"type": "call", "direction": "buy", "strike": spot * OTM, "quantity": 1},
            {"type": "put", "direction": "buy", "strike": spot * ITM, "quantity": 1}
        ]
    elif name == "Straddle":
        legs = [
            {"type": "call", "direction": "buy", "strike": spot, "quantity": 1},
            {"type": "put", "direction": "buy", "strike": spot, "quantity": 1}
        ]
    elif name == "Risk Reversal":
        legs = [
            {"type": "call", "direction": "buy", "strike": spot * OTM, "quantity": 1},
            {"type": "put", "direction": "sell", "strike": spot * ITM, "quantity": 1}
        ]
    elif name == "Covered Call":
        legs = [
            {"type": "long_forward", "direction": "buy", "strike": spot, "quantity": 1},
            {"type": "call", "direction": "sell", "strike": spot * OTM, "quantity": 1}
        ]

    # Exotics / Knock-Outs
    elif name == "Call KO":
        legs = [{"type": "call_ko", "direction": "buy", "strike": spot, "barrier": spot * BARRIER_UP, "quantity": 1}]
    elif name == "Call KI":
        legs = [{"type": "call_ki", "direction": "buy", "strike": spot, "barrier": spot * BARRIER_UP, "quantity": 1}]
    elif name == "Put KO":
        legs = [{"type": "put_ko", "direction": "buy", "strike": spot, "barrier": spot * BARRIER_DN, "quantity": 1}]
    elif name == "Put KI":
        legs = [{"type": "put_ki", "direction": "buy", "strike": spot, "barrier": spot * BARRIER_DN, "quantity": 1}]
    elif name in ["Call WKO", "Call EKO"]:
        legs = [{"type": "call_eko", "direction": "buy", "strike": spot, "barrier": spot * BARRIER_UP, "quantity": 1}]
    elif name in ["Call WKI", "Call EKI"]:
        legs = [{"type": "call_eki", "direction": "buy", "strike": spot, "barrier": spot * BARRIER_UP, "quantity": 1}]
    elif name in ["Put WKO", "Put EKO"]:
        legs = [{"type": "put_eko", "direction": "buy", "strike": spot, "barrier": spot * BARRIER_DN, "quantity": 1}]
    elif name in ["Put WKI", "Put EKI"]:
        legs = [{"type": "put_eki", "direction": "buy", "strike": spot, "barrier": spot * BARRIER_DN, "quantity": 1}]

    # Digitals
    elif name in ["Digital Call", "Binary Call"]:
        legs = [{"type": "digital_call", "direction": "buy", "strike": spot, "payout": 100.0, "quantity": 1}]
    elif name in ["Digital Put", "Binary Put"]:
        legs = [{"type": "digital_put", "direction": "buy", "strike": spot, "payout": 100.0, "quantity": 1}]
    elif name == "Binary Call Spread":
        legs = [
            {"type": "digital_call", "direction": "buy", "strike": spot, "payout": 100.0, "quantity": 1},
            {"type": "digital_call", "direction": "sell", "strike": spot * OTM, "payout": 100.0, "quantity": 1}
        ]
    elif name == "Binary Put Spread":
        legs = [
            {"type": "digital_put", "direction": "buy", "strike": spot, "payout": 100.0, "quantity": 1},
            {"type": "digital_put", "direction": "sell", "strike": spot * ITM, "payout": 100.0, "quantity": 1}
        ]
    elif name == "UBS Sample 1: 4m EURUSD Call Fly":
        legs = [
            {"type": "call", "direction": "buy", "strike": 1.15, "quantity": 1},
            {"type": "call", "direction": "sell", "strike": 1.1637, "quantity": 2},
            {"type": "call", "direction": "buy", "strike": 1.1882, "quantity": 1}
        ]
    elif name == "UBS Sample 2: 6M XAUUSD Digital Call KO":
        legs = [{"type": "digital_call_ko", "direction": "buy", "strike": 4100.0, "barrier": 4520.0, "quantity": 1, "payout": 100.0}]
    elif name == "UBS Sample 3: 3m Dual Digital AUDUSD/USDJPY":
        legs = [{"type": "dual_digital", "direction": "buy", "strike1": 0.7096, "strike2": 164.85, "quantity": 1, "payout": 100.0}]
    elif name == "UBS Sample 4: 3M USDCNH Call RKO":
        legs = [{"type": "call_ko", "direction": "buy", "strike": 6.7299, "barrier": 6.8780, "quantity": 1}]
    elif name == "UBS Sample 5: 3M USDKRW Call EKO":
        legs = [{"type": "call_eko", "direction": "buy", "strike": 1495.73, "barrier": 1548.94, "quantity": 1}]
    elif name == "Worst-Of Basket Digital":
        legs = [{"type": "digital_call", "direction": "buy", "strike": spot, "payout": 100.0, "quantity": 1}]

    # Complex (Flies, Collars, Calendar)
    elif name in ["Call Fly", "Fly"]:
        legs = [
            {"type": "call", "direction": "buy", "strike": spot * ITM, "quantity": 1},
            {"type": "call", "direction": "sell", "strike": spot, "quantity": 2},
            {"type": "call", "direction": "buy", "strike": spot * OTM, "quantity": 1}
        ]
    elif name == "Put Fly":
        legs = [
            {"type": "put", "direction": "buy", "strike": spot * ITM, "quantity": 1},
            {"type": "put", "direction": "sell", "strike": spot, "quantity": 2},
            {"type": "put", "direction": "buy", "strike": spot * OTM, "quantity": 1}
        ]
    elif name == "Call Spread Collar":
        legs = [
            {"type": "call", "direction": "sell", "strike": spot * OTM, "quantity": 1},
            {"type": "put", "direction": "buy", "strike": spot * ITM, "quantity": 1},
            {"type": "put", "direction": "sell", "strike": spot * FAR_ITM, "quantity": 1}
        ]
    elif name == "Put Spread Collar":
        legs = [
            {"type": "put", "direction": "sell", "strike": spot * ITM, "quantity": 1},
            {"type": "call", "direction": "buy", "strike": spot * OTM, "quantity": 1},
            {"type": "call", "direction": "sell", "strike": spot * FAR_OTM, "quantity": 1}
        ]
    elif name in ["Call Calendar Spread", "Put Calendar Spread"]:
        opt_type = "call" if "Call" in name else "put"
        legs = [
            {"type": opt_type, "direction": "sell", "strike": spot, "quantity": 1, "expiry_offset": "short"},
            {"type": opt_type, "direction": "buy", "strike": spot, "quantity": 1, "expiry_offset": "long"}
        ]
    
    return legs
