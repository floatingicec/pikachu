import datetime as dt
import logging
import math
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from src.analytics.engines.rates_rv_engine import RatesRVEngine
from src.backtest.portfolio_backtester import PortfolioBacktester
from src.backtest.ql_curve_cache import get_curve_convention

logger = logging.getLogger(__name__)

_CCY_SWAP_TICKERS: Dict[str, str] = {
    "USD": "USOSFR{t} Curncy",
    "EUR": "EUSA{t} Curncy",
    "GBP": "BPSWS{t} Curncy",
    "JPY": "JYSOA{t} Curncy",
    "HKD": "HDSW{t} Curncy",
    "SGD": "SDSOA{t} Curncy",
    "THB": "THBOS{t} Curncy",
    "AUD": "ADSW{t} Curncy",
    "KRW": "KWSW{t} Curncy",
    "CNH": "CCSWNI{t} Curncy",
}

_ACTIVE_PILLAR_TENORS: Tuple[int, ...] = (1, 2, 3, 5, 7, 10, 30)
_PILLAR_KEYS: Tuple[str, ...] = tuple(f"s{t}_ticker" for t in _ACTIVE_PILLAR_TENORS)
_FREQ_PER_YEAR: Dict[str, int] = {"ANNUAL": 1, "SEMI": 2, "QUARTERLY": 4, "MONTHLY": 12}

_FLY_S_RE = re.compile(r"^(\d+)s(\d+)s(\d+)s$", re.IGNORECASE)
_FLY_Y_RE = re.compile(r"^(\d+)Y(\d+)Y(\d+)Y_fly$", re.IGNORECASE)
_CURVE_S_RE = re.compile(r"^(\d+)s(\d+)s$", re.IGNORECASE)
_CURVE_Y_RE = re.compile(r"^(\d+)Y(\d+)Y$", re.IGNORECASE)
_OUTRIGHT_Y_RE = re.compile(r"^(\d+)Y$", re.IGNORECASE)


def calculate_swap_annuity(tenor: float, fixed_rate: float = 4.0, frequency: int = 2) -> float:
    """Calculate the present value of a swap annuity factor (DV01 / 1bp per $1 notional)."""
    if tenor <= 0:
        return 0.0
    r = (fixed_rate / 100.0) if fixed_rate > 0.00001 else 0.0
    if r == 0.0:
        return float(tenor)
    freq = max(1, int(frequency))
    r_p = r / freq
    n_periods = tenor * freq
    return (1.0 - (1.0 + r_p) ** (-n_periods)) / r


def calculate_swap_dv01(
    tenor: float, notional: float = 10_000_000.0, fixed_rate: float = 4.0, frequency: int = 2
) -> float:
    """Calculate swap dollar value of a basis point (DV01) in currency units."""
    annuity = calculate_swap_annuity(tenor, fixed_rate, frequency)
    return notional * annuity * 0.0001


def calculate_notional_for_target_dv01(
    tenor: float, target_dv01: float, fixed_rate: float = 4.0, frequency: int = 2
) -> float:
    """Calculate required swap notional to achieve a target DV01."""
    annuity = calculate_swap_annuity(tenor, fixed_rate, frequency)
    if annuity <= 0.0:
        return 0.0
    dv01_per_unit = annuity * 0.0001
    return target_dv01 / dv01_per_unit


def _next_business_day(d: dt.date) -> dt.date:
    """Roll Saturday/Sunday forward to Monday."""
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def _prev_business_day(d: dt.date) -> dt.date:
    """Roll Saturday/Sunday backward to Friday."""
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def _build_rebalance_schedule(
    start_date: dt.date, end_date: dt.date, rebalance_days: int
) -> List[Tuple[dt.date, dt.date]]:
    """Build strictly weekday (Mon-Fri) (entry_date, expiry_date) rebalance windows."""
    step = max(1, int(rebalance_days))
    rebal_dates: List[dt.date] = []
    curr = _next_business_day(start_date)
    while curr < end_date:
        if not rebal_dates or curr > rebal_dates[-1]:
            rebal_dates.append(curr)
        curr = _next_business_day(curr + dt.timedelta(days=step))

    schedule: List[Tuple[dt.date, dt.date]] = []
    prev_end = _prev_business_day(end_date)
    for idx, entry in enumerate(rebal_dates):
        if idx + 1 < len(rebal_dates):
            expiry = rebal_dates[idx + 1]
        else:
            expiry = prev_end if prev_end > entry else _next_business_day(end_date)
        schedule.append((entry, expiry))
    return schedule


def _parse_tenor_structure(tenor_str: str) -> Optional[Tuple[str, Tuple[float, ...]]]:
    """Parse outright, curve spread, or butterfly tenor label into (kind, tenor_tuple)."""
    token = str(tenor_str or "").strip()
    for regex in (_FLY_S_RE, _FLY_Y_RE):
        m = regex.match(token)
        if m:
            return "fly", (float(m.group(1)), float(m.group(2)), float(m.group(3)))
    for regex in (_CURVE_S_RE, _CURVE_Y_RE):
        m = regex.match(token)
        if m:
            return "curve", (float(m.group(1)), float(m.group(2)))
    m = _OUTRIGHT_Y_RE.match(token)
    if m:
        return "outright", (float(m.group(1)),)
    return None


class RatesRVBacktester:
    """Bridges RatesRVEngine signals to PortfolioBacktester with DV01-neutral execution."""

    def __init__(
        self,
        start_date: dt.date,
        end_date: dt.date,
        ccy: str = "USD",
        curve_key: str = "us_swap_curve",
        sizing_mode: str = "dv01_target",
        target_dv01: float = 10_000.0,
        fixed_notional: float = 10_000_000.0,
        max_notional: Optional[float] = None,
        conviction_weighted: bool = False,
    ):
        self.start_date = start_date
        self.end_date = end_date
        self.ccy = str(ccy or "USD").strip().upper()
        self.curve_key = curve_key
        self.sizing_mode = sizing_mode.lower()
        self.target_dv01 = target_dv01
        self.fixed_notional = fixed_notional
        self.max_notional = max_notional
        self.conviction_weighted = conviction_weighted
        self.engine = RatesRVEngine()
        self.backtester = PortfolioBacktester(start_date, end_date)

    def _fixed_frequency(self) -> int:
        conv = get_curve_convention(self.ccy)
        return _FREQ_PER_YEAR.get(conv.fixed_freq, 2)

    def _map_tenor_to_tickers(self, tenor_str: str) -> dict:
        """Map abstract tenor string ('30Y', '2s10s', '2s5s10s') to full curve pillar tickers."""
        template = _CCY_SWAP_TICKERS.get(self.ccy)
        parsed = _parse_tenor_structure(tenor_str)
        if not template or parsed is None:
            return {}
        kind, leg_tenors = parsed
        tickers: Dict[str, Any] = {f"s{t}_ticker": template.format(t=t) for t in _ACTIVE_PILLAR_TENORS}
        tickers["tenor"] = leg_tenors[0] if kind == "outright" else 0.0
        tickers["leg_tenors"] = leg_tenors
        return tickers

    def _cap_notional(self, notional: float) -> float:
        if self.max_notional is not None and self.max_notional > 0:
            return float(min(notional, self.max_notional))
        return float(notional)

    def _compute_uncapped_notional(
        self, tenor: float, fixed_rate: float, conviction: Optional[float] = None
    ) -> float:
        """Compute uncapped trade notional before optional max_notional scaling."""
        if self.sizing_mode == "fixed_notional":
            return float(self.fixed_notional)
        effective_target_dv01 = self.target_dv01
        if self.conviction_weighted and conviction is not None and conviction > 0:
            effective_target_dv01 *= float(conviction) / 5.0
        return float(
            calculate_notional_for_target_dv01(
                tenor, effective_target_dv01, fixed_rate, self._fixed_frequency()
            )
        )

    def _compute_trade_notional(
        self, tenor: float, fixed_rate: float, conviction: Optional[float] = None
    ) -> float:
        """Compute trade notional according to sizing_mode, conviction, and max_notional."""
        return self._cap_notional(self._compute_uncapped_notional(tenor, fixed_rate, conviction))

    def _scale_leg_notionals(self, notionals: Tuple[float, ...]) -> Tuple[float, ...]:
        """Scale all multi-leg notionals proportionally so the largest leg respects max_notional."""
        if not notionals or self.max_notional is None or self.max_notional <= 0:
            return tuple(float(n) for n in notionals)
        peak = max(abs(float(n)) for n in notionals)
        if peak <= 0.0:
            return tuple(float(n) for n in notionals)
        scale = min(1.0, float(self.max_notional) / peak)
        return tuple(float(n) * scale for n in notionals)

    def _resolve_entry_par_rate(self, ticker: str, as_of_date: dt.date) -> Optional[float]:
        """Resolve actual historical entry par rate from backtester data; fail closed if missing."""
        if not ticker:
            return None
        try:
            raw = self.backtester.get_historical_price(ticker, as_of_date)
            if raw is None:
                logger.warning("Missing entry par rate for %s on %s; failing closed.", ticker, as_of_date)
                return None
            val = float(raw)
        except (LookupError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Entry par rate lookup failed for %s on %s: %s", ticker, as_of_date, exc)
            return None
        return val if math.isfinite(val) else None

    def _resolve_leg_ticker(self, tickers: dict, tenor_years: float) -> str:
        key = f"s{int(round(tenor_years))}_ticker"
        if tickers.get(key):
            return str(tickers[key])
        template = _CCY_SWAP_TICKERS.get(self.ccy, "")
        return template.format(t=int(round(tenor_years))) if template else ""

    def _resolve_leg_rates(
        self, tickers: dict, leg_tenors: Tuple[float, ...], as_of_date: dt.date
    ) -> Optional[List[float]]:
        rates: List[float] = []
        for t_yr in leg_tenors:
            rate = self._resolve_entry_par_rate(self._resolve_leg_ticker(tickers, t_yr), as_of_date)
            if rate is None:
                return None
            rates.append(rate)
        return rates

    def _build_swap_specs(
        self,
        tickers: dict,
        tenor: float,
        fixed_rate: float,
        notional: float,
        trade_type: str,
        entry_date: dt.date,
        expiry_date: dt.date,
    ) -> dict:
        specs: Dict[str, Any] = {k: tickers[k] for k in _PILLAR_KEYS if k in tickers}
        specs.setdefault("s2_ticker", tickers.get("s2_ticker", ""))
        specs.setdefault("s10_ticker", tickers.get("s10_ticker", ""))
        specs.update(
            {
                "fixed_rate": fixed_rate,
                "tenor": tenor,
                "notional": notional,
                "entry_date": entry_date,
                "expiry": expiry_date,
                "type": trade_type,
                "currency": self.ccy,
            }
        )
        return specs

    def _submit_outright_trade(
        self,
        trade_id_base: str,
        tickers: dict,
        direction: str,
        conviction: Any,
        entry_date: dt.date,
        expiry_date: dt.date,
    ) -> None:
        tenor = float(tickers.get("tenor") or (tickers.get("leg_tenors") or (0.0,))[0])
        rates = self._resolve_leg_rates(tickers, (tenor,), entry_date)
        if rates is None:
            return
        fixed_rate = rates[0]
        trade_type = "payer" if str(direction).strip().upper() == "PAY" else "receiver"
        notional = self._compute_trade_notional(tenor, fixed_rate, conviction)
        specs = self._build_swap_specs(
            tickers, tenor, fixed_rate, notional, trade_type, entry_date, expiry_date
        )
        self.backtester.add_trade(f"{trade_id_base}_{str(uuid.uuid4())[:4]}", "Swap", specs)

    def _submit_curve_trade(
        self,
        trade_id_base: str,
        tenor_str: str,
        tickers: dict,
        direction: str,
        conviction: Any,
        entry_date: dt.date,
        expiry_date: dt.date,
    ) -> None:
        leg_tenors = tickers.get("leg_tenors")
        if not leg_tenors or len(leg_tenors) != 2:
            parsed = _parse_tenor_structure(tenor_str)
            leg_tenors = parsed[1] if parsed and len(parsed[1]) == 2 else (2.0, 10.0)
        rates = self._resolve_leg_rates(tickers, leg_tenors, entry_date)
        if rates is None:
            return
        t1, t2 = float(leg_tenors[0]), float(leg_tenors[1])
        r1, r2 = rates[0], rates[1]
        is_steepener = str(direction).strip().upper() in {"STEEPENER", "STEEPEN"}
        type1, type2 = ("receiver", "payer") if is_steepener else ("payer", "receiver")
        if self.sizing_mode == "fixed_notional":
            freq = self._fixed_frequency()
            n1_raw = float(self.fixed_notional)
            dv1 = calculate_swap_dv01(t1, n1_raw, r1, freq)
            n2_raw = calculate_notional_for_target_dv01(t2, dv1, r2, freq)
        else:
            n1_raw = self._compute_uncapped_notional(t1, r1, conviction)
            n2_raw = self._compute_uncapped_notional(t2, r2, conviction)
        n1, n2 = self._scale_leg_notionals((n1_raw, n2_raw))
        s1 = self._build_swap_specs(tickers, t1, r1, n1, type1, entry_date, expiry_date)
        s2 = self._build_swap_specs(tickers, t2, r2, n2, type2, entry_date, expiry_date)
        self.backtester.add_trade(f"{trade_id_base}_leg1", "Swap", s1)
        self.backtester.add_trade(f"{trade_id_base}_leg2", "Swap", s2)

    def _submit_butterfly_trade(
        self,
        trade_id_base: str,
        tenor_str: str,
        tickers: dict,
        direction: str,
        conviction: Any,
        entry_date: dt.date,
        expiry_date: dt.date,
    ) -> None:
        leg_tenors = tickers.get("leg_tenors")
        if not leg_tenors or len(leg_tenors) != 3:
            parsed = _parse_tenor_structure(tenor_str)
            if not parsed or len(parsed[1]) != 3:
                return
            leg_tenors = parsed[1]
        rates = self._resolve_leg_rates(tickers, leg_tenors, entry_date)
        if rates is None:
            return
        t_w1, t_b, t_w2 = float(leg_tenors[0]), float(leg_tenors[1]), float(leg_tenors[2])
        r_w1, r_b, r_w2 = rates[0], rates[1], rates[2]
        freq = self._fixed_frequency()
        n_b_raw = self._compute_uncapped_notional(t_b, r_b, conviction)
        wing_dv01 = 0.5 * calculate_swap_dv01(t_b, n_b_raw, r_b, freq)
        n_w1_raw = calculate_notional_for_target_dv01(t_w1, wing_dv01, r_w1, freq)
        n_w2_raw = calculate_notional_for_target_dv01(t_w2, wing_dv01, r_w2, freq)
        n_w1, n_b, n_w2 = self._scale_leg_notionals((n_w1_raw, n_b_raw, n_w2_raw))
        dir_u = str(direction).strip().upper()
        rec_belly = dir_u in {"RECEIVE_BELLY", "RECEIVE_BODY", "RECEIVE", "LONG", "BUY"}
        belly_type, wing_type = ("receiver", "payer") if rec_belly else ("payer", "receiver")
        for tag, t_yr, rate, notional, side in (
            ("w1", t_w1, r_w1, n_w1, wing_type),
            ("belly", t_b, r_b, n_b, belly_type),
            ("w2", t_w2, r_w2, n_w2, wing_type),
        ):
            specs = self._build_swap_specs(tickers, t_yr, rate, notional, side, entry_date, expiry_date)
            self.backtester.add_trade(f"{trade_id_base}_{tag}", "Swap", specs)

    def _generate_top_idea(self, as_of_date: dt.date) -> Optional[pd.Series]:
        try:
            ideas_df = self.engine.generate_trade_ideas(
                currency=self.ccy, curve_key=self.curve_key, as_of_date=as_of_date, lookback_days=65
            )
        except Exception as exc:
            logger.warning("Failed to generate ideas for %s: %s", as_of_date, exc)
            return None
        return None if ideas_df.empty else ideas_df.iloc[0]

    def _dispatch_idea(self, top_idea: pd.Series, entry_date: dt.date, expiry_date: dt.date) -> None:
        strategy = str(top_idea["Strategy"])
        direction = str(top_idea["Direction"])
        tenor_str = str(top_idea["Tenor"])
        conviction = top_idea.get("Conviction", 5)
        tickers = self._map_tenor_to_tickers(tenor_str)
        if not tickers:
            return
        trade_id_base = f"{entry_date.strftime('%Y%m%d')}_{strategy}_{tenor_str}"
        strat_norm = strategy.strip().lower()
        if strat_norm == "outright":
            self._submit_outright_trade(trade_id_base, tickers, direction, conviction, entry_date, expiry_date)
        elif strat_norm in {"butterfly", "fly"} or len(tickers.get("leg_tenors", ())) == 3:
            self._submit_butterfly_trade(
                trade_id_base, tenor_str, tickers, direction, conviction, entry_date, expiry_date
            )
        elif strat_norm in {"curve trade", "curve", "steepener", "flattener"}:
            self._submit_curve_trade(
                trade_id_base, tenor_str, tickers, direction, conviction, entry_date, expiry_date
            )

    def run(self, rebalance_days: int = 30) -> pd.DataFrame:
        """Run signal generation on business-day schedule and execute trades with explicit unwinds."""
        for entry_date, expiry_date in _build_rebalance_schedule(
            self.start_date, self.end_date, rebalance_days
        ):
            top_idea = self._generate_top_idea(entry_date)
            if top_idea is not None:
                self._dispatch_idea(top_idea, entry_date, expiry_date)
        self.backtester.run_backtest()
        results = self.backtester.get_aggregated_results()
        return pd.DataFrame(results) if results else pd.DataFrame()

    def evaluate_legs_via_layer2(self, val_date: dt.date, env=None, prev_env=None) -> Dict[str, Any]:
        """Value all staged Rates RV swap legs through Layer 1-3 MarketEnvironment & RatesPricerAdapter."""
        return self.backtester.evaluate_via_layer2(val_date=val_date, env=env, prev_env=prev_env)
