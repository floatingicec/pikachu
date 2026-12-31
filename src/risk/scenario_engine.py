from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ScenarioShock:
    """Market scenario with shocks and probability"""
    name: str
    probability: float
    shocks: dict[str, float] = field(default_factory=dict)


@dataclass
class TradeIdea:
    """Trade candidate across asset classes.

    Sensitivity semantics by asset_class:
      - fx / equity / commodity: beta / delta multiplier (1.0 for linear spot).
      - rates / credit: Modified Duration when sensitivity_unit == 'duration' (default),
        or dollar DV01/CS01 per 1 bp when sensitivity_unit == 'dv01'.
      - vol: relative vol beta (scaled by VIX_pts / base_vol_level) when sensitivity_unit != 'vega',
        or dollar vega per 1 vol point when sensitivity_unit == 'vega'.
    """
    name: str
    instrument: str
    asset_class: str  # "fx" | "rates" | "equity" | "commodity" | "vol" | "credit"
    direction: float  # +1 long, -1 short
    notional: float
    sensitivity: float = 1.0  # 1.0 for spot; Modified Duration (default) or DV01 for rates/credit
    sensitivity_unit: str = "duration"  # "duration" | "dv01" | "vega" | "spot"
    instrument_type: str = "Spot"  # "Spot" | "Forward" | "Swap" | "Option"
    strike: Optional[float] = None
    expiry: Optional[str] = None
    option_type: Optional[str] = None  # "call" | "put"
    base_vol_level: float = 20.0


@dataclass
class ScenarioResult:
    """P&L results for a trade across scenarios"""
    trade: TradeIdea
    pnl_by_scenario: dict[str, float] = field(default_factory=dict)
    expected_pnl: float = 0.0
    pnl_std: float = 0.0
    scenario_sharpe: float = 0.0


PREDEFINED_SCENARIOS = [
    ScenarioShock(name="🇨🇳 China Hard Landing", probability=0.15, shocks={"USD_CNH": 5.0, "US2Y_bps": -70.0, "US10Y_bps": -50.0, "DFII10_bps": -25.0, "SPX": -15.0, "XAU": 10.0, "CL1": -18.0, "EURUSD": -2.0, "USDJPY": -2.0, "USDINR": 2.5, "USDKRW": 5.0, "VIX_pts": 10.0, "HY_OAS_bps": 120.0}),
    ScenarioShock(name="🏦 Fed Panic Easing", probability=0.20, shocks={"USD_CNH": -3.0, "US2Y_bps": -120.0, "US10Y_bps": -80.0, "DFII10_bps": -50.0, "SPX": 8.0, "XAU": 15.0, "CL1": 6.0, "EURUSD": 2.0, "USDJPY": -5.0, "USDINR": -1.5, "USDKRW": -3.0, "VIX_pts": -6.0, "HY_OAS_bps": -40.0}),
    ScenarioShock(name="🌍 Global Recession", probability=0.25, shocks={"USD_CNH": 2.0, "US2Y_bps": -140.0, "US10Y_bps": -100.0, "DFII10_bps": -45.0, "SPX": -20.0, "XAU": 12.0, "CL1": -25.0, "EURUSD": -1.0, "USDJPY": -3.0, "USDINR": 3.5, "USDKRW": 6.0, "VIX_pts": 16.0, "HY_OAS_bps": 220.0}),
    ScenarioShock(name="💥 FX Liquidity Crisis", probability=0.10, shocks={"USD_CNH": 8.0, "US2Y_bps": 50.0, "US10Y_bps": 30.0, "DFII10_bps": 45.0, "SPX": -25.0, "XAU": 20.0, "CL1": -12.0, "EURUSD": -5.0, "USDJPY": -2.0, "USDINR": 4.0, "USDKRW": 7.5, "VIX_pts": 22.0, "HY_OAS_bps": 300.0}),
    ScenarioShock(name="⚖️ Base Case / Consensus", probability=0.30, shocks={"USD_CNH": 0.0, "US2Y_bps": 0.0, "US10Y_bps": 0.0, "DFII10_bps": 0.0, "SPX": 0.0, "XAU": 0.0, "CL1": 0.0, "EURUSD": 0.0, "USDJPY": 0.0, "USDINR": 0.0, "USDKRW": 0.0, "VIX_pts": 0.0, "HY_OAS_bps": 0.0}),
]
