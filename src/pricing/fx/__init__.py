# -*- coding: utf-8 -*-
"""Layer 2 FX & Exotics Domain Package (``src.pricing.fx``).

Provides clean lazy domain imports over Pikachu's verified FX modules
without breaking legacy file paths or tests.
"""
from __future__ import annotations

import importlib
from typing import Any

from src.pricing.fx.adapter import FxPricerAdapter

_LAZY_MODULES = {
    "bfix": "src.pricing.bfix_engine",
    "carry": "src.pricing.fx_carry_model",
    "dual_digital": "src.pricing.fx_dual_digital_pricer",
    "exotics_grid": "src.pricing.fx_exotics_grid_engine",
    "forwards": "src.pricing.fx_forward_pricer",
    "options_scanner": "src.pricing.options_scanner",
    "sabr_slv": "src.pricing.fx_sabr_slv_pricer",
    "vanna_volga": "src.pricing.vanna_volga_exotics",
}

__all__ = ["FxPricerAdapter", *list(_LAZY_MODULES.keys())]


def __getattr__(name: str) -> Any:
    if name in _LAZY_MODULES:
        return importlib.import_module(_LAZY_MODULES[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
