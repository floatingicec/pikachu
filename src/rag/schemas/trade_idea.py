"""
Quantitative Trade Normalisation Schema.
Translates free-text trade ideas into structured priceable objects backed by the project's unified DAO.
"""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


TradeAssetClass = Literal[
    "Rates Curve",
    "Rates Outrights",
    "Rates Fly",
    "FX Spot",
    "FX Vol / Options",
    "Cross-Currency",
    "Inflation / TIPS",
    "Credit",
    "Equities",
    "Commodities",
    "Money Markets",
]

TradeDirection = Literal[
    "steepener",
    "flattener",
    "long",
    "short",
    "pay",
    "receive",
    "buy",
    "sell",
    "box",
    "fly",
    "neutral",
]

TradeUnit = Literal[
    "bp",
    "%",
    "px",
    "vol",
    "c",
    "ticks",
    "ratio",
]

TradeQuoteConvention = Literal[
    "yield",
    "price",
    "spread",
    "volatility",
    "delta",
    "index",
    "basis",
]


class TradeNormalisation(BaseModel):
    """
    Normalised representation of an institutional trade recommendation.
    Enables automatic mapping into DAO pricing expressions and mark-to-market
    performance tracking against market curves loaded through the project's Unified DAO.
    """
    asset_class: TradeAssetClass = Field(
        ..., description="Standardized trade asset class category"
    )
    instrument_label: str = Field(
        ..., description="Clear human-readable financial instrument label e.g. 'USD 2s10s' or 'EURUSD Spot'"
    )
    dao_symbols: List[str] = Field(
        default_factory=list, description="Canonical underlying market symbols queried through Unified DAO"
    )
    pricing_expression: Optional[str] = Field(
        None, description="Algebraic formula over DAO symbols for mark-to-market valuation (e.g. 'USD_SOFR_10Y - USD_SOFR_2Y')"
    )
    direction: TradeDirection = Field(
        ..., description="Trade stance/direction e.g. 'steepener', 'flattener', 'pay', 'receive'"
    )
    sign: int = Field(
        ..., description="+1 if rising curve/price level is profitable, -1 if falling level is profitable"
    )
    entry: Optional[float] = Field(
        None, description="Recommended entry level in specified unit"
    )
    target: Optional[float] = Field(
        None, description="Take-profit target level in specified unit"
    )
    stop: Optional[float] = Field(
        None, description="Stop-loss level in specified unit"
    )
    dealer_current: Optional[float] = Field(
        None, description="Market level referenced by the dealer at publication time"
    )
    unit: Optional[TradeUnit] = Field(
        None, description="Unit of quotation ('bp', '%', 'px', 'vol')"
    )
    quote_convention: Optional[TradeQuoteConvention] = Field(
        None, description="Quotation convention used by the dealer"
    )
    priceable_claim: bool = Field(
        default=True, description="Whether this trade has enough structure to be live-priced against market curves"
    )
    confidence: float = Field(
        default=1.0, ge=0.0, le=1.0, description="Extraction confidence score from 0.0 to 1.0"
    )
    rationale: Optional[str] = Field(
        None, description="Key macro or quantitative rationale stated for the trade"
    )
    time_horizon: Optional[str] = Field(
        None, description="Expected trade horizon e.g. '1M', '3M', 'tactical (2W)', 'strategic'"
    )
