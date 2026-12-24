import csv
import datetime as dt
import logging
import math
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import QuantLib as ql

from src.analytics.engines.swap_pricing_engine import (
    _FREQ_MAP,
    _build_ibor_index,
    _build_ois_index,
    _preserve_index_history,
    _resolve_calendar,
    _resolve_day_counter,
)
from src.backtest.accounting import AccountingLedger
from src.backtest.ledger import CashFlowLedger  # noqa: F401
from src.backtest.ql_curve_cache import (
    bootstrap_curve_from_par_rates,
    get_curve_convention,
    get_discount_factor,
    ql_eval_date,
)
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy
from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.multileg import InstrumentType, MultiLegTrade, value_multileg_trade

logger = logging.getLogger(__name__)

_TENOR_TOKEN_RE = re.compile(r"(\d+)\s*([DWMY])", re.IGNORECASE)
_PILLAR_KEYS: Tuple[Tuple[float, str], ...] = (
    (1.0, "s1_ticker"),
    (2.0, "s2_ticker"),
    (3.0, "s3_ticker"),
    (5.0, "s5_ticker"),
    (7.0, "s7_ticker"),
    (10.0, "s10_ticker"),
    (30.0, "s30_ticker"),
)
_SWAP_FALLBACK_MAP: Dict[str, List[str]] = {
    "USOSFR2 Curncy": ["USSW2 Curncy", "USGG2YR Index", "USGG2Y Index"],
    "USOSFR5 Curncy": ["USSW5 Curncy", "USGG5YR Index", "USGG5Y Index"],
    "USOSFR10 Curncy": ["USSW10 Curncy", "USGG10YR Index", "USGG10Y Index"],
    "USOSFR30 Curncy": ["USSW30 Curncy", "USGG30YR Index", "USGG30Y Index"],
    "US0003M Index": ["USGG3M Index", "USGG3MYR Index"],
    "USDCNH1M Curncy": ["CNH1M Curncy"],
    "USDCNH3M Curncy": ["CNH3M Curncy"],
}


def _parse_tenor_years_from_ticker(ticker: str, default: float = 0.5) -> float:
    clean = str(ticker or "").upper().replace("CURNCY", "")
    matches = _TENOR_TOKEN_RE.findall(clean)
    if not matches:
        return default
    num_s, unit = matches[-1]
    num = float(num_s)
    scale = {"D": 1.0 / 365.0, "W": 7.0 / 365.0, "M": 1.0 / 12.0, "Y": 1.0}
    return num * scale.get(unit.upper(), 1.0)


def _interp_fx_points(
    p1m: float, p3m: float, days_to_expiry: int, interp_method: str
) -> float:
    method = str(interp_method or "linear").lower()
    if method == "flat":
        return float(p1m if days_to_expiry <= 45 else p3m)
    if method == "cubic":
        ratio = max(0.0, (days_to_expiry - 30) / 60.0)
        return float(p1m + (p3m - p1m) * (ratio ** 1.2))
    return float(p1m + (p3m - p1m) * (days_to_expiry - 30) / 60.0)


def _resolve_pair_ccys(
    symbol: str, default_base: str = "USD", default_quote: str = "USD"
) -> Tuple[str, str, str]:
    clean = FXForwardPricer._clean_pair(symbol)
    if len(clean) >= 6:
        pair = clean[:6]
        return pair, pair[:3], pair[3:6]
    return clean, default_base, default_quote


def _curve_forward_fixing(
    index: Any, forecast_handle: ql.YieldTermStructureHandle, ql_cur: ql.Date
) -> float:
    ref_date = forecast_handle.referenceDate()
    q_start = ql_cur if ql_cur >= ref_date else ref_date
    q_end = index.maturityDate(q_start)
    if q_end <= q_start:
        q_end = index.fixingCalendar().advance(q_start, 1, ql.Days)
    return float(
        forecast_handle.forwardRate(q_start, q_end, index.dayCounter(), ql.Simple).rate()
    )


def _trade_notional(trade: dict) -> float:
    t_type = str(trade.get("trade_type", "")).lower()
    if t_type == "multileg" and isinstance(trade.get("multileg_trade"), MultiLegTrade):
        return float(sum(abs(lg.notional) for lg in trade["multileg_trade"].legs))
    if t_type in ("fx_forward_spread", "fx_swap"):
        return float(abs(trade.get("notional_usd", trade.get("notional", 0.0))))
    if t_type == "future":
        if "target_notional" in trade:
            return float(abs(trade["target_notional"]))
        px = float(trade.get("entry_price", 0.0))
        mult = float(trade.get("multiplier", 1.0))
        qty = abs(float(trade.get("num_contracts", 1.0)))
        return px * mult * qty
    if t_type == "option":
        if "notional" in trade:
            return float(abs(trade["notional"]))
        return float(abs(trade.get("strike", 0.0)) * abs(trade.get("multiplier", 100.0)))
    return float(abs(trade.get("notional", 0.0)))


def _normalize_trade_dates(specs: dict, start_date: dt.date, end_date: dt.date) -> None:
    if "entry_date" not in specs:
        specs["entry_date"] = start_date
    else:
        from src.backtest.engine import align_business_date

        aligned_date, rolled = align_business_date(specs["entry_date"])
        if rolled:
            specs["entry_date"] = aligned_date
            specs["calendar_rolled"] = True
    if "expiry" not in specs and "expiry_date" in specs:
        specs["expiry"] = specs["expiry_date"]
    elif "expiry" not in specs:
        specs["expiry"] = end_date


def _apply_fx_defaults(specs: dict) -> None:
    specs["trade_type"] = "FX"
    st = specs.get("spot_ticker") or specs.get("symbol") or specs.get("ticker", "USDCNH Curncy")
    specs.setdefault("symbol", st)
    specs.setdefault("notional", 10_000_000.0)
    specs["spot_ticker"] = st
    specs.setdefault("p1m_ticker", f"{st[:6]}1M Curncy")
    specs.setdefault("p3m_ticker", f"{st[:6]}3M Curncy")
    specs.setdefault("contract_rate", specs.get("entry_price", 7.155))


def _apply_swap_defaults(specs: dict) -> None:
    specs["trade_type"] = "Swap"
    specs.setdefault("notional", 10_000_000.0)
    specs.setdefault("fixed_rate", specs.get("contract_rate", 4.0))
    specs.setdefault("s2_ticker", "USOSFR2 Curncy")
    specs.setdefault("s10_ticker", "USOSFR10 Curncy")
    if "type" not in specs:
        d = str(specs.get("direction", "")).lower()
        specs["type"] = "receiver" if "rec" in d else "payer"
    specs.setdefault("tenor", 10.0)


def _apply_future_defaults(specs: dict) -> None:
    specs["trade_type"] = "Future"
    st = specs.get("spot_ticker") or specs.get("ticker", "ES1 Index")
    specs["spot_ticker"] = st
    specs.setdefault("rf_ticker", "USGG3M Index")
    specs.setdefault("fut_ticker", specs.get("ticker", "ES1 Index"))
    specs.setdefault("entry_price", 5800.0)
    specs.setdefault("multiplier", 50.0)
    if "target_notional" in specs and "num_contracts" not in specs:
        entry_px = float(specs["entry_price"])
        mult = float(specs["multiplier"])
        contracts = round(float(specs["target_notional"]) / (entry_px * mult)) if (entry_px * mult) > 0 else 1
        direction = str(specs.get("direction", "long")).lower()
        specs["num_contracts"] = -contracts if ("short" in direction or "sell" in direction) else contracts
    else:
        specs.setdefault("num_contracts", 1)


class PortfolioBacktester:
    """Unified Backtesting Engine for Multi-Asset Portfolios in base currency."""

    def __init__(
        self,
        start_date: dt.date,
        end_date: dt.date,
        *,
        data_access=dao,
        data_context=None,
        default_slippage_bps: float = 0.0,
        default_bid_ask_bps: float = 0.0,
        unified_access=unified_dao,
        initial_capital: float = 0.0,
        reporting_currency: str = "USD",
    ):
        self.start_date = start_date
        self.end_date = end_date
        self._dao = data_access
        self._unified_dao = unified_access if unified_access is not None else data_access
        if hasattr(data_access, "market"):
            self._unified_dao = data_access
        self.data_context = data_context
        self.default_slippage_bps = default_slippage_bps
        self.default_bid_ask_bps = default_bid_ask_bps
        self.initial_capital = float(initial_capital)
        self.reporting_currency = str(reporting_currency or "USD").strip().upper()
        self.data_snapshot_ids: Dict[str, Any] = {}
        self.trades: List[dict] = []
        self.results: Dict[str, Dict[dt.date, dict]] = {}
        self.data_cache: Dict[str, Dict[dt.date, float]] = {}
        self.daily_curves: Dict[Any, Any] = {}
        self.market_contexts: Dict[dt.date, Dict[str, Any]] = {}
        self.ledgers: Dict[str, AccountingLedger] = {}

    def set_market_context(self, as_of_date: dt.date, market_ctx: Dict[str, Any]) -> None:
        """Register explicit market context snapshot for multi-leg valuation on ``as_of_date``."""
        self.market_contexts[as_of_date] = dict(market_ctx)

    def add_trade(self, trade_id: str, trade_type: str, specs: dict) -> None:
        specs = dict(specs)
        specs["trade_id"] = trade_id
        specs["trade_type"] = trade_type
        _normalize_trade_dates(specs, self.start_date, self.end_date)
        t_type = trade_type.lower()
        if t_type in ("fx", "fx_spot"):
            _apply_fx_defaults(specs)
        elif t_type in ("fx_forward_spread", "fx_swap"):
            specs["trade_type"] = "FX_Forward_Spread"
            specs["spot_ticker"] = specs.get("spot_ticker") or "USDSGD Curncy"
            specs.setdefault("near_points_ticker", "USDSGD3M Curncy")
            specs.setdefault("far_points_ticker", "USDSGD6M Curncy")
            specs.setdefault("notional_usd", specs.get("notional", 50_000_000.0))
            specs.setdefault("pip_scale", 10000.0)
        elif t_type in ("swap", "irs"):
            _apply_swap_defaults(specs)
        elif t_type in ("option", "opt"):
            specs["trade_type"] = "Option"
            specs["spot_ticker"] = specs.get("spot_ticker") or specs.get("ticker", "SPX Index")
            specs.setdefault("rf_ticker", "USGG3M Index")
            specs.setdefault("strike", 5800.0)
            specs.setdefault("multiplier", 100.0)
        elif t_type in ("future", "fut"):
            _apply_future_defaults(specs)
        self.trades.append(specs)

    def add_multileg_trade(self, trade: MultiLegTrade) -> None:
        """Register an atomic ``MultiLegTrade`` valued into ``trade.base_currency``."""
        if not isinstance(trade, MultiLegTrade):
            raise TypeError(f"Expected MultiLegTrade, got {type(trade).__name__}")
        self.trades.append({
            "trade_id": trade.leg_group_id,
            "trade_type": "MultiLeg",
            "multileg_trade": trade,
            "entry_date": trade.entry_date,
            "base_currency": trade.base_currency,
            "currency": trade.base_currency,
            "notional": sum(abs(float(lg.notional)) for lg in trade.legs),
        })

    def _load_alias_candidates(self, ticker: str) -> List[str]:
        candidates = [ticker]
        if hasattr(self._dao, "reference") and hasattr(self._unified_dao.reference, "resolve_canonical"):
            try:
                canonical = self._unified_dao.reference.resolve_canonical(ticker)
                if canonical and canonical not in candidates:
                    candidates.append(canonical)
            except Exception:
                pass
        for alt in _SWAP_FALLBACK_MAP.get(ticker, []):
            if alt not in candidates:
                candidates.append(alt)
        return candidates

    def _query_symbol_history(self, sym: str) -> Optional[pd.DataFrame]:
        policy = (
            self.data_context.policy
            if self.data_context is not None and getattr(self.data_context, "policy", None) is not None
            else AccessPolicy.ANALYSIS
        )
        res = self._unified_dao.market.history(
            symbols=(sym,),
            start=self.start_date,
            end=self.end_date,
            fields=("close_price",),
            policy=policy,
        )
        data = getattr(res, "data", None)
        if data is not None and not getattr(data, "empty", True):
            return data
        if hasattr(res, "require_usable"):
            frame = res.require_usable()
            if frame is not None and not frame.empty:
                return frame
        return None

    def _load_ticker_data(self, ticker: str) -> None:
        """Load one canonical price/rate series into the in-memory cache with alias fallback."""
        alias_candidates = self._load_alias_candidates(ticker)
        frame = pd.DataFrame()
        used_sym = None
        for sym in alias_candidates:
            try:
                loaded = self._query_symbol_history(sym)
                if loaded is not None:
                    frame = loaded
                    used_sym = sym
                    break
            except Exception as exc:
                if sym == ticker and ticker not in _SWAP_FALLBACK_MAP and len(alias_candidates) == 1:
                    raise exc
                continue
        if frame is None or getattr(frame, "empty", True):
            self.data_cache[ticker] = {}
            return
        matched = used_sym if used_sym in frame.columns else (ticker if ticker in frame.columns else frame.columns[0])
        series = pd.to_numeric(frame[matched], errors="coerce").dropna()
        self.data_cache[ticker] = {ts.date(): float(val) for ts, val in series.items()}

    def get_historical_price(self, ticker: str, date_val: dt.date) -> Optional[float]:
        if ticker not in self.data_cache:
            price_cache = getattr(self, "price_cache", None)
            if isinstance(price_cache, dict) and ticker in price_cache:
                raw_ser = price_cache[ticker]
                if isinstance(raw_ser, pd.Series):
                    ser = pd.to_numeric(raw_ser, errors="coerce").dropna()
                    self.data_cache[ticker] = {
                        (ts.date() if hasattr(ts, "date") else ts): float(val)
                        for ts, val in ser.items()
                    }
                elif isinstance(raw_ser, dict):
                    self.data_cache[ticker] = {
                        (k.date() if hasattr(k, "date") else k): float(v)
                        for k, v in raw_ser.items()
                    }
            if ticker not in self.data_cache:
                self._load_ticker_data(ticker)
        return self.data_cache[ticker].get(date_val)

    def _get_required_tickers(self, t: dict) -> list:
        tickers: List[str] = []
        t_type = t["trade_type"].lower()
        if t_type == "fx":
            tickers.extend([t["spot_ticker"], t["p1m_ticker"], t["p3m_ticker"]])
        elif t_type == "swap":
            for _, pk in _PILLAR_KEYS:
                if t.get(pk):
                    tickers.append(t[pk])
            if t.get("fixing_ticker"):
                tickers.append(t["fixing_ticker"])
        elif t_type == "future":
            tickers.extend([t["spot_ticker"], t["fut_ticker"]])
        return list(set(tickers))

    def verify_data_readiness(self) -> bool:
        missing_data: List[str] = []
        all_dates = [
            self.start_date + dt.timedelta(days=i)
            for i in range((self.end_date - self.start_date).days + 1)
        ]
        for t in self.trades:
            for ticker in self._get_required_tickers(t):
                for d in all_dates:
                    if self.get_historical_price(ticker, d) is None:
                        missing_data.append(f"{ticker} missing on {d}")
        if missing_data:
            msg = f"Backtest halted: DataStatus.UNAVAILABLE. First 5 missing: {missing_data[:5]}"
            logger.error(msg)
            raise ValueError(msg)
        return True

    def run_backtest(self, data_context=None) -> None:
        ctx = data_context or getattr(self, "data_context", None)
        if hasattr(self._dao, "snapshot_context"):
            with self._unified_dao.snapshot_context(ctx) as active_ctx:
                self._run_backtest_internal()
                self.data_snapshot_ids = dict(active_ctx.snapshot_ids)
        else:
            self._run_backtest_internal()

    @staticmethod
    def _is_trade_active(t: dict, d: dt.date) -> bool:
        """Return True if trade ``t`` should be valued on ``d`` (unwinds at expiry unless rolling FX)."""
        if d < t["entry_date"]:
            return False
        t_type = str(t.get("trade_type", "")).lower()
        roll_policy = str(t.get("roll_policy", "hold_to_expiry")).lower()
        if t_type == "fx" and roll_policy in {"auto_roll", "constant_maturity"}:
            return True
        active_expiry = t.get("_active_expiry", t.get("expiry"))
        return active_expiry is None or d <= active_expiry

    def _run_backtest_internal(self) -> None:
        all_dates = [
            self.start_date + dt.timedelta(days=i)
            for i in range((self.end_date - self.start_date).days + 1)
        ]
        for t in self.trades:
            self.results[t["trade_id"]] = {}
            t["_active_contract_rate"] = t.get("contract_rate")
            t["_active_expiry"] = t.get("expiry")
            t["_active_entry_date"] = t.get("entry_date")
            t["_roll_history"] = []
        for d in all_dates:
            for t in self.trades:
                if self._is_trade_active(t, d):
                    val = self._value_trade(t, d)
                    if val is not None:
                        self.results[t["trade_id"]][d] = val
        for t in self.trades:
            self._attribute_pnl(t)

    def get_trade_details(self) -> list:
        """Expose the list of trades with their configured execution parameters."""
        return self.trades

    def _value_trade(self, t: dict, d: dt.date) -> Optional[dict]:
        t_type = t["trade_type"].lower()
        if t_type == "fx":
            return self._value_fx(t, d)
        if t_type in ("fx_forward_spread", "fx_swap"):
            return self._value_fx_forward_spread(t, d)
        if t_type == "swap":
            return self._value_swap(t, d)
        if t_type == "future":
            return self._value_future(t, d)
        if t_type == "option":
            return self._value_option(t, d)
        if t_type == "multileg":
            return self._value_multileg(t, d)
        return None

    # -------------------------------------------------------------------------
    # FX Outright Valuation
    # -------------------------------------------------------------------------
    def _resolve_cross_to_base(self, ccy: str, d: dt.date) -> Optional[float]:
        base = self.reporting_currency
        if ccy == base:
            return 1.0
        for tk, invert in ((f"{ccy}{base} Curncy", False), (f"{base}{ccy} Curncy", True)):
            if tk in self.data_cache:
                px = self.data_cache[tk].get(d)
                if px is not None and px > 0.0:
                    return (1.0 / float(px)) if invert else float(px)
        return None

    def _resolve_fx_to_base(
        self, base_ccy: str, quote_ccy: str, spot: float, d: dt.date
    ) -> Optional[float]:
        if spot <= 0.0 or not math.isfinite(spot):
            return None
        if quote_ccy == self.reporting_currency:
            return 1.0
        if base_ccy == self.reporting_currency:
            return 1.0 / spot
        return self._resolve_cross_to_base(quote_ccy, d)

    def _resolve_fx_discount_factor(
        self, t: dict, quote_ccy: str, d: dt.date, active_expiry: dt.date, days_to_expiry: int
    ) -> Optional[float]:
        if days_to_expiry <= 0:
            return 1.0
        r_q: Optional[float] = None
        if t.get("funding_rate") is not None:
            r_q = float(t["funding_rate"])
        elif t.get("ois_ticker"):
            ois_raw = self.get_historical_price(t["ois_ticker"], d)
            if ois_raw is None:
                return None
            unit = str(t.get("rate_unit", "pct")).strip().lower()
            r_q = float(ois_raw) / 100.0 if unit == "pct" else float(ois_raw)
        else:
            try:
                return float(get_discount_factor(quote_ccy, d, days_to_expiry, curve_type="OIS_DISCOUNT"))
            except (LookupError, ValueError):
                if quote_ccy == "USD" and ("USSO3Z Curncy" in self.data_cache or "get_historical_price" in self.__dict__):
                    ois_raw = self.get_historical_price("USSO3Z Curncy", d)
                    if ois_raw is not None:
                        unit = str(t.get("rate_unit", "pct")).strip().lower()
                        r_q = float(ois_raw) / 100.0 if unit == "pct" else float(ois_raw)
        if r_q is None or not math.isfinite(r_q):
            return None
        with ql_eval_date(d) as ql_d:
            ql_exp = ql.Date(active_expiry.day, active_expiry.month, active_expiry.year)
            ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(r_q)), ql.Actual365Fixed()))
            return float(ts.discount(ql_exp))

    def _maybe_roll_fx_trade(
        self, t: dict, d: dt.date, spot: float, forward_rate: float, market_impact_bps: float
    ) -> Tuple[bool, dt.date, float]:
        active_expiry = t.get("_active_expiry") or t.get("expiry") or t.get("expiry_date")
        active_rate = t.get("_active_contract_rate", t["contract_rate"])
        days_to_expiry = (active_expiry - d).days
        roll_policy = str(t.get("roll_policy", "hold_to_expiry")).lower()
        should_roll = (
            roll_policy == "constant_maturity"
            or (roll_policy == "auto_roll" and days_to_expiry <= t.get("roll_days_before_expiry", 3))
        )
        if not (should_roll and d < self.end_date):
            return False, active_expiry, active_rate
        roll_cost_bps = float(t.get("roll_cost_bps", 0.0))
        roll_tenor_days = int(t.get("roll_tenor_days", 30))
        dir_sign = 1.0 if str(t.get("direction", "long")).lower() == "long" else -1.0
        roll_friction = spot * ((roll_cost_bps + market_impact_bps) / 10000.0)
        new_rate = forward_rate + roll_friction * dir_sign
        new_expiry = d + dt.timedelta(days=roll_tenor_days)
        t["_active_contract_rate"] = new_rate
        t["_active_expiry"] = new_expiry
        t["_active_entry_date"] = d
        t.setdefault("_roll_history", []).append({
            "roll_date": d,
            "old_contract_rate": active_rate,
            "new_contract_rate": new_rate,
            "old_expiry": active_expiry,
            "new_expiry": new_expiry,
            "roll_cost_bps": roll_cost_bps,
            "market_impact_bps": market_impact_bps,
        })
        return True, new_expiry, new_rate

    def _value_fx(self, t: dict, d: dt.date) -> Optional[dict]:
        symbol = t.get("symbol") or t.get("spot_ticker") or t.get("ticker", "USDCNH Curncy")
        spot = self.get_historical_price(t.get("spot_ticker") or symbol, d)
        p1m = self.get_historical_price(t.get("p1m_ticker") or t.get("pts_1m_ticker") or f"{symbol[:6]}1M Curncy", d)
        p3m = self.get_historical_price(t.get("p3m_ticker") or t.get("pts_3m_ticker") or f"{symbol[:6]}3M Curncy", d)
        if spot is None or p1m is None or p3m is None:
            return None
        _, base_ccy, quote_ccy = _resolve_pair_ccys(symbol)
        fx_to_base = self._resolve_fx_to_base(base_ccy, quote_ccy, float(spot), d)
        if fx_to_base is None:
            return None
        notional = float(t.get("notional", 1_000_000.0))
        gamma = float(t.get("impact_gamma", 0.5 if "adv" in t else 0.0))
        impact_bps = gamma * float(t.get("daily_vol", 0.005)) * math.sqrt(max(0.0, notional) / max(1.0, float(t.get("adv", 500_000_000.0)))) * 10000.0
        cost_factor = (float(t.get("slippage_bps", self.default_slippage_bps)) + float(t.get("bid_ask_spread_bps", self.default_bid_ask_bps)) / 2.0 + impact_bps) / 10000.0
        active_expiry = t.get("_active_expiry") or t.get("expiry") or t.get("expiry_date")
        pts = _interp_fx_points(p1m, p3m, (active_expiry - d).days, t.get("interpolation_method", "linear"))
        forward_rate = FXForwardPricer.points_to_outright(spot, pts, symbol)
        rolled_today, active_expiry, active_rate = self._maybe_roll_fx_trade(t, d, float(spot), forward_rate, impact_bps)
        days_to_expiry = (active_expiry - d).days
        df_q = self._resolve_fx_discount_factor(t, quote_ccy, d, active_expiry, days_to_expiry)
        if df_q is None:
            return None
        dir_sign = 1.0 if str(t.get("direction", "long")).lower() == "long" else -1.0
        effective_contract_rate = active_rate + float(spot) * cost_factor * dir_sign
        npv_native = dir_sign * (forward_rate - effective_contract_rate) * notional * df_q
        roll_pnl_native = -float(spot) * ((float(t.get("roll_cost_bps", 0.0)) + impact_bps) / 10000.0) * notional * df_q if rolled_today else 0.0
        return {
            "spot": float(spot), "p1m": float(p1m), "p3m": float(p3m), "days_to_expiry": days_to_expiry,
            "pts": pts, "forward_rate": forward_rate, "effective_contract_rate": effective_contract_rate,
            "market_impact_bps": impact_bps, "discount_factor": df_q, "fx_to_base": fx_to_base,
            "native_currency": quote_ccy, "base_currency": self.reporting_currency, "base_converted": True,
            "npv_native": npv_native, "npv": npv_native * fx_to_base,
            "roll_execution_pnl_native": roll_pnl_native, "roll_execution_pnl": roll_pnl_native * fx_to_base,
            "rolled_today": rolled_today, "roll_count": len(t.get("_roll_history", [])),
        }

    # -------------------------------------------------------------------------
    # FX Forward-Forward Spread Valuation
    # -------------------------------------------------------------------------
    def _resolve_spread_df_far(self, t: dict, quote_ccy: str, d: dt.date, far_yrs: float) -> Optional[float]:
        if t.get("quote_rate") is not None:
            q_rate = float(t["quote_rate"])
            if not math.isfinite(q_rate) or (1.0 + q_rate * far_yrs) <= 0.0:
                return None
            return 1.0 / (1.0 + q_rate * far_yrs)
        try:
            return float(get_discount_factor(quote_ccy, d, max(0, int(round(far_yrs * 365.0))), curve_type="OIS_DISCOUNT"))
        except (LookupError, ValueError):
            return None

    def _value_fx_forward_spread(self, t: dict, d: dt.date) -> Optional[dict]:
        spot = self.get_historical_price(t["spot_ticker"], d)
        near_pts = self.get_historical_price(t["near_points_ticker"], d)
        far_pts = self.get_historical_price(t["far_points_ticker"], d)
        if spot is None or near_pts is None or far_pts is None:
            return None
        _, base_ccy, quote_ccy = _resolve_pair_ccys(t["spot_ticker"])
        fx_to_base = self._resolve_fx_to_base(base_ccy, quote_ccy, float(spot), d)
        if fx_to_base is None:
            return None
        pip_scale = float(t.get("pip_scale") or FXForwardPricer.pip_scale(t["spot_ticker"]))
        notional_usd = float(t.get("notional_usd", 50_000_000.0))
        direction = 1.0 if str(t.get("direction", "long")).lower() in ("long", "buy") else -1.0
        if "entry_near_points" not in t:
            raw_near = self.get_historical_price(t["near_points_ticker"], t["entry_date"])
            t["entry_near_points"] = near_pts if raw_near is None else raw_near
        if "entry_far_points" not in t:
            raw_far = self.get_historical_price(t["far_points_ticker"], t["entry_date"])
            t["entry_far_points"] = far_pts if raw_far is None else raw_far
        entry_near, entry_far = t["entry_near_points"], t["entry_far_points"]
        curr_spread_pts = float(far_pts) - float(near_pts)
        pts_change = (curr_spread_pts - (float(entry_far) - float(entry_near))) * direction
        pnl_curve_roll_native = notional_usd * (pts_change / pip_scale)
        far_yrs = float(t.get("far_tenor_years") or _parse_tenor_years_from_ticker(t["far_points_ticker"], default=0.5))
        df_far = self._resolve_spread_df_far(t, quote_ccy, d, far_yrs)
        if df_far is None:
            return None
        pnl_curve_roll = pnl_curve_roll_native * df_far * fx_to_base
        tn_bps = float(t.get("tn_rate_diff_bps", t.get("tn_financing_bps", 0.0)))
        days_held = max(0, (d - t["entry_date"]).days)
        pnl_financing = -direction * notional_usd * (tn_bps / 10000.0) * (days_held / 360.0)
        npv = pnl_curve_roll + pnl_financing
        return {
            "spot": float(spot), "near_points": float(near_pts), "far_points": float(far_pts),
            "spread_points": curr_spread_pts, "df_far": df_far, "fx_to_base": fx_to_base,
            "native_currency": quote_ccy, "base_currency": self.reporting_currency, "base_converted": True,
            "pnl_curve_roll_native": pnl_curve_roll_native, "pnl_curve_roll": pnl_curve_roll,
            "pnl_spot_residual": 0.0, "pnl_financing": pnl_financing, "npv": npv,
        }

    # -------------------------------------------------------------------------
    # Swap Valuation & Dual-Curve QuantLib Helpers
    # -------------------------------------------------------------------------
    @staticmethod
    def _interpolate_swap_rate(pillars: dict[float, float], maturity: float) -> float:
        """Interpolate par rate from ``{tenor_in_years: rate_in_pct}`` with flat wings."""
        if not pillars:
            return 0.0
        sorted_tenors = sorted(pillars.keys())
        if maturity <= sorted_tenors[0]:
            return float(pillars[sorted_tenors[0]])
        if maturity >= sorted_tenors[-1]:
            return float(pillars[sorted_tenors[-1]])
        for i in range(len(sorted_tenors) - 1):
            t_low, t_high = sorted_tenors[i], sorted_tenors[i + 1]
            if t_low <= maturity <= t_high:
                if t_high == t_low:
                    return float(pillars[t_low])
                r_low, r_high = pillars[t_low], pillars[t_high]
                return float(r_low + (r_high - r_low) * (maturity - t_low) / (t_high - t_low))
        return float(pillars[sorted_tenors[-1]])

    def _collect_swap_pillars(self, t: dict, d: dt.date) -> dict[float, float]:
        pillars: dict[float, float] = {}
        for tenor_yr, key in _PILLAR_KEYS:
            if t.get(key):
                val = self.get_historical_price(t[key], d)
                if val is not None:
                    pillars[tenor_yr] = float(val)
        if 10.0 not in pillars and t.get("usgg10_ticker"):
            usgg10 = self.get_historical_price(t["usgg10_ticker"], d)
            if usgg10 is not None:
                pillars[10.0] = float(usgg10) + float(t.get("swap_spread", -0.4108))
        return pillars

    def _build_swap_tenor_map(
        self, t: dict, d: dt.date, pillars: dict[float, float], is_ois: bool
    ) -> Dict[str, float]:
        tenor_map: Dict[str, float] = {}
        for yr, rate_val in sorted(pillars.items()):
            lbl = f"{int(round(yr))}Y" if abs(yr - round(yr)) < 1e-6 else f"{max(1, int(round(yr * 12.0)))}M"
            tenor_map[lbl] = float(rate_val)
        if t.get("fixing_ticker"):
            fv = self.get_historical_price(t["fixing_ticker"], d)
            if fv is not None and math.isfinite(float(fv)):
                anchor = "1D" if is_ois else "3M"
                tenor_map.setdefault(anchor, float(fv))
        return tenor_map

    def _get_or_build_swap_curves(
        self, ccy: str, d: dt.date, tenor_map: Dict[str, float], is_ois: bool, t: dict
    ) -> Tuple[ql.YieldTermStructureHandle, ql.YieldTermStructureHandle]:
        cache_key = (d, ccy, tuple(sorted(tenor_map.items())), is_ois)
        cached = self.daily_curves.get(cache_key)
        if isinstance(cached, tuple) and len(cached) == 2:
            return cached
        rate_unit = str(t.get("rate_unit", "pct")).strip().lower()
        disc_h = bootstrap_curve_from_par_rates(
            ccy, d, tenor_map, curve_type="OIS_DISCOUNT", rate_unit=rate_unit
        )
        fc_h = (
            disc_h
            if is_ois
            else bootstrap_curve_from_par_rates(
                ccy, d, tenor_map, curve_type="IBOR_FORECAST", discount_handle=disc_h, rate_unit=rate_unit
            )
        )
        self.daily_curves[cache_key] = (disc_h, fc_h)
        return disc_h, fc_h

    def _populate_swap_fixings(
        self, t: dict, index: Any, eff_dt: dt.date, val_dt: dt.date, forecast_handle: ql.YieldTermStructureHandle
    ) -> None:
        fixing_tk = t.get("fixing_ticker")
        unit = str(t.get("fixing_rate_unit", t.get("rate_unit", "pct"))).strip().lower()
        cur_dt = eff_dt - dt.timedelta(days=7)
        last_fix: Optional[float] = None
        last_fix_dt: Optional[dt.date] = None
        while cur_dt <= val_dt:
            ql_cur = ql.Date(cur_dt.day, cur_dt.month, cur_dt.year)
            if index.isValidFixingDate(ql_cur):
                fv = self.get_historical_price(fixing_tk, cur_dt) if fixing_tk else None
                if fv is not None and math.isfinite(float(fv)):
                    fix_rate = float(fv) / 100.0 if unit == "pct" else float(fv)
                elif last_fix is not None and last_fix_dt is not None and (cur_dt - last_fix_dt).days <= 5:
                    fix_rate = last_fix
                else:
                    fix_rate = _curve_forward_fixing(index, forecast_handle, ql_cur)
                last_fix, last_fix_dt = fix_rate, cur_dt
                index.addFixing(ql_cur, fix_rate, True)
            cur_dt += dt.timedelta(days=1)

    def _build_and_price_ql_swap(
        self, t: dict, d: dt.date, ccy: str, is_ois: bool,
        disc_h: ql.YieldTermStructureHandle, fc_h: ql.YieldTermStructureHandle,
    ) -> Tuple[float, float, float, float, float, float]:
        conv = get_curve_convention(ccy)
        cal = _resolve_calendar(conv.calendar_name)
        eff_dt = t.get("effective_date", t["entry_date"])
        ql_eff = ql.Date(eff_dt.day, eff_dt.month, eff_dt.year)
        sett = ql_eff if "effective_date" in t else cal.advance(ql_eff, conv.settlement_days, ql.Days)
        mat_dt = t.get("maturity_date")
        mat = ql.Date(mat_dt.day, mat_dt.month, mat_dt.year) if mat_dt else cal.advance(sett, int(round(t["tenor"])), ql.Years)
        factor = 1.0 if str(t["type"]).lower() == "payer" else -1.0
        tc_rate = (float(t.get("slippage_bps", self.default_slippage_bps)) + float(t.get("bid_ask_spread_bps", self.default_bid_ask_bps)) / 2.0) / 10000.0
        eff_fixed = (float(t["fixed_rate"]) / 100.0) + tc_rate * factor
        index = _build_ois_index(conv, fc_h) if is_ois else _build_ibor_index(conv, fc_h)
        with _preserve_index_history([index.name()]):
            self._populate_swap_fixings(t, index, eff_dt, d, fc_h)
            if is_ois:
                ois_dc = _resolve_day_counter(conv.ois_day_count)
                sched = ql.Schedule(sett, mat, ql.Period(1, ql.Years), cal, ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False)
                side = ql.OvernightIndexedSwap.Payer if factor > 0 else ql.OvernightIndexedSwap.Receiver
                swap = ql.OvernightIndexedSwap(side, float(t["notional"]), sched, eff_fixed, ois_dc, index)
                swap.setPricingEngine(ql.DiscountingSwapEngine(disc_h))
                float_leg = swap.overnightLeg()
            else:
                f_sched = ql.Schedule(sett, mat, ql.Period(_FREQ_MAP[conv.fixed_freq]), cal, ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False)
                fl_sched = ql.Schedule(sett, mat, ql.Period(_FREQ_MAP[conv.float_freq]), cal, ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False)
                side = ql.VanillaSwap.Payer if factor > 0 else ql.VanillaSwap.Receiver
                swap = ql.VanillaSwap(side, float(t["notional"]), f_sched, eff_fixed, _resolve_day_counter(conv.fixed_day_count), fl_sched, index, 0.0, _resolve_day_counter(conv.float_day_count))
                swap.setPricingEngine(ql.DiscountingSwapEngine(disc_h))
                float_leg = swap.floatingLeg()
            ql_d = ql.Date(d.day, d.month, d.year)
            dirty = float(swap.NPV())
            acc_f = abs(float(ql.CashFlows.accruedAmount(swap.fixedLeg(), False, ql_d)))
            acc_fl = abs(float(ql.CashFlows.accruedAmount(float_leg, False, ql_d)))
            annuity = abs(float(swap.fixedLegBPS())) * 10000.0 / float(t["notional"]) if float(t["notional"]) > 0 else 0.0
            return dirty, float(swap.fairRate()) * 100.0, annuity, acc_f, acc_fl, (acc_f - acc_fl) * (-factor)

    def _resolve_swap_fx_to_base(self, t: dict, ccy: str, d: dt.date) -> Tuple[Optional[float], bool]:
        if ccy == self.reporting_currency:
            return 1.0, True
        fx_tk = t.get("fx_ticker") or t.get("fx_spot_ticker")
        if fx_tk:
            spot = self.get_historical_price(fx_tk, d)
            if spot is None or float(spot) <= 0.0:
                return None, False
            pair, base_c, quote_c = _resolve_pair_ccys(fx_tk)
            if len(pair) == 6 and quote_c == self.reporting_currency:
                return float(spot), True
            if len(pair) == 6 and base_c == self.reporting_currency:
                return 1.0 / float(spot), True
            return (float(spot) if t.get("fx_quote_mode") == "usd_per_ccy" else 1.0 / float(spot)), True
        cross = self._resolve_cross_to_base(ccy, d)
        return (cross, True) if cross is not None else (1.0, False)

    def _value_swap(self, t: dict, d: dt.date) -> Optional[dict]:
        pillars = self._collect_swap_pillars(t, d)
        if len(pillars) < 2:
            return None
        ccy = str(t.get("currency", "USD")).strip().upper()
        fx_to_base, base_converted = self._resolve_swap_fx_to_base(t, ccy, d)
        if fx_to_base is None:
            return None
        is_ois = (
            str(t.get("swap_type", "")).lower() == "ois"
            or "sofr" in str(t.get("index", "")).lower()
            or "sofr" in str(t.get("floating_leg_benchmark", "")).lower()
            or "usosfr" in str(t.get("s2_ticker", "")).lower()
            or "usosfr" in str(t.get("s10_ticker", "")).lower()
        )
        days_elapsed = (d - t["entry_date"]).days
        rem_mat = float(t["tenor"]) if str(t.get("roll_policy", "")).lower() == "constant_maturity" else max(0.0, float(t["tenor"]) - days_elapsed / 365.25)
        tenor_map = self._build_swap_tenor_map(t, d, pillars, is_ois)
        with ql_eval_date(d):
            disc_h, fc_h = self._get_or_build_swap_curves(ccy, d, tenor_map, is_ois, t)
            dirty_native, rate_interp, annuity, acc_f, acc_fl, net_acc_native = self._build_and_price_ql_swap(t, d, ccy, is_ois, disc_h, fc_h)
        clean_native = dirty_native - net_acc_native
        return {
            "s2": pillars.get(2.0, self._interpolate_swap_rate(pillars, 2.0)),
            "s10": pillars.get(10.0, self._interpolate_swap_rate(pillars, 10.0)),
            "pillars": pillars, "maturity": rem_mat, "annuity": annuity or rem_mat, "rate_interp": rate_interp,
            "fx_to_base": fx_to_base, "native_currency": ccy, "base_currency": self.reporting_currency,
            "base_converted": base_converted, "npv_native": dirty_native, "clean_npv_native": clean_native,
            "net_accrued_native": net_acc_native, "npv": dirty_native * fx_to_base,
            "dirty_npv": dirty_native * fx_to_base, "clean_npv": clean_native * fx_to_base,
            "accrued_fixed": acc_f * fx_to_base, "accrued_float": acc_fl * fx_to_base,
            "net_accrued": net_acc_native * fx_to_base,
        }

    # -------------------------------------------------------------------------
    # Future & Option Valuation (Zero-Mock)
    # -------------------------------------------------------------------------
    def _value_future(self, t: dict, d: dt.date) -> Optional[dict]:
        spot = self.get_historical_price(t["spot_ticker"], d)
        rf = self.get_historical_price(t["rf_ticker"], d)
        market_fut = self.get_historical_price(t["fut_ticker"], d)
        if spot is None or rf is None:
            return None
        rf_rate = float(rf) / 100.0
        with ql_eval_date(d) as ql_d:
            ql_exp = ql.Date(t["expiry"].day, t["expiry"].month, t["expiry"].year)
            tau = float(ql.Actual365Fixed().yearFraction(ql_d, ql_exp))
        div_y = float(t.get("div_yield", 0.015))
        price = float(market_fut) if market_fut is not None else float(spot) * math.exp((rf_rate - div_y) * tau)
        num_contracts = float(t.get("num_contracts", 1))
        multiplier = float(t.get("multiplier", 1.0))
        tick_size = float(t.get("tick_size", 0.25))
        return {
            "spot": float(spot), "rf": rf_rate, "tau": tau, "price": price,
            "npv": (price - float(t["entry_price"])) * multiplier * num_contracts,
            "total_notional": float(spot) * multiplier * num_contracts,
            "initial_margin_total": float(t.get("initial_margin", 0.0)) * num_contracts,
            "cost_of_carry": float(spot) * (math.exp((rf_rate - div_y) * tau) - 1.0),
            "ticks_gained": (price - float(t["entry_price"])) / tick_size if tick_size else 0.0,
            "num_contracts": num_contracts, "native_currency": str(t.get("currency", "USD")).upper(),
            "base_currency": self.reporting_currency, "base_converted": str(t.get("currency", "USD")).upper() == self.reporting_currency,
            "fx_to_base": 1.0,
        }

    def _resolve_option_vol_and_rf(self, t: dict, d: dt.date) -> Tuple[Optional[float], Optional[float]]:
        vol_raw = t.get("vol") if t.get("vol") is not None else t.get("base_vol")
        if vol_raw is None and t.get("vol_ticker"):
            tk_vol = self.get_historical_price(t["vol_ticker"], d)
            if tk_vol is not None:
                v_unit = str(t.get("vol_unit", "pct")).strip().lower()
                vol_raw = float(tk_vol) / 100.0 if v_unit == "pct" else float(tk_vol)
        if vol_raw is None or not math.isfinite(float(vol_raw)) or float(vol_raw) <= 0.0:
            return None, None
        rf_raw = t.get("rf")
        if rf_raw is None and t.get("rf_ticker"):
            tk_rf = self.get_historical_price(t["rf_ticker"], d)
            if tk_rf is None:
                return None, None
            r_unit = str(t.get("rate_unit", "pct")).strip().lower()
            rf_raw = float(tk_rf) / 100.0 if r_unit == "pct" else float(tk_rf)
        if rf_raw is None or not math.isfinite(float(rf_raw)):
            return None, None
        return float(vol_raw), float(rf_raw)

    def _price_ql_option(
        self, t: dict, d: dt.date, spot: float, rf_rate: float, vol: float
    ) -> Tuple[float, float, float, float, float, float]:
        with ql_eval_date(d) as ql_d:
            ql_exp = ql.Date(t["expiry"].day, t["expiry"].month, t["expiry"].year)
            is_call = str(t.get("option_type", "call")).lower() == "call"
            if ql_exp <= ql_d:
                pay = max(0.0, spot - float(t["strike"])) if is_call else max(0.0, float(t["strike"]) - spot)
                return pay, 0.0, 0.0, 0.0, 0.0, 0.0
            dc = ql.Actual365Fixed()
            cal = ql.UnitedStates(ql.UnitedStates.Settlement)
            proc = ql.BlackScholesMertonProcess(
                ql.QuoteHandle(ql.SimpleQuote(spot)),
                ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(float(t.get("div_yield", 0.015)))), dc)),
                ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(rf_rate)), dc)),
                ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_d, cal, ql.QuoteHandle(ql.SimpleQuote(vol)), dc)),
            )
            opt = ql.VanillaOption(
                ql.PlainVanillaPayoff(ql.Option.Call if is_call else ql.Option.Put, float(t["strike"])),
                ql.EuropeanExercise(ql_exp),
            )
            opt.setPricingEngine(ql.AnalyticEuropeanEngine(proc))
            return float(opt.NPV()), float(opt.delta()), float(opt.gamma()), float(opt.vega()), float(opt.theta()), float(opt.rho())

    def _value_option(self, t: dict, d: dt.date) -> Optional[dict]:
        spot = self.get_historical_price(t["spot_ticker"], d)
        if spot is None:
            return None
        vol, rf_rate = self._resolve_option_vol_and_rf(t, d)
        if vol is None or rf_rate is None:
            return None
        raw_dir = t.get("direction", "long")
        dir_sign = (-1.0 if float(raw_dir) < 0 else 1.0) if isinstance(raw_dir, (int, float)) else (-1.0 if str(raw_dir).strip().lower() in ("short", "sell") else 1.0)
        mult = float(t["multiplier"]) if "multiplier" in t else float(t.get("notional", 100.0))
        price, delta, gamma, vega, theta, rho = self._price_ql_option(t, d, float(spot), rf_rate, vol)
        tc_bps = float(t.get("slippage_bps", self.default_slippage_bps)) + float(t.get("bid_ask_spread_bps", self.default_bid_ask_bps)) / 2.0
        tc_cost = abs(price * mult) * (tc_bps / 10000.0) if d == t.get("entry_date") else 0.0
        ccy = str(t.get("currency", "USD")).upper()
        return {
            "spot": float(spot), "rf": rf_rate, "vol": vol, "price": price, "multiplier": mult,
            "direction_sign": dir_sign, "npv": dir_sign * price * mult,
            "transaction_cost": tc_cost, "delta": dir_sign * delta, "gamma": dir_sign * gamma,
            "vega": dir_sign * vega, "theta": dir_sign * theta, "rho": dir_sign * rho,
            "native_currency": ccy, "base_currency": self.reporting_currency,
            "base_converted": ccy == self.reporting_currency, "fx_to_base": 1.0,
        }

    # -------------------------------------------------------------------------
    # Atomic MultiLeg Valuation & Market Context Assembly
    # -------------------------------------------------------------------------
    def _build_multileg_market_ctx(self, trade: MultiLegTrade, d: dt.date) -> Dict[str, Any]:
        raw = self.market_contexts.get(d, {})
        ctx: Dict[str, Any] = {
            k: (dict(v) if isinstance(v, dict) else v) for k, v in raw.items()
        }
        fx_spots = ctx.setdefault("fx_spots", {})
        prices = ctx.setdefault("prices", {})
        if hasattr(self._unified_dao, "market") and "data_access" not in ctx:
            ctx["data_access"] = self._unified_dao
        for tk, series in self.data_cache.items():
            if d in series:
                prices.setdefault(tk, float(series[d]))
                clean = FXForwardPricer._clean_pair(tk)
                if len(clean) == 6:
                    fx_spots.setdefault(clean, float(series[d]))
        for leg in trade.legs:
            if leg.instrument_type in (InstrumentType.EQUITY, InstrumentType.FUTURE) and leg.symbol not in prices:
                if hasattr(self._unified_dao, "market"):
                    px = self.get_historical_price(leg.symbol, d)
                    if px is not None:
                        prices[leg.symbol] = float(px)
        return ctx

    def _value_multileg(self, t: dict, d: dt.date) -> Optional[dict]:
        trade: MultiLegTrade = t["multileg_trade"]
        market_ctx = self._build_multileg_market_ctx(trade, d)
        vr = value_multileg_trade(trade, d, market_ctx)
        if not vr.is_valid() or vr.value is None:
            return None
        ml_val = vr.value
        leg_ccys = sorted({lv.native_currency for lv in ml_val.leg_valuations})
        return {
            "npv": float(ml_val.total_pv_base),
            "npv_native": float(ml_val.total_pv_base),
            "clean_npv": float(ml_val.total_clean_value_base),
            "net_accrued": float(ml_val.total_accrued_value_base),
            "greeks_base": dict(ml_val.greeks_base),
            "leg_valuations": [lv.model_dump() for lv in ml_val.leg_valuations],
            "native_currencies": leg_ccys,
            "native_currency": ml_val.base_currency,
            "base_currency": ml_val.base_currency,
            "base_converted": (ml_val.base_currency == self.reporting_currency),
            "fx_to_base": 1.0,
            "pricing_model": vr.pricing_model,
            "_market_ctx": market_ctx,
        }

    # -------------------------------------------------------------------------
    # PnL Decomposition & AccountingLedger Reconciliation
    # -------------------------------------------------------------------------
    def _attribute_fx_pnl(self, t: dict, prev: dict, curr: dict) -> None:
        fx_curr, fx_prev = float(curr.get("fx_to_base", 1.0)), float(prev.get("fx_to_base", 1.0))
        df_curr = float(curr.get("discount_factor", 1.0))
        prev_native = float(prev.get("npv_native", prev["npv"] / fx_prev if fx_prev else 0.0))
        pnl_fx_conv = prev_native * (fx_curr - fx_prev)
        dir_sign = 1.0 if str(t.get("direction", "long")).lower() == "long" else -1.0
        notional = float(t["notional"])
        pip_scale = float(t.get("pip_scale") or FXForwardPricer.pip_scale(t.get("symbol") or t.get("spot_ticker", "")))
        pts_prev_curr = _interp_fx_points(prev["p1m"], prev["p3m"], curr["days_to_expiry"], t.get("interpolation_method", "linear"))
        pnl_spot = dir_sign * (curr["spot"] - prev["spot"]) * notional * df_curr * fx_curr
        pnl_carry = dir_sign * ((pts_prev_curr - prev["pts"]) / pip_scale) * notional * df_curr * fx_curr
        pnl_shift = dir_sign * ((curr["pts"] - pts_prev_curr) / pip_scale) * notional * df_curr * fx_curr
        pnl_roll = float(curr.get("roll_execution_pnl", 0.0))
        curr.update({"pnl_spot": pnl_spot, "pnl_carry": pnl_carry, "pnl_shift": pnl_shift, "pnl_roll": pnl_roll, "pnl_fx_conversion": pnl_fx_conv})
        if curr.get("rolled_today", False):
            curr["daily_pnl"] = pnl_spot + pnl_carry + pnl_shift + pnl_roll + pnl_fx_conv
            curr["pnl_residual"] = 0.0
        else:
            curr["daily_pnl"] = curr["npv"] - prev["npv"]
            curr["pnl_residual"] = curr["daily_pnl"] - (pnl_spot + pnl_carry + pnl_shift + pnl_fx_conv)

    def _attribute_fx_spread_pnl(self, prev: dict, curr: dict) -> None:
        total_pnl = curr["npv"] - prev["npv"]
        pnl_curve = curr["pnl_curve_roll"] - prev["pnl_curve_roll"]
        pnl_fin = curr["pnl_financing"] - prev["pnl_financing"]
        curr.update({
            "daily_pnl": total_pnl,
            "pnl_curve": pnl_curve,
            "pnl_carry": pnl_fin,
            "pnl_spot": 0.0,
            "pnl_fx_conversion": 0.0,
            "pnl_residual": total_pnl - (pnl_curve + pnl_fin),
        })

    def _attribute_swap_pnl(self, t: dict, prev: dict, curr: dict) -> None:
        total_pnl = curr["npv"] - prev["npv"]
        fx_curr, fx_prev = float(curr.get("fx_to_base", 1.0)), float(prev.get("fx_to_base", 1.0))
        prev_native = float(prev.get("npv_native", prev["npv"] / fx_prev if fx_prev else 0.0))
        pnl_fx_conv = prev_native * (fx_curr - fx_prev)
        prev_pillars = prev.get("pillars")
        if prev_pillars:
            rate_prev_curr = self._interpolate_swap_rate(prev_pillars, curr["maturity"])
        elif curr["maturity"] >= 10.0:
            rate_prev_curr = prev["s10"]
        elif curr["maturity"] <= 2.0:
            rate_prev_curr = prev["s2"]
        else:
            rate_prev_curr = prev["s2"] + (prev["s10"] - prev["s2"]) * (curr["maturity"] - 2.0) / 8.0
        factor = 1.0 if str(t["type"]).lower() == "payer" else -1.0
        notional = float(t["notional"])
        pnl_shift = factor * ((curr["rate_interp"] - rate_prev_curr) / 100.0) * notional * curr["annuity"] * fx_curr
        pnl_rolldown = factor * ((rate_prev_curr - prev["rate_interp"]) / 100.0) * notional * curr["annuity"] * fx_curr
        pnl_decay = factor * ((prev["rate_interp"] - float(t["fixed_rate"])) / 100.0) * notional * (prev["maturity"] - curr["maturity"]) * fx_curr
        curr.update({
            "daily_pnl": total_pnl, "pnl_shift": pnl_shift, "pnl_rolldown": pnl_rolldown,
            "pnl_decay": pnl_decay, "pnl_fx_conversion": pnl_fx_conv,
            "pnl_residual": total_pnl - (pnl_shift + pnl_rolldown + pnl_decay + pnl_fx_conv),
        })

    def _attribute_future_pnl(self, t: dict, prev: dict, curr: dict) -> None:
        total_pnl = curr["npv"] - prev["npv"]
        div_y = float(t.get("div_yield", 0.015))
        scale = float(t.get("multiplier", 1.0)) * float(curr.get("num_contracts", t.get("num_contracts", 1.0)))
        px_spot = curr["spot"] * math.exp((prev["rf"] - div_y) * prev["tau"])
        px_rate = curr["spot"] * math.exp((curr["rf"] - div_y) * prev["tau"])
        pnl_spot = (px_spot - prev["price"]) * scale
        pnl_rate = (px_rate - px_spot) * scale
        pnl_time = (curr["price"] - px_rate) * scale
        curr.update({
            "daily_pnl": total_pnl, "pnl_spot": pnl_spot, "pnl_rate": pnl_rate,
            "pnl_time": pnl_time, "pnl_residual": total_pnl - (pnl_spot + pnl_rate + pnl_time),
        })

    def _attribute_option_pnl(self, t: dict, prev_d: dt.date, d: dt.date, prev: dict, curr: dict) -> None:
        tc = float(curr.get("transaction_cost", 0.0))
        total_pnl = (curr["npv"] - prev["npv"]) - tc
        mult = float(curr.get("multiplier", t.get("multiplier", t.get("notional", 100.0))))
        d_s, d_vol, d_r = curr["spot"] - prev["spot"], curr["vol"] - prev["vol"], curr["rf"] - prev["rf"]
        pnl_delta = prev["delta"] * d_s * mult
        pnl_gamma = 0.5 * prev["gamma"] * (d_s ** 2) * mult
        pnl_vega = prev["vega"] * d_vol * mult
        pnl_theta = prev["theta"] * (d - prev_d).days * mult / 365.25
        pnl_rho = prev["rho"] * d_r * mult
        pnl_tc = -tc
        curr.update({
            "daily_pnl": total_pnl, "pnl_delta": pnl_delta, "pnl_gamma": pnl_gamma,
            "pnl_vega": pnl_vega, "pnl_theta": pnl_theta, "pnl_rho": pnl_rho,
            "pnl_tc": pnl_tc,
            "pnl_residual": total_pnl - (pnl_delta + pnl_gamma + pnl_vega + pnl_theta + pnl_rho + pnl_tc),
        })

    def _multileg_step_decomposition(
        self, trade: MultiLegTrade, prev_d: dt.date, prev: dict, curr: dict
    ) -> Tuple[float, float, float]:
        prev_ctx = prev.get("_market_ctx", {})
        curr_ctx = curr.get("_market_ctx", {})
        v0 = float(prev["npv"])
        v_end = float(curr["npv"])
        ctx_spot = {**prev_ctx, "fx_spots": curr_ctx.get("fx_spots", prev_ctx.get("fx_spots")), "prices": curr_ctx.get("prices", prev_ctx.get("prices"))}
        vr_s = value_multileg_trade(trade, prev_d, ctx_spot)
        v_spot = float(vr_s.value.total_pv_base) if vr_s.is_valid() and vr_s.value is not None else v0
        ctx_curve = {**ctx_spot, "rates": curr_ctx.get("rates", prev_ctx.get("rates")), "swap_par_curves": curr_ctx.get("swap_par_curves", prev_ctx.get("swap_par_curves")), "fx_vols": curr_ctx.get("fx_vols", prev_ctx.get("fx_vols"))}
        vr_c = value_multileg_trade(trade, prev_d, ctx_curve)
        v_curve = float(vr_c.value.total_pv_base) if vr_c.is_valid() and vr_c.value is not None else v_spot
        return (v_spot - v0), (v_curve - v_spot), (v_end - v_curve)

    def _attribute_multileg_pnl(self, t: dict, dates: List[dt.date]) -> None:
        trade: MultiLegTrade = t["multileg_trade"]
        trade_id = t["trade_id"]
        ledger = AccountingLedger(initial_capital=0.0, base_currency=trade.base_currency, strict_full_reval=True)
        for i, d in enumerate(dates):
            curr = self.results[trade_id][d]
            if i == 0:
                row = ledger.record_day(d, pv_base=curr["npv"], realized_cashflow_base=-curr["npv"])
            else:
                prev_d = dates[i - 1]
                prev = self.results[trade_id][prev_d]
                spot_p, curve_p, carry_p = self._multileg_step_decomposition(trade, prev_d, prev, curr)
                row = ledger.record_day(
                    d, pv_base=curr["npv"], spot_pnl=spot_p,
                    curve_convexity_pnl=curve_p, carry_pnl=carry_p,
                )
            curr.update({
                "daily_pnl": row.delta_equity_base, "pnl_spot": row.spot_pnl,
                "pnl_curve": row.curve_convexity_pnl, "pnl_carry": row.carry_pnl,
                "pnl_roll": row.roll_pnl, "pnl_fx_conversion": row.fx_translation_pnl,
                "pnl_tc": row.transaction_cost, "pnl_residual": row.residual_pnl,
                "reconciled": row.reconciled,
            })
        self.ledgers[trade_id] = ledger

    def _attribute_pnl(self, t: dict) -> None:
        trade_id = t["trade_id"]
        t_type = t["trade_type"].lower()
        dates = sorted(self.results[trade_id].keys())
        if t_type == "multileg":
            self._attribute_multileg_pnl(t, dates)
            t["history"] = [{**self.results[trade_id][d], "date": d} for d in dates]
            return
        for i, d in enumerate(dates):
            curr = self.results[trade_id][d]
            if i == 0:
                init_roll = float(curr.get("roll_execution_pnl", 0.0)) if t_type == "fx" else 0.0
                init_tc = -float(curr.get("transaction_cost", 0.0)) if t_type == "option" else 0.0
                curr.update({
                    "daily_pnl": init_roll + init_tc, "pnl_spot": 0.0, "pnl_carry": 0.0, "pnl_shift": 0.0,
                    "pnl_roll": init_roll, "pnl_rolldown": 0.0, "pnl_decay": 0.0, "pnl_rate": 0.0,
                    "pnl_time": 0.0, "pnl_delta": 0.0, "pnl_gamma": 0.0, "pnl_vega": 0.0,
                    "pnl_theta": 0.0, "pnl_rho": 0.0, "pnl_fx_conversion": 0.0, "pnl_tc": init_tc, "pnl_residual": 0.0,
                })
            else:
                prev_d = dates[i - 1]
                prev = self.results[trade_id][prev_d]
                if t_type == "fx":
                    self._attribute_fx_pnl(t, prev, curr)
                elif t_type in ("fx_forward_spread", "fx_swap"):
                    self._attribute_fx_spread_pnl(prev, curr)
                elif t_type == "swap":
                    self._attribute_swap_pnl(t, prev, curr)
                elif t_type == "future":
                    self._attribute_future_pnl(t, prev, curr)
                elif t_type == "option":
                    self._attribute_option_pnl(t, prev_d, d, prev, curr)
        t["history"] = [{**self.results[trade_id][d], "date": d} for d in dates]

    # -------------------------------------------------------------------------
    # Portfolio Aggregation, Incremental Sharpe & PnL Vector Export
    # -------------------------------------------------------------------------
    def run_incremental_analysis(self, initial_capital: Optional[float] = None) -> list[dict]:
        """Evaluate incremental return, vol, and capital-normalized Sharpe as each leg is added."""
        results_impact: List[dict] = []
        all_trades = list(self.trades)
        if initial_capital is not None and float(initial_capital) > 0.0:
            capital_base = float(initial_capital)
        elif self.initial_capital > 0.0:
            capital_base = self.initial_capital
        else:
            capital_base = sum(_trade_notional(t) for t in all_trades)
        if capital_base <= 0.0:
            capital_base = 1.0
        for i in range(1, len(all_trades) + 1):
            self.trades = all_trades[:i]
            self.run_backtest()
            agg = self.get_aggregated_results()
            if len(agg) < 2:
                continue
            df = pd.DataFrame(agg)
            df["date"] = pd.to_datetime(df["date"])
            df = df.set_index("date").sort_index()
            daily_pnl = df["portfolio_pnl"]
            daily_returns = daily_pnl / capital_base
            total_return = float(daily_pnl.sum() / capital_base)
            std_ret = float(daily_returns.std()) if len(daily_returns) > 1 else 0.0
            ann_vol = std_ret * math.sqrt(252.0)
            sharpe = float(daily_returns.mean() / std_ret * math.sqrt(252.0)) if std_ret > 0.0 else 0.0
            marginal = total_return if not results_impact else (total_return - results_impact[-1]["total_return"])
            results_impact.append({
                "leg_added": self.trades[-1]["trade_id"],
                "total_return": total_return,
                "marginal_return": marginal,
                "total_pnl_usd": float(daily_pnl.sum()),
                "capital_base": capital_base,
                "annualized_vol": ann_vol,
                "sharpe_ratio": sharpe,
            })
        self.trades = all_trades
        self.run_backtest()
        return results_impact

    def get_aggregated_results(self) -> list[dict]:
        dates = sorted({d for t_id in self.results for d in self.results[t_id]})
        aggregated = []
        for d in dates:
            day_pnl = day_npv = day_roll_pnl = 0.0
            details: Dict[str, dict] = {}
            for t in self.trades:
                t_id = t["trade_id"]
                if d in self.results.get(t_id, {}):
                    val = self.results[t_id][d]
                    day_pnl += val["daily_pnl"]
                    day_npv += val["npv"]
                    day_roll_pnl += val.get("pnl_roll", 0.0)
                    details[t_id] = val
            aggregated.append({
                "date": d, "portfolio_npv": day_npv, "portfolio_pnl": day_pnl,
                "portfolio_roll_pnl": day_roll_pnl, "details": details,
            })
        return aggregated

    def _resolve_pnl_vector_status(self, requested_currency: str) -> Tuple[str, set]:
        native_ccys: set = set()
        all_converted = True
        for trade in self.trades:
            t_id = trade["trade_id"]
            t_type = trade.get("trade_type", "").lower()
            vals = list(self.results.get(t_id, {}).values())
            if t_type == "fx":
                _, _, q_c = _resolve_pair_ccys(trade.get("spot_ticker", ""))
                native_ccys.add(q_c)
            elif t_type == "multileg" and vals and vals[0].get("native_currencies"):
                native_ccys.update(vals[0]["native_currencies"])
            else:
                native_ccys.add(str(trade.get("currency", "USD")).upper())
            if vals and any(not v.get("base_converted", False) for v in vals):
                all_converted = False
        if requested_currency == "NATIVE":
            return "COMPLETE", native_ccys
        if requested_currency != self.reporting_currency or not all_converted:
            if len(native_ccys) == 1 and requested_currency in native_ccys:
                return "COMPLETE", native_ccys
            return "NATIVE_UNCONVERTED", native_ccys
        if any(c != requested_currency for c in native_ccys):
            return "BASE_CONVERTED", native_ccys
        return "COMPLETE", native_ccys

    def _accumulate_pnl_row(self, aggregate: dict) -> Dict[str, float]:
        acc = {k: 0.0 for k in ("spot", "carry", "curve", "roll", "fx_conv", "tc", "residual", "notional", "clean", "accrued")}
        for trade in self.trades:
            detail = aggregate["details"].get(trade["trade_id"])
            if not detail:
                continue
            t_type = trade["trade_type"].lower()
            if t_type == "fx":
                acc["spot"] += detail.get("pnl_spot", 0.0)
                acc["carry"] += detail.get("pnl_carry", 0.0)
                acc["curve"] += detail.get("pnl_shift", 0.0)
                acc["roll"] += detail.get("pnl_roll", 0.0)
                acc["notional"] += (1.0 if str(trade.get("direction", "long")).lower() == "long" else -1.0) * float(trade.get("notional", 0.0))
            elif t_type in ("fx_forward_spread", "fx_swap"):
                acc["spot"] += detail.get("pnl_spot", 0.0)
                acc["curve"] += detail.get("pnl_curve", 0.0)
                acc["carry"] += detail.get("pnl_carry", 0.0)
            elif t_type == "swap":
                acc["curve"] += detail.get("pnl_shift", 0.0)
                acc["carry"] += detail.get("pnl_rolldown", 0.0) + detail.get("pnl_decay", 0.0)
                acc["clean"] += detail.get("clean_npv", detail.get("npv", 0.0))
                acc["accrued"] += detail.get("net_accrued", 0.0)
            elif t_type == "future":
                acc["spot"] += detail.get("pnl_spot", 0.0)
                acc["curve"] += detail.get("pnl_rate", 0.0)
                acc["carry"] += detail.get("pnl_time", 0.0)
            elif t_type == "option":
                acc["spot"] += detail.get("pnl_delta", 0.0) + detail.get("pnl_gamma", 0.0)
                acc["curve"] += detail.get("pnl_vega", 0.0) + detail.get("pnl_rho", 0.0)
                acc["carry"] += detail.get("pnl_theta", 0.0)
                acc["tc"] += detail.get("pnl_tc", 0.0)
            elif t_type == "multileg":
                acc["spot"] += detail.get("pnl_spot", 0.0)
                acc["carry"] += detail.get("pnl_carry", 0.0)
                acc["curve"] += detail.get("pnl_curve", 0.0)
                acc["roll"] += detail.get("pnl_roll", 0.0)
                acc["tc"] += detail.get("pnl_tc", 0.0)
                acc["clean"] += detail.get("clean_npv", detail.get("npv", 0.0))
                acc["accrued"] += detail.get("net_accrued", 0.0)
            acc["fx_conv"] += detail.get("pnl_fx_conversion", 0.0)
            acc["residual"] += detail.get("pnl_residual", 0.0)
        return acc

    def get_pnl_vector(
        self, *, initial_capital: float = 0.0, reporting_currency: str = "USD"
    ) -> pd.DataFrame:
        """Export base-currency portfolio attribution through the canonical daily schema."""
        req_ccy = str(reporting_currency or "NATIVE").strip().upper()
        data_status, native_ccys = self._resolve_pnl_vector_status(req_ccy)
        rows = []
        cumulative = 0.0
        for aggregate in self.get_aggregated_results():
            acc = self._accumulate_pnl_row(aggregate)
            total = float(aggregate["portfolio_pnl"])
            explained = acc["spot"] + acc["carry"] + acc["curve"] + acc["roll"] + acc["tc"] + acc["fx_conv"] + acc["residual"]
            residual = acc["residual"] + (total - explained)
            cumulative += total
            equity = float(initial_capital) + cumulative
            rows.append({
                "date": pd.Timestamp(aggregate["date"]), "instrument": "PORTFOLIO",
                "position": acc["notional"], "mark": float(aggregate["portfolio_npv"]),
                "clean_mark": float(acc["clean"] if acc["clean"] != 0.0 else aggregate["portfolio_npv"]),
                "accrued_interest": float(acc["accrued"]),
                "daily_spot_pnl": acc["spot"], "daily_carry_pnl": acc["carry"],
                "daily_curve_pnl": acc["curve"], "daily_roll_pnl": acc["roll"],
                "daily_transaction_cost": acc["tc"], "daily_fx_conversion_pnl": acc["fx_conv"],
                "daily_residual_pnl": residual, "daily_total_pnl": total,
                "cumulative_total_pnl": cumulative, "equity": equity,
                "strategy_return": total / (equity - total) if (equity - total) else 0.0,
                "data_status": data_status, "roll_source": "portfolio_pricers",
                "native_currency": ",".join(sorted(native_ccys)) or "UNKNOWN",
                "reporting_currency": req_ccy,
            })
        if not rows:
            return pd.DataFrame()
        frame = pd.DataFrame(rows).set_index("date", drop=False)
        frame.index.name = "date_index"
        return frame

    def save_to_csv(self, file_path: str):
        agg = self.get_aggregated_results()
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        
        with open(file_path, mode='w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([
                'date', 'portfolio_npv', 'portfolio_daily_pnl',
                'fx_npv', 'fx_daily_pnl', 'fx_pnl_spot', 'fx_pnl_carry', 'fx_pnl_shift',
                'swap_npv', 'swap_daily_pnl', 'swap_pnl_shift', 'swap_pnl_rolldown', 'swap_pnl_decay',
                'fut_npv', 'fut_daily_pnl', 'fut_pnl_spot', 'fut_pnl_rate', 'fut_pnl_time',
                'opt_npv', 'opt_daily_pnl', 'opt_pnl_delta', 'opt_pnl_gamma', 'opt_pnl_vega', 'opt_pnl_theta', 'opt_pnl_rho',
                'hkd_swap_npv', 'hkd_swap_daily_pnl', 'hkd_swap_pnl_shift', 'hkd_swap_pnl_rolldown', 'hkd_swap_pnl_decay'
            ])
            
            for row in agg:
                d = row['date']
                fx = row['details'].get('FX_Trade', {})
                swap = row['details'].get('Swap_Trade', {})
                fut = row['details'].get('Futures_Trade', {})
                opt = row['details'].get('Option_Trade', {})
                hkd = row['details'].get('HKD_Swap_Trade', {})
                
                writer.writerow([
                    d.strftime('%Y-%m-%d'),
                    f"{row['portfolio_npv']:.2f}",
                    f"{row['portfolio_pnl']:.2f}",
                    
                    f"{fx.get('npv', 0.0):.2f}" if fx else "",
                    f"{fx.get('daily_pnl', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_spot', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_carry', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_shift', 0.0):.2f}" if fx else "",
                    
                    f"{swap.get('npv', 0.0):.2f}" if swap else "",
                    f"{swap.get('daily_pnl', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_shift', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_rolldown', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_decay', 0.0):.2f}" if swap else "",
                    
                    f"{fut.get('npv', 0.0):.2f}" if fut else "",
                    f"{fut.get('daily_pnl', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_spot', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_rate', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_time', 0.0):.2f}" if fut else "",
                    
                    f"{opt.get('npv', 0.0):.2f}" if opt else "",
                    f"{opt.get('daily_pnl', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_delta', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_gamma', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_vega', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_theta', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_rho', 0.0):.2f}" if opt else "",
                    
                    f"{hkd.get('npv', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('daily_pnl', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_shift', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_rolldown', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_decay', 0.0):.2f}" if hkd else ""
                ])
                
        print(f"Results successfully saved to {file_path}")

    def run_stress_grid(
        self,
        val_date: dt.date,
        spot_shocks: list[float] = None,
        vol_shocks: list[float] = None,
        rate_shocks: list[float] = None,
    ) -> pd.DataFrame:
        """
        Full 2D/3D Revaluation Stress Engine.
        Evaluates portfolio MTM under simultaneous Spot, Volatility, and Interest Rate shocks.
        
        Args:
            val_date: Valuation date for the stress matrix.
            spot_shocks: Relative spot price shocks (e.g. [-0.10, -0.05, 0.0, 0.05, 0.10]).
            vol_shocks: Relative volatility shocks (e.g. [-0.20, 0.0, 0.20]).
            rate_shocks: Absolute rate shifts in decimal (e.g. [-0.01, 0.0, 0.01]).
            
        Returns:
            pd.DataFrame of multi-factor stress revaluation results.
        """
        if spot_shocks is None:
            spot_shocks = [-0.10, -0.05, 0.0, 0.05, 0.10]
        if vol_shocks is None:
            vol_shocks = [-0.20, 0.0, 0.20]
        if rate_shocks is None:
            rate_shocks = [-0.01, 0.0, 0.01]

        rows = []
        for s_shock in spot_shocks:
            for v_shock in vol_shocks:
                for r_shock in rate_shocks:
                    total_mtm = 0.0
                    trade_mtms = {}
                    
                    for t in self.trades:
                        if val_date < t['entry_date']:
                            continue
                            
                        t_type = t['trade_type'].lower()
                        
                        if t_type == 'fx':
                            spot_ticker = t.get('spot_ticker') or t.get('ticker')
                            base_spot = self.get_historical_price(spot_ticker, val_date) if spot_ticker else None
                            if base_spot is None:
                                base_spot = t.get('entry_price', 7.0)
                            shocked_spot = base_spot * (1.0 + s_shock)
                            p1m_tk = t.get('p1m_ticker')
                            fwd_pts = self.get_historical_price(p1m_tk, val_date) if p1m_tk else 0.0
                            pip_scale = t.get('pip_scale', 10000.0)
                            fwd_rate = shocked_spot + (fwd_pts / pip_scale)
                            contract_rate = t.get('_active_contract_rate', t.get('contract_rate', t.get('entry_price', base_spot)))
                            disc = math.exp(-(t.get('funding_rate', 0.04) + r_shock) * 30.0 / 365.0)
                            trade_npv = (fwd_rate - contract_rate) * t.get('notional', 1000000.0) * disc
                            total_mtm += trade_npv
                            trade_mtms[t['trade_id']] = trade_npv

                        elif t_type == 'option':
                            opt_ticker = t.get('spot_ticker') or t.get('ticker')
                            base_spot = self.get_historical_price(opt_ticker, val_date) if opt_ticker else None
                            if base_spot is None:
                                base_spot = t.get('strike', 5000.0)
                            shocked_spot = base_spot * (1.0 + s_shock)
                            strike = t.get('strike', base_spot)
                            ql_opt_type = ql.Option.Call if t.get('option_type', 'call').lower() == 'call' else ql.Option.Put
                            
                            base_vol = t.get('base_vol', 0.20) * (1.0 + v_shock)
                            exp_dt = t.get('expiry') or t.get('expiry_date') or (val_date + dt.timedelta(days=90))
                            ql_exp = ql.Date(exp_dt.day, exp_dt.month, exp_dt.year)
                            dc = ql.Actual365Fixed()
                            from src.pricing.common.ql_context import ql_eval_context
                            with ql_eval_context(val_date) as ql_d:
                                process = ql.BlackScholesMertonProcess(
                                    ql.QuoteHandle(ql.SimpleQuote(shocked_spot)),
                                    ql.YieldTermStructureHandle(ql.FlatForward(ql_d, t.get('div_yield', 0.0), dc)),
                                    ql.YieldTermStructureHandle(ql.FlatForward(ql_d, 0.04 + r_shock, dc)),
                                    ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_d, ql.NullCalendar(), base_vol, dc))
                                )
                                option = ql.VanillaOption(ql.PlainVanillaPayoff(ql_opt_type, strike), ql.EuropeanExercise(ql_exp))
                                option.setPricingEngine(ql.AnalyticEuropeanEngine(process))
                                opt_npv = option.NPV() * t.get('multiplier', 100.0)
                            total_mtm += opt_npv
                            trade_mtms[t['trade_id']] = opt_npv

                    rows.append({
                        'Spot Shock': f"{s_shock*100:+.1f}%",
                        'Vol Shock': f"{v_shock*100:+.1f}%",
                        'Rate Shock': f"{r_shock*10000:+.0f}bps",
                        'Portfolio MTM ($)': round(total_mtm, 2),
                        **{f"{k} MTM ($)": round(v, 2) for k, v in trade_mtms.items()}
                    })

        return pd.DataFrame(rows)

    def build_layer1_instruments(self) -> list:
        """Convert supported Swap and FX Option portfolio trades into Layer 1 typed instruments."""
        from src.pricing.common.contracts import FxVanillaInstrument, InterestRateSwapInstrument

        instruments = []
        for t in self.trades:
            t_type = str(t.get("trade_type", "")).strip().lower()
            tid = str(t.get("trade_id", ""))
            if t_type == "swap":
                raw_rate = t.get("fixed_rate")
                fixed_dec = (float(raw_rate) / 100.0) if (raw_rate is not None and abs(float(raw_rate)) > 0.25) else (float(raw_rate) if raw_rate is not None else None)
                side = str(t.get("type", t.get("direction", "payer"))).strip().lower()
                instruments.append(
                    InterestRateSwapInstrument(
                        instrument_id=tid,
                        currency=str(t.get("currency", "USD")).upper()[:3],
                        maturity_years=max(1, int(round(float(t.get("tenor", 5.0))))),
                        fixed_rate=fixed_dec,
                        notional=float(t.get("notional", 10_000_000.0)),
                        payer=(side in {"payer", "pay", "short"}),
                        curve_key=t.get("curve_key"),
                    )
                )
            elif t_type == "option":
                sym = str(t.get("spot_ticker") or t.get("ticker") or "").upper().replace("/", "").split()[0]
                if len(sym) == 6 and sym.isalpha() and t.get("strike"):
                    instruments.append(
                        FxVanillaInstrument(
                            instrument_id=tid,
                            pair=sym,
                            strike=float(t["strike"]),
                            tenor_months=max(1, int(t.get("tenor_months", 3))),
                            is_call=(str(t.get("option_type", "call")).lower() == "call"),
                            notional=float(t.get("notional", 1_000_000.0)),
                        )
                    )
        return instruments

    def evaluate_via_layer2(self, val_date: dt.date, env=None, prev_env=None) -> dict:
        """Price portfolio trades via Layer 1-3 MarketEnvironment, PricerRegistry, and Greek PnL attribution."""
        from src.backtest.manifest import build_run_manifest
        from src.pricing.common.market_env import MarketEnvironment
        from src.pricing.common.pnl_attribution import compute_greek_pnl_attribution
        from src.pricing.registry import default_pricer_registry

        mkt_env = env if env is not None else MarketEnvironment.from_dao(as_of_date=val_date, allow_ingest=False)
        registry = default_pricer_registry()
        instruments = self.build_layer1_instruments()
        valuations = [registry.price(inst, mkt_env) for inst in instruments]
        attributions = []
        if prev_env is not None:
            dt_yr = max(0.0, (mkt_env.as_of_date - prev_env.as_of_date).days / 365.0)
            for inst, val_t1 in zip(instruments, valuations):
                val_t0 = registry.price(inst, prev_env)
                if val_t0.is_valid and val_t1.is_valid:
                    attributions.append(compute_greek_pnl_attribution(val_t0, val_t1, dt_years=dt_yr))
        valid_pvs = [v.pv_usd for v in valuations if v.is_valid]
        status = "VALID" if (valuations and len(valid_pvs) == len(valuations)) else ("DEGRADED" if valid_pvs else "UNAVAILABLE")
        manifest = build_run_manifest(
            engine_tier="tier2_portfolio",
            config={"start_date": self.start_date, "end_date": self.end_date, "val_date": val_date, "n_trades": len(self.trades)},
            knowledge_cutoff=val_date,
            data_status=status,
            metadata={"layer2_instrument_count": len(instruments)},
        )
        return {
            "as_of_date": mkt_env.as_of_date,
            "total_pv_usd": float(sum(valid_pvs)),
            "valuations": valuations,
            "attributions": attributions,
            "data_status": status,
            "manifest": manifest,
        }

def run_sample_portfolio():
    # Backtest dates span from swap entry (Mar 31, 2026) to FX spot data end (Jul 3, 2026)
    backtester = PortfolioBacktester(dt.date(2026, 3, 31), dt.date(2026, 7, 3))
    
    # 1. FX USDCNH Long
    backtester.add_trade('FX_Trade', 'FX', {
        'contract_rate': 6.80,
        'expiry': dt.date(2026, 8, 10),
        'notional': 10_000_000.0,
        'spot_ticker': 'USDCNH Curncy',
        'p1m_ticker': 'CNH1M Curncy',
        'p3m_ticker': 'CNH3M Curncy',
        'entry_date': dt.date(2026, 7, 2)
    })
    
    # 2. Receive 10Y SOFR Swap
    backtester.add_trade('Swap_Trade', 'Swap', {
        'fixed_rate': 4.5,
        'tenor': 10.0,
        'notional': 100_000_000.0,
        's2_ticker': 'USOSFR2 Curncy',
        's10_ticker': 'USOSFR10 Curncy',
        's30_ticker': 'USOSFR30 Curncy',
        'usgg10_ticker': 'USGG10YR Index',
        'swap_spread': -0.4108,
        'entry_date': dt.date(2026, 3, 31),
        'type': 'receiver'
    })
    
    # 3. Long S&P Futures
    backtester.add_trade('Futures_Trade', 'Future', {
        'entry_price': 7200.0,
        'expiry': dt.date(2026, 9, 18),
        'multiplier': 50.0,
        'spot_ticker': 'SPX Index',
        'rf_ticker': 'USOSFR2 Curncy',
        'fut_ticker': 'ES1 Index',
        'entry_date': dt.date(2026, 5, 22),
        'div_yield': 0.015
    })
    
    # 4. Long SPX Option Call
    backtester.add_trade('Option_Trade', 'Option', {
        'strike': 7400.0,
        'expiry': dt.date(2026, 8, 21),
        'multiplier': 100.0,
        'spot_ticker': 'SPX Index',
        'rf_ticker': 'USOSFR2 Curncy',
        'entry_date': dt.date(2026, 5, 22),
        'option_type': 'call',
        'div_yield': 0.015,
        'vol_mode': 'walk'
    })
    
    # 5. Pay 100M HKD IRS 3Y at 3%
    backtester.add_trade('HKD_Swap_Trade', 'Swap', {
        'fixed_rate': 3.0,
        'tenor': 3.0,
        'notional': 100_000_000.0,
        's2_ticker': 'HDSW2 Curncy',
        's10_ticker': 'HDSW10 Curncy',
        'fixing_ticker': 'HIHD03M Index',
        'entry_date': dt.date(2026, 4, 10),
        'type': 'payer',
        'currency': 'HKD'
    })
    
    print("Running backtest...")
    backtester.run_backtest()
    
    # Save results
    backtester.save_to_csv("outputs/portfolio_backtest_engine_results.csv")
    
if __name__ == "__main__":
    run_sample_portfolio()
