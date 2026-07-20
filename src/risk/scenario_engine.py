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

PREDEFINED_SCENARIOS = [
    ScenarioShock(name="🇨🇳 China Hard Landing", probability=0.15, shocks={"USD_CNH": 5.0, "US10Y_bps": -50.0, "SPX": -15.0, "XAU": 10.0, "EURUSD": 0.0, "USDJPY": 0.0}),
    ScenarioShock(name="🏦 Fed Panic Easing", probability=0.20, shocks={"USD_CNH": -3.0, "US10Y_bps": -80.0, "SPX": 8.0, "XAU": 15.0, "EURUSD": 2.0, "USDJPY": -5.0}),
    ScenarioShock(name="🌍 Global Recession", probability=0.25, shocks={"USD_CNH": 2.0, "US10Y_bps": -100.0, "SPX": -20.0, "XAU": 12.0, "EURUSD": -1.0, "USDJPY": -3.0}),
    ScenarioShock(name="💥 FX Liquidity Crisis", probability=0.10, shocks={"USD_CNH": 8.0, "US10Y_bps": 30.0, "SPX": -25.0, "XAU": 20.0, "EURUSD": -5.0, "USDJPY": -2.0}),
]
