from __future__ import annotations

import datetime as dt
import logging
import math
import time
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from src.analytics.engines.base_ql_engine import EngineNotReadyError
from src.analytics.engines.swap_pricing_engine import normalize_rate
from src.analytics.engines.swaption_pricing_engine import SwaptionPricingEngine
from src.data import dao
from src.data.access.types import DataUnavailableError
from src.pricing.valuation_result import (
    ValuationResult,
    ValuationStatus,
    audit_valuation_result,
    compute_inputs_hash,
    make_error_result,
    make_unavailable_result,
)

logger = logging.getLogger(__name__)

_NORMAL_25D_Z = 0.6744897501960817


def _tenor_to_float(tenor: Union[str, float, int]) -> float:
    """Parse a tenor string (e.g. '3M', '1Y') or numeric value into float years."""
    if isinstance(tenor, (int, float)) and not isinstance(tenor, bool):
        val = float(tenor)
    else:
        token = str(tenor or "").strip().upper()
        if not token:
            raise ValueError("Empty tenor token.")
        if token.endswith("Y"):
            val = float(token[:-1])
        elif token.endswith("M"):
            val = float(token[:-1]) / 12.0
        elif token.endswith("W"):
            val = float(token[:-1]) / 52.0
        elif token.endswith("D"):
            val = float(token[:-1]) / 365.0
        else:
            val = float(token)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"Tenor must be positive and finite, got {tenor!r}")
    return val


def _format_tenor_label(tenor: Union[str, float, int]) -> str:
    """Format a tenor into canonical uppercase label such as '1Y' or '3M'."""
    if isinstance(tenor, str):
        return tenor.strip().upper()
    val = float(tenor)
    rounded_yr = round(val)
    if rounded_yr >= 1 and abs(val - rounded_yr) < 1e-6:
        return f"{int(rounded_yr)}Y"
    months = val * 12.0
    rounded_mo = round(months)
    if rounded_mo >= 1 and abs(months - rounded_mo) < 1e-6:
        return f"{int(rounded_mo)}M"
    return f"{val}Y"


def _prepare_numeric_grid(vol_data: pd.DataFrame) -> pd.DataFrame:
    """Normalize Expiry/Tenor axes to float years on a copy of ``vol_data``."""
    required = {"Expiry", "Tenor", "NormalVol_bps"}
    if vol_data is None or vol_data.empty or not required.issubset(vol_data.columns):
        raise LookupError("UNAVAILABLE: Swaption volatility cube is empty or missing columns.")
    df = vol_data.copy()
    exp_yrs: List[Optional[float]] = []
    ten_yrs: List[Optional[float]] = []
    for e_raw, t_raw in zip(df["Expiry"], df["Tenor"]):
        try:
            exp_yrs.append(_tenor_to_float(e_raw))
            ten_yrs.append(_tenor_to_float(t_raw))
        except ValueError:
            exp_yrs.append(None)
            ten_yrs.append(None)
    df["_exp_yr"] = exp_yrs
    df["_ten_yr"] = ten_yrs
    df["NormalVol_bps"] = pd.to_numeric(df["NormalVol_bps"], errors="coerce")
    df = df.dropna(subset=["_exp_yr", "_ten_yr", "NormalVol_bps"])
    if df.empty:
        raise LookupError("UNAVAILABLE: No valid swaption vol points in cube.")
    return df


def _find_axis_bounds(axis_vals: List[float], target: float, axis_name: str) -> Tuple[float, float]:
    """Locate bounding grid coordinates within ``axis_vals``; fail closed if out of range."""
    tol = 1e-9
    if target < axis_vals[0] - tol or target > axis_vals[-1] + tol:
        raise LookupError(
            f"Requested {axis_name}={target:.4f}Y outside cube range [{axis_vals[0]:.4f}Y, {axis_vals[-1]:.4f}Y]."
        )
    clamped = min(max(target, axis_vals[0]), axis_vals[-1])
    for val in axis_vals:
        if abs(clamped - val) <= tol:
            return val, val
    for lo, hi in zip(axis_vals[:-1], axis_vals[1:]):
        if lo <= clamped <= hi:
            return lo, hi
    raise LookupError(f"Unable to bracket {axis_name}={target:.4f}Y in cube.")


def _bilinear_lookup(
    grid_df: pd.DataFrame, col: str, exp_yr: float, ten_yr: float, *, required: bool
) -> float:
    """Perform strict in-bounds 2D bilinear interpolation over ``grid_df``."""
    if col not in grid_df.columns:
        if required:
            raise LookupError(f"Missing required column '{col}' in swaption vol cube.")
        return 0.0
    work = grid_df[["_exp_yr", "_ten_yr"]].copy()
    work[col] = pd.to_numeric(grid_df[col], errors="coerce")
    pivot = work.pivot_table(
        index="_exp_yr", columns="_ten_yr", values=col, aggfunc="mean", dropna=False
    )
    if pivot.empty:
        if required:
            raise LookupError(f"Empty grid for '{col}' in swaption vol cube.")
        return 0.0
    exp_vals = sorted(float(x) for x in pivot.index)
    ten_vals = sorted(float(x) for x in pivot.columns)
    e0, e1 = _find_axis_bounds(exp_vals, exp_yr, "expiry")
    t0, t1 = _find_axis_bounds(ten_vals, ten_yr, "tenor")

    corners = [pivot.loc[e, t] for e in (e0, e1) for t in (t0, t1)]
    if any(pd.isna(v) or not math.isfinite(float(v)) for v in corners):
        if required:
            raise LookupError(f"Incomplete grid neighborhood around ({exp_yr}Y, {ten_yr}Y) for '{col}'.")
        return 0.0

    v00, v01, v10, v11 = (float(c) for c in corners)
    we = 0.0 if abs(e1 - e0) < 1e-12 else (min(max(exp_yr, e0), e1) - e0) / (e1 - e0)
    wt = 0.0 if abs(t1 - t0) < 1e-12 else (min(max(ten_yr, t0), t1) - t0) / (t1 - t0)
    return (1.0 - we) * (1.0 - wt) * v00 + (1.0 - we) * wt * v01 + we * (1.0 - wt) * v10 + we * wt * v11


def _apply_normal_smile(
    atm_vol_bps: float,
    rr25: float,
    bf25: float,
    strike_dec: float,
    fwd_dec: float,
    t_exp: float,
) -> float:
    """Apply 25-delta normal-vol risk-reversal and butterfly smile adjustment."""
    denom = max((atm_vol_bps / 10000.0) * math.sqrt(max(t_exp, 1e-6)), 1e-9)
    z = (strike_dec - fwd_dec) / denom
    x = float(np.clip(z / _NORMAL_25D_Z, -2.5, 2.5))
    return float(max(atm_vol_bps + 0.5 * rr25 * x + bf25 * (x * x), 0.5))


class SwaptionPricer:
    """Institutional Bachelier Swaption pricer backed strictly by real vol cubes and QuantLib."""

    def __init__(self, vol_data: Optional[pd.DataFrame] = None):
        if vol_data is not None:
            self.vol_data = vol_data
            self._is_custom = True
        else:
            self.vol_data = self._load_vol_cube()
            self._is_custom = False

    def _load_vol_cube(self) -> pd.DataFrame:
        """Load the latest validated normal-volatility cube or fail closed."""
        res = dao.datasets.load("pricing.swaption_vol_cube")
        if res is None:
            raise DataUnavailableError()
        data = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", res)
        if data is None or (isinstance(data, pd.DataFrame) and data.empty):
            raise DataUnavailableError()
        return data

    def _resolve_exact_row(
        self, exp_label: str, ten_label: str
    ) -> Optional[Tuple[float, float, float]]:
        if self.vol_data is None or self.vol_data.empty:
            return None
        if not {"Expiry", "Tenor", "NormalVol_bps"}.issubset(self.vol_data.columns):
            return None
        exp_col = self.vol_data["Expiry"].astype(str).str.strip().str.upper()
        ten_col = self.vol_data["Tenor"].astype(str).str.strip().str.upper()
        sub = self.vol_data[(exp_col == exp_label) & (ten_col == ten_label)]
        if sub.empty:
            return None
        row = sub.iloc[0]
        atm_val = pd.to_numeric(row.get("NormalVol_bps"), errors="coerce")
        if pd.isna(atm_val) or not math.isfinite(float(atm_val)):
            return None
        rr_raw = pd.to_numeric(row.get("RR_25_bps", 0.0), errors="coerce")
        bf_raw = pd.to_numeric(row.get("BF_25_bps", 0.0), errors="coerce")
        rr25 = 0.0 if pd.isna(rr_raw) or not math.isfinite(float(rr_raw)) else float(rr_raw)
        bf25 = 0.0 if pd.isna(bf_raw) or not math.isfinite(float(bf_raw)) else float(bf_raw)
        return float(atm_val), rr25, bf25

    def get_vol(
        self,
        expiry: Union[str, float],
        tenor: Union[str, float],
        *,
        strike: Optional[float] = None,
        fwd_rate: Optional[float] = None,
        expiry_years: Optional[float] = None,
        rate_unit: str = "decimal",
    ) -> float:
        """Retrieve normal volatility (bps) from ``self.vol_data`` with smile if strike/fwd given."""
        if self.vol_data is None or self.vol_data.empty:
            raise LookupError("UNAVAILABLE: Swaption volatility cube is empty.")
        exp_yr = _tenor_to_float(expiry)
        ten_yr = _tenor_to_float(tenor)
        exact = self._resolve_exact_row(_format_tenor_label(expiry), _format_tenor_label(tenor))
        if exact is not None:
            atm_vol_bps, rr25, bf25 = exact
        else:
            grid_df = _prepare_numeric_grid(self.vol_data)
            atm_vol_bps = _bilinear_lookup(grid_df, "NormalVol_bps", exp_yr, ten_yr, required=True)
            rr25 = _bilinear_lookup(grid_df, "RR_25_bps", exp_yr, ten_yr, required=False)
            bf25 = _bilinear_lookup(grid_df, "BF_25_bps", exp_yr, ten_yr, required=False)

        if strike is not None and fwd_rate is not None:
            strike_dec = normalize_rate(strike, rate_unit)
            fwd_dec = normalize_rate(fwd_rate, rate_unit)
            t_exp = float(expiry_years) if expiry_years is not None else exp_yr
            return _apply_normal_smile(atm_vol_bps, rr25, bf25, strike_dec, fwd_dec, t_exp)
        return float(atm_vol_bps)

    @staticmethod
    def _run_engine(
        notional: float,
        strike_dec: float,
        fwd_dec: float,
        expiry_years: float,
        tenor_years: float,
        payer: bool,
        vol: float,
        currency: str,
        valuation_date: Optional[dt.date],
        discount_curve_handle: Any,
        forecast_curve_handle: Any,
    ) -> Dict[str, Any]:
        engine = SwaptionPricingEngine()
        engine.add_data_dict(
            {
                "notional": float(notional),
                "strike": strike_dec,
                "fwd_rate": fwd_dec,
                "expiry_years": float(expiry_years),
                "tenor_years": float(tenor_years),
                "vol_bps": float(vol),
                "payer": bool(payer),
                "currency": str(currency or "USD").strip().upper(),
                "rate_unit": "decimal",
            }
        )
        if valuation_date is not None:
            engine.add_data("valuation_date", valuation_date)
        if discount_curve_handle is not None:
            engine.add_data("discount_curve_handle", discount_curve_handle)
        if forecast_curve_handle is not None:
            engine.add_data("forecast_curve_handle", forecast_curve_handle)
        res = engine.price()
        res["status"] = "OK"
        return res

    def price_swaption(
        self,
        notional: float = 10_000_000.0,
        strike: float = 0.03,
        fwd_rate: float = 0.03,
        expiry_years: float = 1.0,
        tenor_years: float = 5.0,
        payer: bool = True,
        vol_bps: Optional[float] = None,
        rate_unit: str = "decimal",
        currency: str = "USD",
        valuation_date: Optional[dt.date] = None,
        discount_curve_handle=None,
        forecast_curve_handle=None,
    ) -> Dict[str, Any]:
        """Price a European swaption via QuantLib BachelierSwaptionEngine."""
        strike_dec = normalize_rate(strike, rate_unit)
        fwd_dec = normalize_rate(fwd_rate, rate_unit)
        if vol_bps is not None:
            vol = float(vol_bps)
        else:
            try:
                vol = self.get_vol(
                    expiry_years,
                    tenor_years,
                    strike=strike_dec,
                    fwd_rate=fwd_dec,
                    expiry_years=expiry_years,
                    rate_unit="decimal",
                )
            except (LookupError, DataUnavailableError) as exc:
                return {
                    "status": "UNAVAILABLE",
                    "message": str(exc),
                    "engine": "QuantLib.BachelierSwaptionEngine",
                    "premium": None,
                    "vega": None,
                    "annuity": None,
                }

        return self._run_engine(
            notional, strike_dec, fwd_dec, expiry_years, tenor_years,
            payer, vol, currency, valuation_date, discount_curve_handle, forecast_curve_handle,
        )

    @staticmethod
    def _build_ok_valuation(
        raw: Dict[str, Any],
        ccy: str,
        base_currency: str,
        fx_rate_to_base: Optional[float],
        val_date: Optional[dt.date],
        inputs_hash: str,
        elapsed_ms: float,
    ) -> ValuationResult[Dict[str, Any]]:
        result = ValuationResult[Dict[str, Any]](
            status=ValuationStatus.OK,
            value=raw,
            present_value=float(raw["premium"]),
            currency=ccy,
            base_currency=base_currency,
            fx_rate_to_base=fx_rate_to_base,
            greeks={"vega": float(raw["vega"]), "annuity": float(raw["annuity"])},
            pricing_model=str(raw.get("engine", "QuantLib.BachelierSwaptionEngine")),
            valuation_date=val_date,
            inputs_hash=inputs_hash,
            execution_time_ms=elapsed_ms,
        )
        return audit_valuation_result(result)

    @staticmethod
    def _build_result_context(
        notional: float,
        strike: float,
        fwd_rate: float,
        expiry_years: float,
        tenor_years: float,
        payer: bool,
        vol_bps: Optional[float],
        rate_unit: str,
        ccy: str,
        val_date: Optional[dt.date],
        discount_curve_handle: Any,
        forecast_curve_handle: Any,
        base_currency: str,
        fx_rate_to_base: Optional[float],
    ) -> Tuple[str, Dict[str, Any]]:
        params = {
            "notional": notional, "strike": strike, "fwd_rate": fwd_rate,
            "expiry_years": expiry_years, "tenor_years": tenor_years,
            "payer": bool(payer), "vol_bps": vol_bps, "rate_unit": rate_unit,
            "currency": ccy, "valuation_date": val_date,
            "has_disc_handle": discount_curve_handle is not None,
            "has_fc_handle": forecast_curve_handle is not None,
            "base_currency": base_currency, "fx_rate_to_base": fx_rate_to_base,
        }
        inputs_hash = compute_inputs_hash(params)
        common = {
            "pricing_model": "SwaptionPricer", "currency": ccy,
            "base_currency": base_currency, "valuation_date": val_date,
            "inputs_hash": inputs_hash,
        }
        return inputs_hash, common

    def price_swaption_result(
        self,
        notional: float = 10_000_000.0,
        strike: float = 0.03,
        fwd_rate: float = 0.03,
        expiry_years: float = 1.0,
        tenor_years: float = 5.0,
        payer: bool = True,
        vol_bps: Optional[float] = None,
        rate_unit: str = "decimal",
        currency: str = "USD",
        valuation_date: Optional[dt.date] = None,
        discount_curve_handle=None,
        forecast_curve_handle=None,
        base_currency: str = "USD",
        fx_rate_to_base: Optional[float] = None,
    ) -> ValuationResult[Dict[str, Any]]:
        """Price a European swaption and return an audited canonical ValuationResult."""
        t0 = time.perf_counter()
        ccy = str(currency or "USD").strip().upper()
        val_date = valuation_date.date() if isinstance(valuation_date, dt.datetime) else valuation_date
        inputs_hash, common = self._build_result_context(
            notional, strike, fwd_rate, expiry_years, tenor_years, payer, vol_bps,
            rate_unit, ccy, val_date, discount_curve_handle, forecast_curve_handle,
            base_currency, fx_rate_to_base,
        )
        try:
            raw = self.price_swaption(
                notional, strike, fwd_rate, expiry_years, tenor_years, payer,
                vol_bps, rate_unit, ccy, valuation_date, discount_curve_handle, forecast_curve_handle,
            )
        except (LookupError, DataUnavailableError, EngineNotReadyError) as exc:
            return make_unavailable_result(str(exc), execution_time_ms=(time.perf_counter() - t0) * 1000.0, **common)
        except Exception as exc:
            return make_error_result(str(exc), execution_time_ms=(time.perf_counter() - t0) * 1000.0, **common)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if raw.get("status") == "UNAVAILABLE":
            msg = str(raw.get("message") or "Swaption volatility unavailable.")
            return make_unavailable_result(msg, execution_time_ms=elapsed_ms, **common)
        return self._build_ok_valuation(raw, ccy, base_currency, fx_rate_to_base, val_date, inputs_hash, elapsed_ms)
