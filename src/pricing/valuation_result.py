"""Canonical institutional ValuationResult contract and freshness/audit helpers.

Single source of truth reconciling docs/05_reference/ValuationResult_Interface.md
and docs/05_reference/API_CONTRACTS.md.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from enum import Enum
from typing import Any, Dict, Generic, List, Mapping, Optional, Tuple, TypeVar
from uuid import uuid4

from loguru import logger as audit_logger
from pydantic import BaseModel, ConfigDict, Field, model_validator

T = TypeVar("T")

DEFAULT_MAX_USABLE_AGE_SECONDS: float = 86_400.0


class ValuationStatus(str, Enum):
    """Canonical lifecycle status for quantitative valuations."""

    OK = "OK"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"
    ERROR = "ERROR"


class ValuationResult(BaseModel, Generic[T]):
    """Unified typed valuation response with base-currency conversion & audit trail."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    status: ValuationStatus
    value: Optional[T] = None
    present_value: Optional[float] = None
    currency: str = "USD"
    base_currency: str = "USD"
    fx_rate_to_base: Optional[float] = None
    present_value_base: Optional[float] = None
    clean_value: Optional[float] = None
    accrued_value: Optional[float] = None
    greeks: Dict[str, float] = Field(default_factory=dict)
    pricing_model: str = ""
    valuation_date: Optional[dt.date] = None
    as_of_cutoff: Optional[dt.datetime] = None
    inputs_hash: str = ""
    execution_time_ms: float = 0.0
    trace_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    message: str = ""
    warnings: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _reconcile_base_currency_pv(self) -> "ValuationResult[T]":
        self.currency = str(self.currency or "USD").strip().upper()
        self.base_currency = str(self.base_currency or "USD").strip().upper()
        if self.fx_rate_to_base is None and self.currency == self.base_currency:
            self.fx_rate_to_base = 1.0
        if (
            self.present_value_base is None
            and self.present_value is not None
            and self.fx_rate_to_base is not None
        ):
            self.present_value_base = float(self.present_value) * float(
                self.fx_rate_to_base
            )
        return self

    def is_valid(self) -> bool:
        """Return True iff status is OK and a numeric present_value is present."""
        return self.status == ValuationStatus.OK and self.present_value is not None


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (dt.datetime, dt.date)):
        return obj.isoformat()
    if hasattr(obj, "item") and callable(obj.item):
        return obj.item()
    return repr(obj)


def compute_inputs_hash(inputs: Mapping[str, Any]) -> str:
    """Return a deterministic 16-character SHA-256 hex digest of valuation inputs."""
    canonical = json.dumps(
        dict(inputs),
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _ensure_utc(ts: dt.datetime) -> dt.datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)


def validate_freshness(
    data_timestamp: Optional[dt.datetime],
    *,
    reference_time: Optional[dt.datetime] = None,
    max_age_seconds: float = DEFAULT_MAX_USABLE_AGE_SECONDS,
) -> Tuple[ValuationStatus, str]:
    """Validate market-input freshness against contract max_usable_age_seconds (default 24h)."""
    if data_timestamp is None:
        return ValuationStatus.UNAVAILABLE, "Missing market data ingestion timestamp."
    ref = _ensure_utc(reference_time or dt.datetime.now(dt.timezone.utc))
    age_sec = (ref - _ensure_utc(data_timestamp)).total_seconds()
    if age_sec > float(max_age_seconds):
        return (
            ValuationStatus.STALE,
            f"Market data stale: age {age_sec:.1f}s exceeds limit {max_age_seconds:.1f}s.",
        )
    return ValuationStatus.OK, ""


def audit_valuation_result(result: ValuationResult[T]) -> ValuationResult[T]:
    """Emit standardized loguru warning for any non-OK valuation status."""
    if result.status != ValuationStatus.OK:
        audit_logger.warning(
            "Valuation failure: {} | Trace: {} | Details: {}",
            result.status.value,
            result.trace_id,
            result.message or "; ".join(result.warnings),
        )
    return result


def _make_non_ok_result(
    status: ValuationStatus,
    message: str,
    *,
    pricing_model: str = "",
    currency: str = "USD",
    base_currency: str = "USD",
    valuation_date: Optional[dt.date] = None,
    inputs_hash: str = "",
    execution_time_ms: float = 0.0,
    warnings: Optional[List[str]] = None,
) -> ValuationResult[Any]:
    result: ValuationResult[Any] = ValuationResult(
        status=status,
        value=None,
        present_value=None,
        currency=currency,
        base_currency=base_currency,
        pricing_model=pricing_model,
        valuation_date=valuation_date,
        inputs_hash=inputs_hash,
        execution_time_ms=execution_time_ms,
        message=message,
        warnings=list(warnings or []),
    )
    return audit_valuation_result(result)


def make_unavailable_result(
    message: str,
    *,
    pricing_model: str = "",
    currency: str = "USD",
    base_currency: str = "USD",
    valuation_date: Optional[dt.date] = None,
    inputs_hash: str = "",
    execution_time_ms: float = 0.0,
    warnings: Optional[List[str]] = None,
) -> ValuationResult[Any]:
    """Construct and audit an UNAVAILABLE ValuationResult."""
    return _make_non_ok_result(
        ValuationStatus.UNAVAILABLE,
        message,
        pricing_model=pricing_model,
        currency=currency,
        base_currency=base_currency,
        valuation_date=valuation_date,
        inputs_hash=inputs_hash,
        execution_time_ms=execution_time_ms,
        warnings=warnings,
    )


def make_stale_result(
    message: str,
    *,
    pricing_model: str = "",
    currency: str = "USD",
    base_currency: str = "USD",
    valuation_date: Optional[dt.date] = None,
    inputs_hash: str = "",
    execution_time_ms: float = 0.0,
    warnings: Optional[List[str]] = None,
) -> ValuationResult[Any]:
    """Construct and audit a STALE ValuationResult."""
    return _make_non_ok_result(
        ValuationStatus.STALE,
        message,
        pricing_model=pricing_model,
        currency=currency,
        base_currency=base_currency,
        valuation_date=valuation_date,
        inputs_hash=inputs_hash,
        execution_time_ms=execution_time_ms,
        warnings=warnings,
    )


def make_error_result(
    message: str,
    *,
    pricing_model: str = "",
    currency: str = "USD",
    base_currency: str = "USD",
    valuation_date: Optional[dt.date] = None,
    inputs_hash: str = "",
    execution_time_ms: float = 0.0,
    warnings: Optional[List[str]] = None,
) -> ValuationResult[Any]:
    """Construct and audit an ERROR ValuationResult."""
    return _make_non_ok_result(
        ValuationStatus.ERROR,
        message,
        pricing_model=pricing_model,
        currency=currency,
        base_currency=base_currency,
        valuation_date=valuation_date,
        inputs_hash=inputs_hash,
        execution_time_ms=execution_time_ms,
        warnings=warnings,
    )
