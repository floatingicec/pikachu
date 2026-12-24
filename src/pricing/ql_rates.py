
from __future__ import annotations
import QuantLib as ql
import datetime as dt
import json
import math
import pathlib
import pandas as pd
from typing import Union, Dict, Optional, Any
from src.data import dao
import logging

logger = logging.getLogger(__name__)

TENOR_FIELD_ALIASES = ["Tenor", "Tenor Ticker", "Ticker", "Tenor Code", "Period"]
YIELD_FIELD_ALIASES = ["Mid Yield", "Yield", "Par Rate", "Rate", "Mid", "PX_LAST"]


def _resolve_field(columns, aliases: list, fallback: str) -> str:
    cols_lower = {str(c).lower(): str(c) for c in columns}
    for a in aliases:
        if a.lower() in cols_lower:
            return cols_lower[a.lower()]
    return fallback


def _load_static_fallback(curve_ticker: str):
    """Load curve overrides from config/curve_overrides.json."""
    p = pathlib.Path(__file__).resolve().parent.parent.parent / "config" / "curve_overrides.json"
    if not p.exists():
        return None
    try:
        overrides = json.loads(p.read_text())
        return overrides.get(curve_ticker)
    except Exception as e:
        logger.warning(f"Could not load static fallback {p}: {e}")
        return None


def _fetch_bulkref(curve_ticker: str, field: str = "CURVE_TENOR_RATES") -> pd.DataFrame | None:
    try:
        res = dao.market.history(
            symbols=(curve_ticker,),
            start=dt.date.today() - dt.timedelta(days=7),
            end=dt.date.today(),
            policy="ANALYSIS",
        )
        df_hist = res.require_usable()
        if not df_hist.empty and curve_ticker in df_hist.columns:
            val = float(df_hist[curve_ticker].iloc[-1])
            return pd.DataFrame({
                "security": [curve_ticker],
                "position": [0],
                "name": ["Par Rate"],
                "value": [val],
            })
    except Exception:
        pass
    return None

def _resolve_calendar(name: str, market_attr: Optional[str] = None):
    """Resolve a QuantLib native calendar, documenting WeekendsOnly fallback if unavailable."""
    cal_cls = getattr(ql, name, None)
    if cal_cls is None:
        logger.warning(
            "QuantLib calendar '%s' unavailable in this build; falling back to ql.WeekendsOnly().",
            name,
        )
        return ql.WeekendsOnly()
    if market_attr is not None:
        market = getattr(cal_cls, market_attr, None)
        if market is not None:
            return cal_cls(market)
    return cal_cls()


def _resolve_currency(name: str):
    """Resolve a QuantLib Currency class by name."""
    ccy_cls = getattr(ql, name, None)
    if ccy_cls is None:
        raise ValueError(f"QuantLib currency '{name}' is unavailable in this build")
    return ccy_cls()


def _is_short_money_market_tenor(tenor_str: Any, period: Any) -> bool:
    """Return True if a tenor is strictly shorter than 1Y (money-market deposit pillar)."""
    s = str(tenor_str).strip().upper()
    if s in ("ON", "TN", "SN"):
        return True
    units = period.units()
    length = period.length()
    if units == ql.Days:
        return length < 365
    if units == ql.Weeks:
        return length < 52
    if units == ql.Months:
        return length < 12
    return False


class ql_rates:
    """
    Unified QuantLib Interest Rate Utility Class.
    Consolidates SOFR, EONIA, and general Rates logic.
    """

    @staticmethod
    def _to_ql_date(d: Union[str, dt.date, dt.datetime, pd.Timestamp, ql.Date, None]) -> ql.Date:
        if d is None:
            return ql.Date.todaysDate()
        if isinstance(d, ql.Date):
            return d
        if isinstance(d, str):
            d = pd.to_datetime(d)
        if hasattr(d, 'to_pydatetime'):
            d = d.to_pydatetime()
        if isinstance(d, (dt.datetime, dt.date)):
            return ql.Date(d.day, d.month, d.year)
        raise TypeError(f"Cannot convert {type(d)} to ql.Date")

    @staticmethod
    def _parse_tenor_period(tenor_str: Any) -> Any:
        if not isinstance(tenor_str, str):
            return tenor_str
        s = tenor_str.strip().upper()
        special = {
            "ON": ql.Period(1, ql.Days),
            "TN": ql.Period(2, ql.Days),
            "SN": ql.Period(3, ql.Days),
        }
        if s in special:
            return special[s]
        return ql.Period(s)

    @staticmethod
    def _resolve_tenor_and_lag(tenor_str: Any, default_settlement_days: int):
        """Resolve (ql.Period, settlement_days) with ON=0, TN=1, SN=spot lag."""
        if not isinstance(tenor_str, str):
            return tenor_str, default_settlement_days
        s = tenor_str.strip().upper()
        if s == "ON":
            return ql.Period(1, ql.Days), 0
        if s == "TN":
            return ql.Period(1, ql.Days), 1
        if s == "SN":
            return ql.Period(1, ql.Days), default_settlement_days
        return ql_rates._parse_tenor_period(s), default_settlement_days

    @staticmethod
    def resolve_benchmark(
        benchmark: str,
        yts_handle: Optional[Any] = None,
        day_counter: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Resolve native QuantLib index, calendar, day counter, settlement lag, and swap frequency.

        Uses PascalCase QuantLib overnight indices (``ql.Sofr``, ``ql.Estr``, ``ql.Sonia``,
        ``ql.Tonar``) for G4 OIS curves and explicit ``ql.OvernightIndex`` / ``ql.IborIndex``
        definitions for Asian currencies (HKD, CNH, SGD, KRW, INR, etc.) with native calendars
        (documenting ``ql.WeekendsOnly()`` fallback where a QuantLib calendar is absent).
        Raises ``ValueError`` for unknown benchmarks/currencies — never silently falls back to
        ``ql.Euribor3M`` or USD defaults.
        """
        if benchmark is None or not str(benchmark).strip():
            raise ValueError("benchmark must be a non-empty benchmark or currency code")

        b_upper = str(benchmark).strip().upper()
        handle = yts_handle if yts_handle is not None else ql.YieldTermStructureHandle()

        # G4 & major OIS benchmarks using native QuantLib PascalCase classes
        if b_upper in ("SOFR", "USD", "USDSOFR"):
            index = ql.Sofr(handle)
            dc = day_counter if day_counter is not None else ql.Actual360()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Annual,
                "is_ois": True,
            }
        if b_upper in ("FED_FUNDS", "FEDFUNDS", "EFFR"):
            index = ql.FedFunds(handle)
            dc = day_counter if day_counter is not None else ql.Actual360()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Annual,
                "is_ois": True,
            }
        if b_upper in ("ESTR", "EUR", "EURESTR", "EUROSTR"):
            index = ql.Estr(handle)
            dc = day_counter if day_counter is not None else ql.Actual360()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Annual,
                "is_ois": True,
            }
        if b_upper == "EONIA":
            index = ql.Eonia(handle)
            dc = day_counter if day_counter is not None else ql.Actual360()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Annual,
                "is_ois": True,
            }
        if b_upper in ("SONIA", "GBP"):
            index = ql.Sonia(handle)
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 0,
                "frequency": ql.Annual,
                "is_ois": True,
            }
        if b_upper in ("TONA", "TONAR", "JPY", "JPYTONAR"):
            index = ql.Tonar(handle)
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Annual,
                "is_ois": True,
            }
        if b_upper in ("SARON", "CHF") and hasattr(ql, "Saron"):
            index = ql.Saron(handle)
            dc = day_counter if day_counter is not None else ql.Actual360()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Annual,
                "is_ois": True,
            }
        if b_upper in ("CORRA", "CAD") and hasattr(ql, "Corra"):
            index = ql.Corra(handle)
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 0,
                "frequency": ql.Semiannual,
                "is_ois": True,
            }
        if b_upper == "AONIA" and hasattr(ql, "Aonia"):
            index = ql.Aonia(handle)
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            return {
                "index": index,
                "calendar": index.fixingCalendar(),
                "day_counter": dc,
                "settlement_days": 1,
                "frequency": ql.Annual,
                "is_ois": True,
            }

        # Asian OIS benchmarks
        if b_upper in ("SORA", "SGD"):
            cal = _resolve_calendar("Singapore")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            index = ql.OvernightIndex("SORA", 0, _resolve_currency("SGDCurrency"), cal, dc, handle)
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Annual,
                "is_ois": True,
            }
        if b_upper in ("INR MIBOR", "INR", "MIBOR"):
            cal = _resolve_calendar("India")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            index = ql.OvernightIndex("INR-MIBOR", 0, _resolve_currency("INRCurrency"), cal, dc, handle)
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 0,
                "frequency": ql.Semiannual,
                "is_ois": True,
            }
        if b_upper in ("THORA", "THB"):
            cal = _resolve_calendar("Thailand")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            index = ql.OvernightIndex("THORA", 0, _resolve_currency("THBCurrency"), cal, dc, handle)
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Semiannual,
                "is_ois": True,
            }

        # Asian & APAC IBOR benchmarks (explicit ql.IborIndex with native conventions)
        if b_upper in ("HIBOR", "HKD", "HKD HIBOR", "HKDHIBOR"):
            cal = _resolve_calendar("HongKong")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            index = ql.IborIndex(
                "HKD-HIBOR", ql.Period("3M"), 2, _resolve_currency("HKDCurrency"),
                cal, ql.ModifiedFollowing, True, dc, handle,
            )
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Quarterly,
                "is_ois": False,
            }
        if b_upper in ("CNY NDIRS", "CNH NDIRS", "CNH", "CNY", "CNH HIBOR", "SHIBOR"):
            cal = _resolve_calendar("China", "IB")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            ccy_name = "CNHCurrency" if (b_upper.startswith("CNH") and hasattr(ql, "CNHCurrency")) else "CNYCurrency"
            index = ql.IborIndex(
                "CNH-NDIRS" if b_upper.startswith("CNH") else "CNY-NDIRS",
                ql.Period("3M"), 2, _resolve_currency(ccy_name),
                cal, ql.ModifiedFollowing, True, dc, handle,
            )
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Quarterly,
                "is_ois": False,
            }
        if b_upper in ("KRW CD", "KRW", "KRWCD"):
            cal = _resolve_calendar("SouthKorea", "Settlement")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            index = ql.IborIndex(
                "KRW-CD", ql.Period("3M"), 1, _resolve_currency("KRWCurrency"),
                cal, ql.ModifiedFollowing, True, dc, handle,
            )
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 1,
                "frequency": ql.Quarterly,
                "is_ois": False,
            }
        if b_upper in ("BBSW", "AUD"):
            cal = _resolve_calendar("Australia")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            index = ql.IborIndex(
                "AUD-BBSW", ql.Period("3M"), 1, _resolve_currency("AUDCurrency"),
                cal, ql.ModifiedFollowing, True, dc, handle,
            )
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 1,
                "frequency": ql.Quarterly,
                "is_ois": False,
            }
        if b_upper in ("TAIBOR", "TWD"):
            cal = _resolve_calendar("Taiwan")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            index = ql.IborIndex(
                "TWD-TAIBOR", ql.Period("3M"), 2, _resolve_currency("TWDCurrency"),
                cal, ql.ModifiedFollowing, True, dc, handle,
            )
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Quarterly,
                "is_ois": False,
            }
        if b_upper in ("JIBOR", "IDR"):
            cal = _resolve_calendar("Indonesia")
            dc = day_counter if day_counter is not None else ql.Actual360()
            index = ql.IborIndex(
                "IDR-JIBOR", ql.Period("3M"), 2, _resolve_currency("IDRCurrency"),
                cal, ql.ModifiedFollowing, True, dc, handle,
            )
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Quarterly,
                "is_ois": False,
            }
        if b_upper in ("KLIBOR", "MYR"):
            cal = _resolve_calendar("Malaysia")
            dc = day_counter if day_counter is not None else ql.Actual365Fixed()
            index = ql.IborIndex(
                "MYR-KLIBOR", ql.Period("3M"), 2, _resolve_currency("MYRCurrency"),
                cal, ql.ModifiedFollowing, True, dc, handle,
            )
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Quarterly,
                "is_ois": False,
            }
        if b_upper in ("PHIREF", "PHP"):
            cal = _resolve_calendar("Philippines")
            dc = day_counter if day_counter is not None else ql.Actual360()
            index = ql.IborIndex(
                "PHP-PHIREF", ql.Period("3M"), 2, _resolve_currency("PHPCurrency"),
                cal, ql.ModifiedFollowing, True, dc, handle,
            )
            return {
                "index": index,
                "calendar": cal,
                "day_counter": dc,
                "settlement_days": 2,
                "frequency": ql.Quarterly,
                "is_ois": False,
            }

        raise ValueError(f"Unsupported rate benchmark or currency: {benchmark!r}")

    @staticmethod
    def create_ois_curve(swaps_dict: Dict[str, float], val_date: Optional[Any] = None, benchmark: str = 'SOFR', day_counter: Optional[Any] = None):
        """
        Creates a Piecewise yield curve from a dictionary of tenor:rate (in %).
        benchmark: 'SOFR', 'ESTR', 'SONIA', 'TONA'/'TONAR', 'SORA', 'INR MIBOR',
                   'HIBOR', 'CNY NDIRS', 'KRW CD', 'EONIA', 'FED_FUNDS', etc.
        """
        if not swaps_dict:
            raise ValueError("swaps_dict must contain at least one valid tenor:rate pair")

        from src.pricing.common.ql_context import ql_eval_context

        with ql_eval_context(ql_rates._to_ql_date(val_date)) as ql_val_date:
            yts_handle = ql.RelinkableYieldTermStructureHandle()
            spec = ql_rates.resolve_benchmark(benchmark, yts_handle=yts_handle, day_counter=day_counter)
            index = spec["index"]
            calendar = spec["calendar"]
            resolved_dc = spec["day_counter"]
            settlement_days = spec["settlement_days"]
            swap_freq = spec["frequency"]
            is_ois = spec["is_ois"]

            helpers = []
            for tenor_str, rate in swaps_dict.items():
                period, lag = ql_rates._resolve_tenor_and_lag(tenor_str, settlement_days)
                r = rate / 100.0
                quote = ql.QuoteHandle(ql.SimpleQuote(r))
                if is_ois:
                    if _is_short_money_market_tenor(tenor_str, period):
                        helpers.append(ql.OISRateHelper(lag, period, quote, index))
                    else:
                        helpers.append(ql.OISRateHelper(lag, period, quote, index, paymentFrequency=swap_freq))
                elif _is_short_money_market_tenor(tenor_str, period):
                    helpers.append(ql.DepositRateHelper(
                        quote, period, lag, calendar, ql.ModifiedFollowing, True, resolved_dc
                    ))
                else:
                    helpers.append(ql.SwapRateHelper(
                        quote, period, calendar, swap_freq, ql.ModifiedFollowing, resolved_dc, index
                    ))

            # Deduplicate and sort helpers strictly by pillar date to avoid QuantLib SEH crashes
            unique_helpers = {}
            for h in helpers:
                unique_helpers[h.pillarDate()] = h
            sorted_helpers = [unique_helpers[d] for d in sorted(unique_helpers.keys())]
            if not sorted_helpers:
                raise ValueError("No valid rate helpers generated from swaps_dict")

            raw_curve = ql.PiecewiseFlatForward(ql_val_date, sorted_helpers, resolved_dc)
            raw_curve.enableExtrapolation()
            # Eagerly bootstrap & freeze inside ql_eval_context so later evaluationDate changes never break lazy curves
            nodes = list(raw_curve.nodes())
            node_dates = [n[0] for n in nodes]
            node_dfs = [float(raw_curve.discount(d)) for d in node_dates]
            if len(node_dates) >= 2:
                curve = ql.DiscountCurve(node_dates, node_dfs, resolved_dc)
                curve.enableExtrapolation()
            else:
                curve = raw_curve
            yts_handle.linkTo(curve)
            return curve, yts_handle

    @staticmethod
    def price_floating_bond(valuation_date, issue_date, maturity_date, spread, curve_handle, benchmark_name='SOFR', frequency='3M', face_val=100.0, fixings=None):
        """
        Prices a floating rate bond linked to an overnight or IBOR benchmark index.
        fixings: Dict or Series of {date: rate} for historical resets.
        """
        from src.pricing.common.ql_context import ql_eval_context

        with ql_eval_context(ql_rates._to_ql_date(valuation_date)) as ql_val_date:
            spec = ql_rates.resolve_benchmark(benchmark_name, yts_handle=curve_handle)
            calendar = spec["calendar"]
            day_count = spec["day_counter"]
            settlement_days = spec["settlement_days"]
            index = spec["index"]
            ql_freq = ql.Period(frequency)

            pricing_date = calendar.advance(ql_val_date, settlement_days, ql.Days)

            schedule = ql.Schedule(
                pricing_date,
                ql_rates._to_ql_date(maturity_date),
                ql_freq,
                calendar,
                ql.Unadjusted,
                ql.Unadjusted,
                ql.DateGeneration.Backward,
                True,
            )

            if fixings is not None:
                for d, r in fixings.items():
                    index.addFixing(ql_rates._to_ql_date(d), r / 100.0)

            bond = ql.FloatingRateBond(settlement_days, face_val, schedule, index, day_count, spreads=[spread])
            bond.setPricingEngine(ql.DiscountingBondEngine(curve_handle))

            try:
                return {
                    'clean_price': bond.cleanPrice(),
                    'dirty_price': bond.dirtyPrice(),
                    'accrued': bond.accruedAmount(),
                    'npv': bond.NPV()
                }
            except RuntimeError as e:
                return {'error': str(e)}

    @staticmethod
    def fetch_curve(curve_ticker: str = "YCSW0490 Index") -> Optional[Dict[str, float]]:
        """
        Fetches a full interest rate curve from Bloomberg using bulkref.
        Defensive: uses field alias maps, falls back to static JSON, returns None on failure.
        """
        try:
            df_bulk = _fetch_bulkref(curve_ticker, "CURVE_TENOR_RATES")
            if df_bulk is None or df_bulk.empty:
                logger.warning(f"bulkref returned empty for {curve_ticker}; trying static fallback")
                return _load_static_fallback(curve_ticker)

            curve_data = df_bulk.pivot(index='position', columns='name', values='value')
            tenor_col = _resolve_field(curve_data.columns, TENOR_FIELD_ALIASES, "Tenor")
            yield_col = _resolve_field(curve_data.columns, YIELD_FIELD_ALIASES, "Mid Yield")

            curve_dict = {}
            for pos in curve_data.index:
                row = curve_data.loc[pos]
                raw_t = row[tenor_col]
                if raw_t is None or (isinstance(raw_t, float) and math.isnan(raw_t)):
                    continue
                t = str(raw_t).strip()
                if not t or t.lower() in ("nan", "none", "null", "<na>"):
                    continue
                try:
                    val = float(row[yield_col])
                    if math.isnan(val):
                        continue
                    curve_dict[t] = val
                except (ValueError, TypeError):
                    continue

            if not curve_dict:
                logger.warning(f"Parsed curve empty for {curve_ticker}; trying static fallback")
                return _load_static_fallback(curve_ticker)
            return curve_dict

        except Exception as e:
            logger.error(f"ql_rates: fetch_curve error for {curve_ticker}: {e}")
            return _load_static_fallback(curve_ticker)

    @staticmethod
    def get_market_swap_rates(curve_ticker: str = "YCSW0490 Index") -> Optional[Dict[str, float]]:
        """Legacy wrapper for fetch_curve."""
        return ql_rates.fetch_curve(curve_ticker)


# Module-level aliases for direct functional access
create_ois_curve = ql_rates.create_ois_curve
fetch_curve = ql_rates.fetch_curve
get_market_swap_rates = ql_rates.get_market_swap_rates
price_floating_bond = ql_rates.price_floating_bond


if __name__ == "__main__":
    pass
