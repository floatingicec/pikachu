# -*- coding: utf-8 -*-
"""Layer 2 -> Layer 3 Pricer Registry & Cross-Asset Book Valuation Dispatch."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from src.pricing.common.contracts import BaseInstrument, PricerProtocol, ValuationResult
from src.pricing.common.market_env import MarketEnvironment


class PricerRegistry:
    """Dispatches any ``BaseInstrument`` to its registered Layer 2 ``PricerProtocol``."""

    def __init__(self) -> None:
        self._by_kind: Dict[str, PricerProtocol] = {}

    def register(self, pricer: PricerProtocol) -> None:
        for kind in pricer.supported_kinds:
            self._by_kind[str(kind)] = pricer

    def supported_kinds(self) -> List[str]:
        return sorted(self._by_kind.keys())

    def price(self, instrument: BaseInstrument, env: MarketEnvironment) -> ValuationResult:
        pricer = self._by_kind.get(instrument.instrument_kind)
        if pricer is None:
            return ValuationResult.unavailable(
                instrument,
                reason=f"No pricer registered for instrument_kind={instrument.instrument_kind!r}",
                as_of_date=env.as_of_date,
                model_name="PricerRegistry",
            )
        return pricer.price(instrument, env)

    def price_book(
        self,
        instruments: Sequence[BaseInstrument],
        env: MarketEnvironment,
    ) -> List[ValuationResult]:
        return [self.price(inst, env) for inst in instruments]


_DEFAULT_REGISTRY: Optional[PricerRegistry] = None


def default_pricer_registry() -> PricerRegistry:
    """Return the singleton registry pre-loaded with Rates, FX, and Commodities adapters."""
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        from src.pricing.commodities.adapter import CommoditiesPricerAdapter
        from src.pricing.fx.adapter import FxPricerAdapter
        from src.pricing.rates.adapter import RatesPricerAdapter

        reg = PricerRegistry()
        reg.register(RatesPricerAdapter())
        reg.register(FxPricerAdapter())
        reg.register(CommoditiesPricerAdapter())
        _DEFAULT_REGISTRY = reg
    return _DEFAULT_REGISTRY


def price_instrument(
    instrument: BaseInstrument,
    env: MarketEnvironment,
    *,
    registry: Optional[PricerRegistry] = None,
) -> ValuationResult:
    """Convenience single-instrument dispatch across all asset classes."""
    return (registry or default_pricer_registry()).price(instrument, env)


def price_book(
    instruments: Sequence[BaseInstrument],
    env: MarketEnvironment,
    *,
    registry: Optional[PricerRegistry] = None,
) -> List[ValuationResult]:
    """Convenience cross-asset book valuation against one ``MarketEnvironment``."""
    return (registry or default_pricer_registry()).price_book(instruments, env)
