from abc import ABC, abstractmethod
import datetime as dt
import logging
import time
from typing import Any, Dict, List, Optional

from src.pricing.valuation_result import (
    ValuationResult,
    ValuationStatus,
    audit_valuation_result,
    compute_inputs_hash,
    make_error_result,
    make_unavailable_result,
)

logger = logging.getLogger(__name__)

class EngineNotReadyError(Exception):
    """Exception raised when an engine is asked to compute without sufficient data."""
    def __init__(self, missing_fields: List[str]):
        self.missing_fields = missing_fields
        super().__init__(f"Engine missing required data fields: {missing_fields}")

class BaseQuantLibEngine(ABC):
    """
    Base class for all QuantLib-powered pricing engines.
    Enforces a stateful data collection and validation lifecycle.
    """
    def __init__(self):
        self._data: Dict[str, Any] = {}
    
    @property
    @abstractmethod
    def required_fields(self) -> List[str]:
        """Subclasses must define a list of strictly required data keys."""
        pass
        
    def add_data(self, key: str, value: Any):
        """Feed data into the engine."""
        self._data[key] = value
        
    def add_data_dict(self, data_dict: Dict[str, Any]):
        """Feed multiple data points at once."""
        self._data.update(data_dict)
        
    def get_data(self, key: str, default: Any = None) -> Any:
        """Retrieve data from the engine."""
        return self._data.get(key, default)
        
    def get_missing_data(self) -> List[str]:
        """Returns a list of required fields that have not been provided yet."""
        return [f for f in self.required_fields if f not in self._data or self._data[f] is None]
        
    def is_ready(self) -> bool:
        """Returns True if all required data has been provided."""
        return len(self.get_missing_data()) == 0
        
    def _validate_ready(self):
        """Raises EngineNotReadyError if missing data."""
        missing = self.get_missing_data()
        if missing:
            raise EngineNotReadyError(missing)
            
    @abstractmethod
    def price(self) -> dict:
        """
        The main computation method. 
        Subclasses MUST call self._validate_ready() as their first instruction.
        """
        pass

    @staticmethod
    def _extract_greeks(raw: Dict[str, Any]) -> Dict[str, float]:
        greek_keys = ("delta", "gamma", "vega", "theta", "rho", "dv01", "annuity")
        out: Dict[str, float] = {}
        for key in greek_keys:
            val = raw.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                out[key] = float(val)
        return out

    def _build_ok_result(
        self,
        raw: Dict[str, Any],
        *,
        ccy: str,
        base_currency: str,
        fx_rate_to_base: Optional[float],
        val_date: Optional[dt.date],
        inputs_hash: str,
        elapsed_ms: float,
    ) -> ValuationResult[Dict[str, Any]]:
        pv_raw = next((raw[k] for k in ("npv", "premium", "present_value") if raw.get(k) is not None), None)
        pv_val = float(pv_raw) if pv_raw is not None else None
        status = ValuationStatus.OK if pv_val is not None else ValuationStatus.ERROR
        msg = "" if pv_val is not None else "Missing present value in engine output."
        result = ValuationResult[Dict[str, Any]](
            status=status,
            value=raw,
            present_value=pv_val,
            currency=str(raw.get("currency") or ccy).upper(),
            base_currency=base_currency,
            fx_rate_to_base=fx_rate_to_base,
            greeks=self._extract_greeks(raw),
            pricing_model=str(raw.get("engine") or type(self).__name__),
            valuation_date=val_date,
            inputs_hash=inputs_hash,
            execution_time_ms=elapsed_ms,
            message=msg,
        )
        return audit_valuation_result(result)

    def price_result(
        self,
        *,
        base_currency: str = "USD",
        fx_rate_to_base: Optional[float] = None,
    ) -> ValuationResult[Dict[str, Any]]:
        """Execute ``price()`` and return a canonical audited ``ValuationResult``."""
        t0 = time.perf_counter()
        ccy = str(self.get_data("currency") or "USD").upper()
        val_date_raw = self.get_data("valuation_date", None)
        val_date = (
            val_date_raw.date()
            if isinstance(val_date_raw, dt.datetime)
            else (val_date_raw if isinstance(val_date_raw, dt.date) else None)
        )
        inputs_hash = compute_inputs_hash(self._data)
        common = {
            "pricing_model": type(self).__name__,
            "currency": ccy,
            "base_currency": base_currency,
            "valuation_date": val_date,
            "inputs_hash": inputs_hash,
        }
        try:
            raw = self.price()
        except EngineNotReadyError as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return make_unavailable_result(str(exc), execution_time_ms=elapsed, **common)
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return make_error_result(str(exc), execution_time_ms=elapsed, **common)
        elapsed = (time.perf_counter() - t0) * 1000.0
        return self._build_ok_result(
            raw,
            ccy=ccy,
            base_currency=base_currency,
            fx_rate_to_base=fx_rate_to_base,
            val_date=val_date,
            inputs_hash=inputs_hash,
            elapsed_ms=elapsed,
        )
