# -*- coding: utf-8 -*-
"""Layer 1 Shared Quantitative Kernel (``src.pricing.common``)."""
from src.pricing.common.calendars import (
    fx_value_dates,
    get_currency_calendar,
    get_fx_joint_calendar,
    split_fx_pair,
)
from src.pricing.common.contracts import (
    BaseInstrument,
    CommodityFutureInstrument,
    CommodityOptionInstrument,
    FxBarrierInstrument,
    FxDigitalInstrument,
    FxDualDigitalInstrument,
    FxTouchInstrument,
    FxVanillaInstrument,
    InterestRateSwapInstrument,
    PricerProtocol,
    ValuationResult,
)
from src.pricing.common.market_env import CCY_CURVE_PRIORITY, MarketEnvironment
from src.pricing.common.pnl_attribution import (
    GreekPnLAttribution,
    compute_book_scenario_pnl,
    compute_greek_pnl_attribution,
)
from src.pricing.common.ql_context import (
    get_ql_eval_lock,
    ql_eval_context,
    to_ql_date,
)
from src.pricing.common.vol_arbitrage import (
    NoArbReport,
    check_smile_butterfly_arbitrage,
    check_surface_calendar_arbitrage,
    validate_vol_surface_arbitrage,
)

__all__ = [
    "BaseInstrument",
    "CCY_CURVE_PRIORITY",
    "CommodityFutureInstrument",
    "CommodityOptionInstrument",
    "FxBarrierInstrument",
    "FxDigitalInstrument",
    "FxDualDigitalInstrument",
    "FxTouchInstrument",
    "FxVanillaInstrument",
    "GreekPnLAttribution",
    "InterestRateSwapInstrument",
    "MarketEnvironment",
    "NoArbReport",
    "PricerProtocol",
    "ValuationResult",
    "check_smile_butterfly_arbitrage",
    "check_surface_calendar_arbitrage",
    "compute_book_scenario_pnl",
    "compute_greek_pnl_attribution",
    "fx_value_dates",
    "get_currency_calendar",
    "get_fx_joint_calendar",
    "get_ql_eval_lock",
    "ql_eval_context",
    "split_fx_pair",
    "to_ql_date",
    "validate_vol_surface_arbitrage",
]
