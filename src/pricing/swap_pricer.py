from __future__ import annotations

import datetime
import logging
import math
import time
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from src.analytics.engines.base_ql_engine import EngineNotReadyError
from src.analytics.engines.swap_pricing_engine import SwapPricingEngine, normalize_rate
from src.data import dao
from src.pricing.rates.live_curve_loader import fetch_currency_rate_pillars
from src.pricing.valuation_result import (
    ValuationResult,
    ValuationStatus,
    audit_valuation_result,
    compute_inputs_hash,
    make_error_result,
    make_unavailable_result,
)

logger = logging.getLogger(__name__)
bdp = None

_BBG_PAR_TICKERS: Dict[str, str] = {
    "USD": "USOSFR{m} Curncy",
    "EUR": "EUSA{m} Curncy",
    "GBP": "BPSWS{m} Curncy",
}

_PAR_RATE_TICKERS: Dict[str, List[str]] = {
    "USD": ["USOSFR{m} Curncy", "USSW{m} Curncy", "USGG{m}YR Index"],
    "EUR": ["EUSA{m} Curncy", "EESWE{m} Curncy", "GECU{m}Y Index"],
    "GBP": ["BPSWS{m} Curncy", "BP00{m:02d}M Index"],
    "SGD": ["SDSOA{m} Curncy"],
    "KRW": ["KWSW{m} Curncy"],
    "JPY": ["JYSOA{m} Curncy"],
    "CNH": ["CCSWNI{m} Curncy"],
    "HKD": ["HDSW{m} Curncy"],
    "THB": ["THBOS{m} Curncy"],
    "INR": ["INSO{m} Curncy", "GINB{m}YR Index"],
}


class _QuantLibSwapEngineAdapter:
    """Adapter around SwapPricingEngine exposing price_swap(..., payer=payer)."""

    def price_swap(
        self,
        notional: float,
        fixed_rate: float,
        maturity_years: int,
        discount_rate: Optional[float] = None,
        currency: str = "USD",
        payer: bool = True,
        valuation_date: Optional[datetime.date] = None,
        rate_unit: str = "decimal",
        swap_type: Optional[str] = None,
        discount_curve_handle=None,
        forecast_curve_handle=None,
        par_curve: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        engine = SwapPricingEngine()
        engine.add_data("notional", notional)
        engine.add_data("fixed_rate", fixed_rate)
        engine.add_data("maturity_years", maturity_years)
        engine.add_data("currency", currency)
        engine.add_data("payer", bool(payer))
        engine.add_data("rate_unit", rate_unit)
        if discount_rate is not None:
            engine.add_data("discount_rate", discount_rate)
        if valuation_date is not None:
            engine.add_data("valuation_date", valuation_date)
        if swap_type is not None:
            engine.add_data("swap_type", swap_type)
        if discount_curve_handle is not None:
            engine.add_data("discount_curve_handle", discount_curve_handle)
        if forecast_curve_handle is not None:
            engine.add_data("forecast_curve_handle", forecast_curve_handle)
        if par_curve is not None:
            engine.add_data("par_curve", par_curve)
        return engine.price()


def _extract_history_rate(
    data_access: Any, symbol: str, start: datetime.date, end: datetime.date
) -> Optional[float]:
    try:
        try:
            res_m = data_access.market.history(
                symbols=(symbol,), start=start, end=end,
                fields=("close_price",), policy="ANALYSIS",
            )
        except TypeError:
            res_m = data_access.market.history(
                symbols=(symbol,), start=start, end=end, fields=("close_price",),
            )
        frame = (
            res_m.require_usable()
            if hasattr(res_m, "require_usable")
            else getattr(res_m, "data", res_m)
        )
        if frame is None or frame.empty:
            return None
        required = {"trade_date", "symbol", "close_price"}
        if required.issubset(frame.columns):
            clean = frame.loc[:, list(required)].copy()
            clean["close_price"] = pd.to_numeric(clean["close_price"], errors="coerce")
            values = clean.dropna().sort_values("trade_date")["close_price"]
        elif symbol in frame.columns:
            values = pd.to_numeric(frame[symbol], errors="coerce").dropna()
        else:
            return None
        if values.empty:
            return None
        val_num = float(values.iloc[-1])
        return normalize_rate(val_num, "pct") if math.isfinite(val_num) else None
    except Exception:
        return None


def _resolve_bbg_par_rate(
    active_bdp: Any, currency: str, maturity_years: int
) -> Optional[float]:
    if active_bdp is None:
        return None
    tmpl = _BBG_PAR_TICKERS.get(currency)
    if not tmpl:
        return None
    ticker = tmpl.format(m=maturity_years)
    try:
        val_bbg = active_bdp(ticker, "PX_LAST")
        if val_bbg is not None and not val_bbg.empty:
            val_num = float(val_bbg.iloc[0, 0])
            if math.isfinite(val_num):
                return normalize_rate(val_num, "pct")
    except Exception:
        return None
    return None


def _resolve_live_pillar_par_rate(
    data_access: Any, currency: str, maturity_years: int
) -> Optional[float]:
    try:
        pillars, _ = fetch_currency_rate_pillars(
            currency, allow_static_fallback=False, data_access=data_access
        )
        if not pillars:
            return None
        tenor_key = f"{maturity_years}Y"
        if tenor_key in pillars:
            val = float(pillars[tenor_key])
            return normalize_rate(val, "pct") if math.isfinite(val) else None
        tenors = sorted(
            int(k[:-1]) for k in pillars.keys() if k.endswith("Y") and k[:-1].isdigit()
        )
        if tenors:
            yields = [float(pillars[f"{t}Y"]) for t in tenors]
            val = float(np.interp(maturity_years, tenors, yields))
            return normalize_rate(val, "pct") if math.isfinite(val) else None
    except Exception:
        return None
    return None


def _resolve_index_ticker(idx: str) -> str:
    upper = idx.upper()
    if upper in ("EFFR", "FEDL", "FF"):
        return "FEDL01 Index"
    if upper in ("SOFR", "SOFRRATE"):
        return "SOFRRATE Index"
    return idx


def _fetch_bbg_index_rate(active_bdp: Any, ticker: str) -> Optional[float]:
    if active_bdp is None:
        return None
    try:
        try:
            res = active_bdp(ticker, "PX_LAST")
        except Exception:
            res = active_bdp([ticker], ["PX_LAST"])
        if res is not None and not res.empty:
            val = float(res.iloc[0, 0] if hasattr(res, "iloc") else res)
            if math.isfinite(val):
                return normalize_rate(val, "pct")
    except Exception:
        return None
    return None


class SwapPricer:
    """Prices vanilla Interest Rate Swaps (IRS), Basis Swaps, and DV01 ladders."""

    def __init__(
        self,
        curve_data: Optional[Dict] = None,
        data_access=None,
        curve_rate_unit: str = "decimal",
    ):
        normalize_rate(0.0, curve_rate_unit)
        self.curve_data = curve_data or {}
        self._data_access = data_access or dao
        self._curve_rate_unit = curve_rate_unit
        self.bdp = None
        self._engine = _QuantLibSwapEngineAdapter()

    def get_par_rate(
        self,
        maturity_years: int,
        currency: str = "USD",
        as_of_date: Optional[datetime.date] = None,
    ) -> float:
        """Fetch governed market par rate (decimal) or fail closed with LookupError."""
        ccy = str(currency or "USD").strip().upper()
        if self.curve_data and ccy in self.curve_data:
            tenor_key = f"{maturity_years}Y"
            if tenor_key in self.curve_data[ccy]:
                return normalize_rate(self.curve_data[ccy][tenor_key], self._curve_rate_unit)

        active_bdp = self.bdp if self.bdp is not None else bdp
        bbg_rate = _resolve_bbg_par_rate(active_bdp, ccy, maturity_years)
        if bbg_rate is not None:
            return bbg_rate

        templates = _PAR_RATE_TICKERS.get(ccy)
        if templates is None:
            raise ValueError(f"Unsupported swap currency: {ccy}")

        end = as_of_date or datetime.date.today()
        start = end - datetime.timedelta(days=365)
        for tmpl in templates:
            rate = _extract_history_rate(self._data_access, tmpl.format(m=maturity_years), start, end)
            if rate is not None:
                return rate

        pillar_rate = _resolve_live_pillar_par_rate(self._data_access, ccy, maturity_years)
        if pillar_rate is not None:
            return pillar_rate

        raise LookupError(
            f"UNAVAILABLE: No market swap par rate found for {ccy} {maturity_years}Y as of {end}"
        )

    def _resolve_vanilla_par_rate(
        self,
        maturity_years: int,
        ccy: str,
        as_of_date: Optional[datetime.date],
        par_rate: Optional[float],
        rate_unit: str,
        norm_par_curve: Optional[Dict[str, float]],
        discount_curve_handle: Any,
    ) -> Optional[float]:
        if par_rate is not None:
            return normalize_rate(par_rate, rate_unit)
        if norm_par_curve:
            return norm_par_curve.get(f"{maturity_years}Y")
        if discount_curve_handle is None:
            return self.get_par_rate(maturity_years, ccy, as_of_date=as_of_date)
        return None

    def price_vanilla_swap(
        self,
        notional: float,
        fixed_rate: float,
        maturity_years: int,
        currency: str = "USD",
        as_of_date: Optional[datetime.date] = None,
        par_rate: Optional[float] = None,
        payer: bool = True,
        rate_unit: str = "decimal",
        swap_type: Optional[str] = None,
        discount_curve_handle=None,
        forecast_curve_handle=None,
        par_curve: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """Price a vanilla IRS via QuantLib preserving full convexity (no linear overwrite)."""
        ccy = str(currency or "USD").strip().upper()
        fixed_rate_dec = normalize_rate(fixed_rate, rate_unit)
        norm_par_curve = (
            {str(k): normalize_rate(v, rate_unit) for k, v in par_curve.items()}
            if par_curve is not None else None
        )
        par_rate_dec = self._resolve_vanilla_par_rate(
            maturity_years, ccy, as_of_date, par_rate, rate_unit, norm_par_curve, discount_curve_handle
        )
        result = self._engine.price_swap(
            notional=notional, fixed_rate=fixed_rate_dec, maturity_years=maturity_years,
            discount_rate=par_rate_dec, currency=ccy, payer=bool(payer),
            valuation_date=as_of_date, rate_unit="decimal", swap_type=swap_type,
            discount_curve_handle=discount_curve_handle,
            forecast_curve_handle=forecast_curve_handle, par_curve=norm_par_curve,
        )
        sign = 1.0 if payer else -1.0
        if par_rate_dec is not None and norm_par_curve is None and discount_curve_handle is None:
            result["par_rate"] = par_rate_dec
        result["payer"] = bool(payer)
        result["direction"] = "Payer" if payer else "Receiver"
        dv01_abs = abs(float(result["dv01"]))
        result["dv01_abs"] = dv01_abs
        result["dv01"] = sign * dv01_abs
        return result

    @staticmethod
    def _build_ok_valuation(
        raw: Dict[str, Any],
        ccy: str,
        base_currency: str,
        fx_rate_to_base: Optional[float],
        val_date: Optional[datetime.date],
        inputs_hash: str,
        elapsed_ms: float,
    ) -> ValuationResult[Dict[str, Any]]:
        result = ValuationResult[Dict[str, Any]](
            status=ValuationStatus.OK,
            value=raw,
            present_value=float(raw["npv"]),
            currency=ccy,
            base_currency=base_currency,
            fx_rate_to_base=fx_rate_to_base,
            greeks={"dv01": float(raw["dv01"]), "dv01_abs": float(raw["dv01_abs"])},
            pricing_model=str(raw.get("engine", "QuantLib.DiscountingSwapEngine")),
            valuation_date=val_date,
            inputs_hash=inputs_hash,
            execution_time_ms=elapsed_ms,
        )
        return audit_valuation_result(result)

    def price_vanilla_swap_result(
        self,
        notional: float,
        fixed_rate: float,
        maturity_years: int,
        currency: str = "USD",
        as_of_date: Optional[datetime.date] = None,
        par_rate: Optional[float] = None,
        payer: bool = True,
        rate_unit: str = "decimal",
        swap_type: Optional[str] = None,
        discount_curve_handle=None,
        forecast_curve_handle=None,
        par_curve: Optional[Dict[str, float]] = None,
        base_currency: str = "USD",
        fx_rate_to_base: Optional[float] = None,
    ) -> ValuationResult[Dict[str, Any]]:
        """Price a vanilla IRS and return an audited canonical ValuationResult."""
        t0 = time.perf_counter()
        ccy = str(currency or "USD").strip().upper()
        val_date = as_of_date.date() if isinstance(as_of_date, datetime.datetime) else as_of_date
        inputs_hash = compute_inputs_hash({
            "notional": notional, "fixed_rate": fixed_rate, "maturity_years": maturity_years,
            "currency": ccy, "as_of_date": val_date, "par_rate": par_rate,
            "payer": bool(payer), "rate_unit": rate_unit, "swap_type": swap_type,
            "par_curve": par_curve, "base_currency": base_currency,
            "fx_rate_to_base": fx_rate_to_base,
        })
        common = {
            "pricing_model": "SwapPricer", "currency": ccy, "base_currency": base_currency,
            "valuation_date": val_date, "inputs_hash": inputs_hash,
        }
        try:
            raw = self.price_vanilla_swap(
                notional=notional, fixed_rate=fixed_rate, maturity_years=maturity_years,
                currency=ccy, as_of_date=as_of_date, par_rate=par_rate, payer=payer,
                rate_unit=rate_unit, swap_type=swap_type,
                discount_curve_handle=discount_curve_handle,
                forecast_curve_handle=forecast_curve_handle, par_curve=par_curve,
            )
        except (LookupError, EngineNotReadyError) as exc:
            return make_unavailable_result(str(exc), execution_time_ms=(time.perf_counter() - t0) * 1000.0, **common)
        except Exception as exc:
            return make_error_result(str(exc), execution_time_ms=(time.perf_counter() - t0) * 1000.0, **common)
        return self._build_ok_valuation(
            raw, ccy, base_currency, fx_rate_to_base, val_date, inputs_hash, (time.perf_counter() - t0) * 1000.0
        )

    def price_basis_swap(
        self,
        notional: float,
        maturity_years: int,
        index1: str,
        index2: str,
        currency: str = "USD",
    ) -> Dict[str, Any]:
        """Price a basis swap from governed market rates; fails closed if unavailable."""
        active_bdp = self.bdp if self.bdp is not None else bdp
        t1 = _resolve_index_ticker(index1)
        t2 = _resolve_index_ticker(index2)
        end = datetime.date.today()
        start = end - datetime.timedelta(days=30)

        index1_rate = _fetch_bbg_index_rate(active_bdp, t1)
        if index1_rate is None:
            index1_rate = _extract_history_rate(self._data_access, t1, start, end)
        index2_rate = _fetch_bbg_index_rate(active_bdp, t2)
        if index2_rate is None:
            index2_rate = _extract_history_rate(self._data_access, t2, start, end)

        if index1_rate is None or index2_rate is None:
            raise LookupError(
                f"UNAVAILABLE: Missing market index rates for basis swap "
                f"{index1} ({t1}) vs {index2} ({t2}) in {currency}."
            )

        basis_spread = (index1_rate - index2_rate) * 10000.0
        dv01 = notional * maturity_years * 0.0001
        return {
            "currency": currency,
            "maturity": f"{maturity_years}Y",
            "index1": index1,
            "index2": index2,
            "index1_rate": index1_rate,
            "index2_rate": index2_rate,
            "basis_spread_bps": basis_spread,
            "dv01": dv01,
        }

    def generate_dv01_ladder(self, portfolio: List[Dict]) -> pd.DataFrame:
        """Generate a DV01 ladder from a portfolio of swaps."""
        tenors = [1, 2, 3, 5, 7, 10, 15, 20, 30]
        ladder = {f"{t}Y": 0.0 for t in tenors}

        for trade in portfolio:
            mat = int(trade.get("maturity", "0Y").replace("Y", ""))
            dv01 = trade.get("dv01", 0)
            closest_tenor = min(tenors, key=lambda x: abs(x - mat))
            ladder[f"{closest_tenor}Y"] += dv01

        return pd.DataFrame([ladder], index=["DV01"])
