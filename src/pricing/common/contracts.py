# -*- coding: utf-8 -*-
"""Layer 1 Contracts: Typed Instruments, ValuationResult, and PricerProtocol.

Provides the shared, asset-agnostic contract layer so Layer 2 specialist engines
(Rates, FX, Commodities, Vol/Equities) plug cleanly into Layer 3 cross-asset
Scenario Stressing, Entropy Pooling, Greek/KRD P&L Attribution, and Backtesting
without rewriting existing pricer math.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import datetime as dt
import math
from typing import Any, Dict, FrozenSet, Optional, Protocol, runtime_checkable

from src.data.access.types import DataStatus


def _clean_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Typed Instrument Contracts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BaseInstrument:
    """Common header shared by all tradable instruments."""

    instrument_id: str
    asset_class: str = field(init=False, default="generic")
    instrument_kind: str = field(init=False, default="generic")


@dataclass(frozen=True)
class FxVanillaInstrument(BaseInstrument):
    pair: str
    strike: float
    tenor_months: int = 3
    is_call: bool = True
    notional: float = 1_000_000.0
    notional_ccy: Optional[str] = None  # Defaults to base currency
    asset_class: str = field(init=False, default="fx")
    instrument_kind: str = field(init=False, default="fx_vanilla")


@dataclass(frozen=True)
class FxDigitalInstrument(BaseInstrument):
    pair: str
    strike: float
    tenor_months: int = 3
    is_call: bool = True
    notional: float = 1_000_000.0
    payout_ccy: str = "quote"  # "quote" (domestic) or "base" (foreign)
    asset_class: str = field(init=False, default="fx")
    instrument_kind: str = field(init=False, default="fx_digital")


@dataclass(frozen=True)
class FxBarrierInstrument(BaseInstrument):
    pair: str
    strike: float
    barrier: float
    tenor_months: int = 3
    is_call: bool = True
    is_up: bool = True
    monitoring: str = "european"  # "european" (ERKO/EKO) or "continuous" (American RKO)
    notional: float = 1_000_000.0
    asset_class: str = field(init=False, default="fx")
    instrument_kind: str = field(init=False, default="fx_barrier")


@dataclass(frozen=True)
class FxTouchInstrument(BaseInstrument):
    pair: str
    barrier: float
    tenor_months: int = 3
    touch_type: str = "one_touch"  # "one_touch", "no_touch", "dnt"
    barrier_hi: Optional[float] = None  # Required for "dnt"
    payout_ccy: str = "quote"
    notional: float = 1_000_000.0
    asset_class: str = field(init=False, default="fx")
    instrument_kind: str = field(init=False, default="fx_touch")


@dataclass(frozen=True)
class FxDualDigitalInstrument(BaseInstrument):
    pair1: str
    pair2: str
    strike1: float
    strike2: float
    is_call1: bool = True
    is_call2: bool = False
    tenor_months: int = 3
    notional: float = 1_000_000.0  # USD payout notional
    rho_override: Optional[float] = None
    asset_class: str = field(init=False, default="fx")
    instrument_kind: str = field(init=False, default="fx_dual_digital")


@dataclass(frozen=True)
class InterestRateSwapInstrument(BaseInstrument):
    currency: str = "USD"
    maturity_years: int = 5
    fixed_rate: Optional[float] = None  # Decimal (e.g. 0.04) or None -> par swap
    notional: float = 10_000_000.0
    payer: bool = True
    curve_key: Optional[str] = None
    asset_class: str = field(init=False, default="rates")
    instrument_kind: str = field(init=False, default="irs")


@dataclass(frozen=True)
class CommodityFutureInstrument(BaseInstrument):
    symbol: str  # e.g. "GC", "CL", "HG", "SI"
    contract_index: int = 0  # 0 = front contract (1st generic)
    quantity: float = 1.0  # Signed contracts (+ long, - short)
    contract_multiplier: float = 100.0  # e.g. GC=100 oz, CL=1000 bbl
    entry_price: Optional[float] = None  # If None, valued at current mark (MTM=0)
    ccy: str = "USD"
    asset_class: str = field(init=False, default="commodities")
    instrument_kind: str = field(init=False, default="commodity_future")


@dataclass(frozen=True)
class CommodityOptionInstrument(BaseInstrument):
    symbol: str  # e.g. "GC", "CL", "HG"
    strike: float
    tenor_years: float = 0.25
    is_call: bool = True
    contract_index: int = 0
    quantity: float = 1.0
    contract_multiplier: float = 100.0
    vol_override: Optional[float] = None  # Decimal annualized vol
    ccy: str = "USD"
    asset_class: str = field(init=False, default="commodities")
    instrument_kind: str = field(init=False, default="commodity_option")


# ---------------------------------------------------------------------------
# Standard ValuationResult Envelope
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ValuationResult:
    """Standardized output envelope returned by every Layer 2 pricer."""

    instrument_id: str
    asset_class: str
    instrument_kind: str
    pv: float
    ccy: str
    pv_usd: float
    greeks: Dict[str, float] = field(default_factory=dict)
    status: DataStatus = DataStatus.VALID
    as_of_date: Optional[dt.date] = None
    model_name: str = ""
    diagnostics: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_valid(self) -> bool:
        return self.status in {DataStatus.VALID, DataStatus.DEGRADED} and math.isfinite(self.pv_usd)

    @classmethod
    def unavailable(
        cls,
        instrument: BaseInstrument,
        reason: str,
        *,
        ccy: str = "USD",
        as_of_date: Optional[dt.date] = None,
        model_name: str = "",
    ) -> "ValuationResult":
        return cls(
            instrument_id=instrument.instrument_id,
            asset_class=instrument.asset_class,
            instrument_kind=instrument.instrument_kind,
            pv=math.nan,
            ccy=ccy,
            pv_usd=math.nan,
            greeks={},
            status=DataStatus.UNAVAILABLE,
            as_of_date=as_of_date,
            model_name=model_name,
            diagnostics={"reason": reason},
        )

    def to_json_dict(self) -> Dict[str, Any]:
        """Strict JSON-safe dictionary (non-finite floats converted to None)."""
        safe_greeks = {k: _clean_float(v) for k, v in (self.greeks or {}).items()}
        safe_diag: Dict[str, Any] = {}
        for k, v in (self.diagnostics or {}).items():
            if isinstance(v, float):
                safe_diag[k] = _clean_float(v)
            elif isinstance(v, (dt.date, dt.datetime)):
                safe_diag[k] = v.isoformat()
            else:
                safe_diag[k] = v
        return {
            "instrument_id": self.instrument_id,
            "asset_class": self.asset_class,
            "instrument_kind": self.instrument_kind,
            "pv": _clean_float(self.pv),
            "ccy": self.ccy,
            "pv_usd": _clean_float(self.pv_usd),
            "greeks": safe_greeks,
            "status": self.status.value if isinstance(self.status, DataStatus) else str(self.status),
            "as_of_date": self.as_of_date.isoformat() if isinstance(self.as_of_date, dt.date) else None,
            "model_name": self.model_name,
            "diagnostics": safe_diag,
        }


# ---------------------------------------------------------------------------
# Layer 2 PricerProtocol
# ---------------------------------------------------------------------------


@runtime_checkable
class PricerProtocol(Protocol):
    """Minimal plug-and-play protocol implemented by all Layer 2 adapters."""

    asset_class: str
    supported_kinds: FrozenSet[str]

    def price(self, instrument: BaseInstrument, env: Any) -> ValuationResult:
        """Value ``instrument`` strictly against immutable ``env`` (MarketEnvironment)."""
        ...
