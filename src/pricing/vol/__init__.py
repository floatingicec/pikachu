# -*- coding: utf-8 -*-
"""Layer 2 Volatility & Generic Option Solvers Domain Package (``src.pricing.vol``)."""
from __future__ import annotations

import importlib
from typing import Any

_LAZY_MODULES = {
    "bimodal_event_vol": "src.pricing.bimodal_event_vol",
    "mc_fx_forward": "src.pricing.mc_fx_forward",
    "mc_options_pricer": "src.pricing.mc_options_pricer",
    "mc_price_paths": "src.pricing.mc_price_paths",
    "option_strategy_builder": "src.pricing.option_strategy_builder",
    "ql_opt": "src.pricing.ql_opt",
    "variance_calendar": "src.pricing.variance_calendar",
    "variance_swap": "src.pricing.variance_swap",
}

__all__ = list(_LAZY_MODULES.keys())


def __getattr__(name: str) -> Any:
    if name in _LAZY_MODULES:
        return importlib.import_module(_LAZY_MODULES[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
