# -*- coding: utf-8 -*-
"""Layer 2 Quantitative Rates Domain Package (``src.pricing.rates``).

Preserves all original direct exports while exposing flat legacy rates pricers
and ``RatesPricerAdapter`` lazily via PEP 562 to prevent circular imports.
"""
from __future__ import annotations

import importlib
from typing import Any

from src.pricing.rates.butterfly_engine import ButterflyEngine, ButterflyMetric
from src.pricing.rates.em_rates_factor_model import EMRatesFactorModelEngine, FactorModelResult
from src.pricing.rates.inr_liquidity_engine import INRFixingOpportunity, INRLiquidityEngine
from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine, RolldownOpportunity

_LAZY_MODULES = {
    "bond_rv": "src.pricing.bond_rv",
    "inflation_engine": "src.pricing.inflation_engine",
    "ir_curves": "src.pricing.ir_curves",
    "ql_rates": "src.pricing.ql_rates",
    "swap_pricer": "src.pricing.swap_pricer",
    "swaption_pricer": "src.pricing.swaption_pricer",
}

_LAZY_ATTRS = {
    "RatesPricerAdapter": ("src.pricing.rates.adapter", "RatesPricerAdapter"),
    "SingaporeRatesEngine": ("src.pricing.rates.singapore_rates_engine", "SingaporeRatesEngine"),
}

__all__ = [
    "ButterflyEngine",
    "ButterflyMetric",
    "EMRatesFactorModelEngine",
    "FactorModelResult",
    "INRFixingOpportunity",
    "INRLiquidityEngine",
    "RatesPricerAdapter",
    "RolldownMatrixEngine",
    "RolldownOpportunity",
    "SingaporeRatesEngine",
    "bond_rv",
    "inflation_engine",
    "ir_curves",
    "ql_rates",
    "swap_pricer",
    "swaption_pricer",
]


def __getattr__(name: str) -> Any:
    if name in _LAZY_MODULES:
        return importlib.import_module(_LAZY_MODULES[name])
    if name in _LAZY_ATTRS:
        mod_path, attr = _LAZY_ATTRS[name]
        return getattr(importlib.import_module(mod_path), attr)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
