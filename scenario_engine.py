from dataclasses import dataclass, field

@dataclass
class ScenarioShock:
    """Market scenario with shocks and probability"""
    name: str
    probability: float
    shocks: dict[str, float] = field(default_factory=dict)

@dataclass
class TradeIdea:
    """Trade candidate across asset classes"""
    name: str
    instrument: str
    asset_class: str  # "fx" | "rates" | "equity" | "commodity"
    direction: float  # +1 long, -1 short
    notional: float
    sensitivity: float = 1.0  # 1.0 for spot; DV01 for rates

@dataclass
class ScenarioResult:
    """P&L results for a trade across scenarios"""
    trade: TradeIdea
    pnl_by_scenario: dict[str, float] = field(default_factory=dict)
    expected_pnl: float = 0.0
    pnl_std: float = 0.0
    scenario_sharpe: float = 0.0
