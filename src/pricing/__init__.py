# -*- coding: utf-8 -*-
"""Pikachu 3-Layer Quantitative Pricing Package (``src.pricing``).

Layer 1: ``src.pricing.common``  — MarketEnvironment, ValuationResult, PricerProtocol,
                                   JointCalendar FX dates, No-Arb checker, Greek P&L Attribution.
Layer 2: ``src.pricing.{rates, fx, commodities, vol}`` — Specialist domain engines + thin adapters.
Layer 3: ``src.pricing.registry`` — Cross-asset dispatch (``price_instrument``, ``price_book``)
                                   and multi-scenario revaluation (``compute_book_scenario_pnl``).
"""
from __future__ import annotations

import importlib
from typing import Any

from src.pricing.fx_forward_pricer import FXForwardPricer

_LAZY_ATTRS = {
    "MarketEnvironment": ("src.pricing.common.market_env", "MarketEnvironment"),
    "ValuationResult": ("src.pricing.common.contracts", "ValuationResult"),
    "PricerProtocol": ("src.pricing.common.contracts", "PricerProtocol"),
    "PricerRegistry": ("src.pricing.registry", "PricerRegistry"),
    "default_pricer_registry": ("src.pricing.registry", "default_pricer_registry"),
    "price_instrument": ("src.pricing.registry", "price_instrument"),
    "price_book": ("src.pricing.registry", "price_book"),
    "compute_greek_pnl_attribution": ("src.pricing.common.pnl_attribution", "compute_greek_pnl_attribution"),
    "compute_book_scenario_pnl": ("src.pricing.common.pnl_attribution", "compute_book_scenario_pnl"),
    "validate_vol_surface_arbitrage": ("src.pricing.common.vol_arbitrage", "validate_vol_surface_arbitrage"),
    "fx_value_dates": ("src.pricing.common.calendars", "fx_value_dates"),
}

__all__ = ["FXForwardPricer", *list(_LAZY_ATTRS.keys())]


def __getattr__(name: str) -> Any:
    if name in _LAZY_ATTRS:
        mod_path, attr = _LAZY_ATTRS[name]
        return getattr(importlib.import_module(mod_path), attr)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
