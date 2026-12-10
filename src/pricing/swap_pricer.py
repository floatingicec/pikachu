import logging
import pandas as pd
import numpy as np
import datetime
from typing import Dict, List, Optional, Any

from src.data import dao
from src.data.access.types import DataStatus
from src.pricing.rates.live_curve_loader import fetch_live_rates_curves, RATE_TICKER_MAP

logger = logging.getLogger(__name__)
bdp = None


class _QuantLibSwapEngineAdapter:
    """Adapter around SwapPricingEngine exposing price_swap(..., payer=payer)."""

    def price_swap(
        self,
        notional: float,
        fixed_rate: float,
        maturity_years: int,
        discount_rate: float,
        currency: str = "USD",
        payer: bool = True,
        valuation_date: Optional[datetime.date] = None,
    ) -> Dict[str, Any]:
        from src.analytics.engines.swap_pricing_engine import SwapPricingEngine

        engine = SwapPricingEngine()
        engine.add_data("notional", notional)
        engine.add_data("fixed_rate", fixed_rate)
        engine.add_data("maturity_years", maturity_years)
        engine.add_data("discount_rate", discount_rate)
        engine.add_data("currency", currency)
        engine.add_data("payer", bool(payer))
        if valuation_date is not None:
            engine.add_data("valuation_date", valuation_date)
        return engine.price()


class SwapPricer:
    """
    Prices vanilla Interest Rate Swaps (IRS), Basis Swaps, and generates DV01 ladders.
    Uses QuantLib logic, Bloomberg data, or governed live curve DAO.
    """
    def __init__(
        self,
        curve_data: Optional[Dict] = None,
        data_access=None,
    ):
        self.curve_data = curve_data or {}
        self._data_access = data_access or dao
        self.bdp = None
        self._engine = _QuantLibSwapEngineAdapter()

    def get_par_rate(
        self,
        maturity_years: int,
        currency: str = "USD",
        as_of_date: Optional[datetime.date] = None,
    ) -> float:
        """Fetch the latest governed par rate with multi-ticker alias fallback."""
        if self.curve_data and currency in self.curve_data:
            c_data = self.curve_data[currency]
            tenor_key = f"{maturity_years}Y"
            if tenor_key in c_data:
                val = c_data[tenor_key]
                return float(val) / 100.0 if val > 0.20 else float(val)

        global bdp
        active_bdp = self.bdp if self.bdp is not None else bdp
        if active_bdp is not None:
            ticker_map_bbg = {
                "USD": f"USOSFR{maturity_years} Curncy",
                "EUR": f"EUSA{maturity_years} Curncy",
                "GBP": f"BPSWS{maturity_years} Curncy",
            }
            ticker = ticker_map_bbg.get(currency)
            if ticker:
                try:
                    val_bbg = active_bdp(ticker, "PX_LAST")
                    if val_bbg is not None and not val_bbg.empty:
                        v = float(val_bbg.iloc[0, 0])
                        if 0.0001 <= v <= 25.0:
                            return v / 100.0 if v > 0.20 else v
                except Exception:
                    pass

        ticker_map = {
            "USD": [f"USOSFR{maturity_years} Curncy", f"USSW{maturity_years} Curncy", f"USGG{maturity_years}YR Index"],
            "EUR": [f"EUSA{maturity_years} Curncy", f"EESWE{maturity_years} Curncy", f"GECU{maturity_years}Y Index"],
            "GBP": [f"BPSWS{maturity_years} Curncy", f"BP00{maturity_years:02d}M Index"],
            "SGD": [f"SDSOA{maturity_years} Curncy"],
            "KRW": [f"KWSW{maturity_years} Curncy"],
            "JPY": [f"JYSOA{maturity_years} Curncy"],
            "CNH": [f"CCSWNI{maturity_years} Curncy"],
            "HKD": [f"HDSW{maturity_years} Curncy"],
            "THB": [f"THBOS{maturity_years} Curncy"],
            "INR": [f"INSO{maturity_years} Curncy", f"GINB{maturity_years}YR Index"],
        }
        candidates = ticker_map.get(currency)
        if candidates is None:
            raise ValueError(f"Unsupported swap currency: {currency}")

        end = as_of_date or datetime.date.today()
        start = end - datetime.timedelta(days=365)
        for cand in candidates:
            try:
                try:
                    res_m = self._data_access.market.history(
                        symbols=(cand,),
                        start=start,
                        end=end,
                        fields=("close_price",),
                        policy="ANALYSIS",
                    )
                except TypeError:
                    res_m = self._data_access.market.history(
                        symbols=(cand,),
                        start=start,
                        end=end,
                        fields=("close_price",),
                    )
                frame = res_m.require_usable() if hasattr(res_m, "require_usable") else getattr(res_m, "data", res_m)
                if frame is not None and not frame.empty:
                    required = {"trade_date", "symbol", "close_price"}
                    if required.issubset(frame.columns):
                        clean = frame.loc[:, list(required)].copy()
                        clean["close_price"] = pd.to_numeric(
                            clean["close_price"], errors="coerce"
                        )
                        values = clean.dropna().sort_values("trade_date")["close_price"]
                    elif cand in frame.columns:
                        values = pd.to_numeric(
                            frame[cand], errors="coerce"
                        ).dropna()
                    else:
                        values = pd.Series(dtype=float)
                    if not values.empty:
                        val_num = float(values.iloc[-1])
                        # Check if realistic rate (rates above 25% are mock data artifact)
                        if 0.0001 <= val_num <= 25.0:
                            return val_num / 100.0 if val_num > 0.20 else val_num
            except Exception:
                continue

        # If live curve extraction from loader is available
        try:
            curves = fetch_live_rates_curves([currency], data_access=self._data_access)
            if currency in curves:
                ccy_curve = curves[currency]
                tenor_key = f"{maturity_years}Y"
                if tenor_key in ccy_curve:
                    val_c = float(ccy_curve[tenor_key])
                    if 0.0001 <= val_c <= 25.0:
                        return val_c / 100.0 if val_c > 0.20 else val_c
                tenors = sorted([int(k.replace("Y", "")) for k in ccy_curve.keys() if k.endswith("Y")])
                yields = [ccy_curve[f"{t}Y"] for t in tenors]
                if tenors:
                    val = float(np.interp(maturity_years, tenors, yields))
                    if 0.0001 <= val <= 25.0:
                        return val / 100.0 if val > 0.20 else val
        except Exception:
            pass

        # Fail closed under Strict Zero-Mock Policy (never synthesize static curve rates)
        raise ValueError(
            f"DataStatus.{DataStatus.UNAVAILABLE.value}: No live par rate available for {currency} {maturity_years}Y."
        )

    def price_vanilla_swap(
        self,
        notional: float,
        fixed_rate: float,
        maturity_years: int,
        currency: str = "USD",
        as_of_date: Optional[datetime.date] = None,
        par_rate: Optional[float] = None,
        payer: bool = True,
    ) -> Dict:
        """Prices a vanilla fixed-vs-floating IRS using institutional QuantLib DiscountingSwapEngine."""
        if par_rate is not None:
            par_rate_raw = par_rate
        else:
            try:
                par_rate_raw = self.get_par_rate(maturity_years, currency, as_of_date=as_of_date)
            except Exception as exc:
                logger.warning("Swap par rate unavailable for %s %sY: %s", currency, maturity_years, exc)
                return {
                    "currency": currency,
                    "maturity": f"{maturity_years}Y",
                    "notional": notional,
                    "fixed_rate": fixed_rate if fixed_rate < 0.20 else fixed_rate / 100.0,
                    "par_rate": None,
                    "payer": bool(payer),
                    "direction": "Payer" if payer else "Receiver",
                    "npv": None,
                    "dv01": None,
                    "dv01_abs": None,
                    "status": DataStatus.UNAVAILABLE.value,
                    "data_status": DataStatus.UNAVAILABLE.value,
                    "error": str(exc),
                }
        par_rate_dec = par_rate_raw if par_rate_raw < 0.20 else par_rate_raw / 100.0
        fixed_rate_dec = fixed_rate if fixed_rate < 0.20 else fixed_rate / 100.0
        sign = 1.0 if payer else -1.0

        try:
            if self._engine is not None and hasattr(self._engine, "price_swap"):
                result = self._engine.price_swap(
                    notional=notional,
                    fixed_rate=fixed_rate_dec,
                    maturity_years=maturity_years,
                    discount_rate=par_rate_dec,
                    currency=currency,
                    payer=bool(payer),
                    valuation_date=as_of_date,
                )
            else:
                from src.analytics.engines.swap_pricing_engine import SwapPricingEngine
                engine = SwapPricingEngine()
                engine.add_data("notional", notional)
                engine.add_data("fixed_rate", fixed_rate_dec)
                engine.add_data("maturity_years", maturity_years)
                engine.add_data("discount_rate", par_rate_dec)
                engine.add_data("currency", currency)
                engine.add_data("payer", bool(payer))
                if as_of_date is not None:
                    engine.add_data("valuation_date", as_of_date)
                result = engine.price()
            result["par_rate"] = par_rate_dec
            result["payer"] = bool(payer)
            result["direction"] = "Payer" if payer else "Receiver"
            dv01_abs = abs(float(result["dv01"]))
            result["dv01_abs"] = dv01_abs
            result["dv01"] = sign * dv01_abs
            ql_npv = result.get("npv")
            if ql_npv is not None and np.isfinite(float(ql_npv)):
                result["npv"] = float(ql_npv)
            else:
                result["npv"] = sign * (par_rate_dec - fixed_rate_dec) * dv01_abs * 10000.0
            return result
        except Exception as e:
            logger.warning(f"QuantLib swap pricing failed, using analytical fallback: {e}")
            freq = 2
            periods = int(maturity_years * freq)
            r_period = par_rate_dec / freq if par_rate_dec > 0 else 0.02
            annuity = sum(1.0 / freq / ((1.0 + r_period) ** (i + 1)) for i in range(periods)) if periods > 0 else float(maturity_years)
            dv01_abs = notional * annuity * 0.0001
            npv = sign * (par_rate_dec - fixed_rate_dec) * dv01_abs * 10000.0

            return {
                "currency": currency,
                "maturity": f"{maturity_years}Y",
                "notional": notional,
                "fixed_rate": fixed_rate_dec,
                "par_rate": par_rate_dec,
                "payer": bool(payer),
                "direction": "Payer" if payer else "Receiver",
                "npv": npv,
                "dv01": sign * dv01_abs,
                "dv01_abs": dv01_abs,
                "status": "Analytical",
                "data_status": DataStatus.VALID.value,
            }

    def price_basis_swap(self, notional: float, maturity_years: int, index1: str, index2: str, currency: str = "USD") -> Dict:
        """Prices a basis swap (e.g., SOFR vs FF, 3M vs 6M)."""
        dv01 = notional * maturity_years * 0.0001
        global bdp
        active_bdp = self.bdp if self.bdp is not None else bdp

        def _resolve_index_ticker(idx: str) -> str:
            u = idx.upper()
            if u in ("EFFR", "FEDL", "FF"):
                return "FEDL01 Index"
            if u in ("SOFR", "SOFRRATE"):
                return "SOFRRATE Index"
            return idx

        index1_rate = None
        index2_rate = None
        if active_bdp is not None:
            t1 = _resolve_index_ticker(index1)
            t2 = _resolve_index_ticker(index2)
            try:
                try:
                    res1 = active_bdp(t1, "PX_LAST")
                except Exception:
                    res1 = active_bdp([t1], ["PX_LAST"])
                if res1 is not None and not res1.empty:
                    val = float(res1.iloc[0, 0] if hasattr(res1, "iloc") else res1)
                    index1_rate = val / 100.0 if val > 0.20 else val
            except Exception:
                pass
            try:
                try:
                    res2 = active_bdp(t2, "PX_LAST")
                except Exception:
                    res2 = active_bdp([t2], ["PX_LAST"])
                if res2 is not None and not res2.empty:
                    val = float(res2.iloc[0, 0] if hasattr(res2, "iloc") else res2)
                    index2_rate = val / 100.0 if val > 0.20 else val
            except Exception:
                pass

        if index1_rate is not None and index2_rate is not None:
            diff = index1_rate - index2_rate
            basis_spread = diff * 10000.0
            status = DataStatus.VALID.value
        else:
            basis_spread = None
            status = DataStatus.UNAVAILABLE.value

        return {
            "currency": currency,
            "maturity": f"{maturity_years}Y",
            "index1": index1,
            "index2": index2,
            "index1_rate": index1_rate,
            "index2_rate": index2_rate,
            "basis_spread_bps": basis_spread,
            "dv01": dv01,
            "status": status,
            "data_status": status,
        }

    def generate_dv01_ladder(self, portfolio: List[Dict]) -> pd.DataFrame:
        """Generates a DV01 ladder from a portfolio of swaps."""
        tenors = [1, 2, 3, 5, 7, 10, 15, 20, 30]
        ladder = {f"{t}Y": 0.0 for t in tenors}

        for trade in portfolio:
            mat = int(trade.get("maturity", "0Y").replace("Y", ""))
            dv01 = trade.get("dv01", 0)

            closest_tenor = min(tenors, key=lambda x: abs(x - mat))
            ladder[f"{closest_tenor}Y"] += dv01

        return pd.DataFrame([ladder], index=["DV01"])
