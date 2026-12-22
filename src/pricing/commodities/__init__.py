# -*- coding: utf-8 -*-
"""Layer 2 Commodities Domain Package (``src.pricing.commodities``)."""
from __future__ import annotations

import importlib
from typing import Any

from src.pricing.commodities.adapter import CommoditiesPricerAdapter

_LAZY_MODULES = {
    "futures_curve": "src.pricing.futures_curve",
    "commodity_spreads": "src.pricing.commodity_spreads",
    "precious_metals": "src.pricing.precious_metals",
}

__all__ = [
    "CommoditiesPricerAdapter",
    "commodity_spreads",
    "futures_curve",
    "precious_metals",
]


def __getattr__(name: str) -> Any:
    if name in _LAZY_MODULES:
        return importlib.import_module(_LAZY_MODULES[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
