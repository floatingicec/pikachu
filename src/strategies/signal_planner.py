# -*- coding: utf-8 -*-
"""
Signal Planner — Bridge from Quant Signals to Scenario Planner
Converts active Signals into TradeIdea objects for scenario optimization.
"""

import logging
from pathlib import Path
import sys

_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if _PROJECT_ROOT not in sys.path:
    sys.path.append(_PROJECT_ROOT)

from typing import List
from src.risk.scenario_engine import TradeIdea
from src.strategies.signal_engine import Signal

logger = logging.getLogger(__name__)

# Asset class mapping
ASSET_CLASS_MAP = {
    "EURUSD": "fx", "USDJPY": "fx", "GBPUSD": "fx", "AUDUSD": "fx", "NZDUSD": "fx",
    "USDCAD": "fx", "USDCHF": "fx", "USDSGD": "fx", "USDHKD": "fx", "USDKRW": "fx",
    "USDCNY": "fx", "USDINR": "fx", "USDIDR": "fx", "USDMYR": "fx", "USDTHB": "fx", "USDPHP": "fx",
    "USDCNH": "fx", "USDMXN": "fx", "DXY": "fx",
    "HSI Index": "equity", "NKY Index": "equity", "KOSPI Index": "equity", 
    "ASX200 Index": "equity", "SPX Index": "equity", "SPX": "equity",
    "XAUUSD": "commodity", "XAGUSD": "commodity", "CL1 Comdty": "commodity",
    "Gold": "commodity", "Silver": "commodity", "Crude Oil": "commodity", "Copper": "commodity",
    "US 10Y": "rates", "US 2Y": "rates",
}

# Typical notional for signal-based trades (in USD mn)
DEFAULT_NOTIONAL = 10.0  # PM can override

# Typical DV01/sensitivity estimates per asset class for rates impact
SENSITIVITY_MAP = {
    "fx": 1.0,        # spot sensitivity
    "equity": 1.0,   # spot sensitivity
    "commodity": 1.0,
}


def signal_to_trade_idea(signal: Signal, notional: float = None) -> TradeIdea:
    """
    Convert a Signal into a TradeIdea for the Scenario Planner.
    """
    if notional is None:
        notional = DEFAULT_NOTIONAL

    asset_class = ASSET_CLASS_MAP.get(signal.asset, "fx")
    sensitivity = SENSITIVITY_MAP.get(asset_class, 1.0)

    direction = 1.0 if signal.direction == "long" else -1.0

    # Construct trade name
    name = f"{signal.asset} {signal.direction.upper()} ({signal.strategy})"

    return TradeIdea(
        name=name,
        instrument=signal.asset,
        asset_class=asset_class,
        direction=direction,
        notional=notional,
        sensitivity=sensitivity,
    )


def signals_to_trade_ideas(signals: List[Signal], notional: float = None) -> List[TradeIdea]:
    """
    Convert a list of Signals into TradeIdea objects.
    Used by the Signal → Scenario Planner push button.
    """
    return [signal_to_trade_idea(s, notional) for s in signals]


def filter_signals_by_confidence(signals: List[Signal], min_confidence: float = 0.6) -> List[Signal]:
    """Filter signals by confidence threshold before pushing to Scenario Planner."""
    return [s for s in signals if s.confidence >= min_confidence]


if __name__ == "__main__":
    from src.strategies.signal_engine import Signal, generate_signals

    print("=== Signal Planner Test ===")
    signals = generate_signals(min_confidence=0.6)
    print(f"Generated {len(signals)} signals")

    trade_ideas = signals_to_trade_ideas(signals[:5])
    print(f"\nConverted to {len(trade_ideas)} trade ideas:")
    for ti in trade_ideas:
        print(f"  {ti.name} | dir={ti.direction} | notional={ti.notional}mn | class={ti.asset_class}")