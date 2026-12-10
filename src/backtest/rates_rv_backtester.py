import datetime as dt
import logging
import math
import uuid
from typing import Any, Dict, List, Optional

import QuantLib as ql
import pandas as pd

from src.analytics.engines.rates_rv_engine import RatesRVEngine
from src.backtest.portfolio_backtester import PortfolioBacktester
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)


_USD_PILLAR_TICKERS: Dict[float, tuple[str, str]] = {
    1.0: ("s1_ticker", "USOSFR1 Curncy"),
    2.0: ("s2_ticker", "USOSFR2 Curncy"),
    3.0: ("s3_ticker", "USOSFR3 Curncy"),
    5.0: ("s5_ticker", "USOSFR5 Curncy"),
    7.0: ("s7_ticker", "USOSFR7 Curncy"),
    10.0: ("s10_ticker", "USOSFR10 Curncy"),
    30.0: ("s30_ticker", "USOSFR30 Curncy"),
}

_HKD_PILLAR_TICKERS: Dict[float, tuple[str, str]] = {
    2.0: ("s2_ticker", "HDSW2 Curncy"),
    3.0: ("s3_ticker", "HDSW3 Curncy"),
    5.0: ("s5_ticker", "HDSW5 Curncy"),
    10.0: ("s10_ticker", "HDSW10 Curncy"),
}


def calculate_swap_annuity(tenor: float, fixed_rate: float = 4.0, frequency: int = 2) -> float:
    """
    Calculate the present value of a swap annuity factor (DV01 / 1bp per $1 notional).
    Using standard periodic discounting at par yield `fixed_rate` (in %).
    """
    if tenor <= 0:
        return 0.0
    r = (fixed_rate / 100.0) if abs(fixed_rate) > 1e-5 else 0.0
    if r == 0.0:
        return float(tenor)
    freq = max(1, int(frequency))
    r_p = r / freq
    n_periods = tenor * freq
    return (1.0 - (1.0 + r_p) ** (-n_periods)) / r


def calculate_discounted_swap_annuity(
    tenor: float,
    pillar_rates: Dict[float, float],
    valuation_date: dt.date,
    currency: str = "USD",
) -> tuple[float, float]:
    """Bootstrap QuantLib curve from point-in-time par swap pillars and return (par_rate_pct, annuity)."""
    if tenor <= 0.0:
        raise ValueError(f"Swap tenor must be positive, got {tenor}")
    if not pillar_rates:
        raise ValueError("pillar_rates cannot be empty")

    ccy_upper = str(currency or "USD").upper()
    is_hkd = ccy_upper == "HKD"
    if is_hkd:
        cal = ql.HongKong()
        dc = ql.Actual365Fixed()
    else:
        _sofr_ref = ql.Sofr()
        cal = _sofr_ref.fixingCalendar()
        dc = _sofr_ref.dayCounter()
    ql_d = ql.Date(valuation_date.day, valuation_date.month, valuation_date.year)
    ql.Settings.instance().evaluationDate = ql_d

    sorted_pillars = sorted((float(k), float(v)) for k, v in pillar_rates.items())
    helpers = []
    if is_hkd:
        ibor_boot = ql.IborIndex(
            "HIBOR3M",
            ql.Period(3, ql.Months),
            0,
            ql.HKDCurrency(),
            cal,
            ql.ModifiedFollowing,
            False,
            dc,
        )
        for t_yr, r_pct in sorted_pillars:
            p = (
                ql.Period(int(round(t_yr)), ql.Years)
                if abs(t_yr - round(t_yr)) < 1e-6
                else ql.Period(max(1, int(round(t_yr * 12.0))), ql.Months)
            )
            helpers.append(
                ql.SwapRateHelper(
                    ql.QuoteHandle(ql.SimpleQuote(r_pct / 100.0)),
                    p,
                    cal,
                    ql.Quarterly,
                    ql.ModifiedFollowing,
                    dc,
                    ibor_boot,
                )
            )
    else:
        ois_boot = ql.Sofr()
        for t_yr, r_pct in sorted_pillars:
            p = (
                ql.Period(int(round(t_yr)), ql.Years)
                if abs(t_yr - round(t_yr)) < 1e-6
                else ql.Period(max(1, int(round(t_yr * 12.0))), ql.Months)
            )
            helpers.append(
                ql.OISRateHelper(
                    2,
                    p,
                    ql.QuoteHandle(ql.SimpleQuote(r_pct / 100.0)),
                    ois_boot,
                )
            )

    curve = ql.PiecewiseLogLinearDiscount(ql_d, helpers, dc)
    curve.enableExtrapolation()
    curve_handle = ql.YieldTermStructureHandle(curve)

    settle = cal.advance(ql_d, 2, ql.Days)
    tenor_period = (
        ql.Period(int(round(tenor)), ql.Years)
        if abs(tenor - round(tenor)) < 1e-6
        else ql.Period(max(1, int(round(tenor * 12.0))), ql.Months)
    )
    mat = cal.advance(settle, tenor_period)
    notional = 10_000_000.0

    if is_hkd:
        fixed_sched = ql.Schedule(
            settle, mat, ql.Period(3, ql.Months), cal,
            ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False,
        )
        float_sched = fixed_sched
        idx = ql.IborIndex(
            "HIBOR3M", ql.Period(3, ql.Months), 0, ql.HKDCurrency(),
            cal, ql.ModifiedFollowing, False, dc, curve_handle,
        )
        swap = ql.VanillaSwap(
            ql.VanillaSwap.Payer, notional, fixed_sched, 0.0, dc, float_sched, idx, 0.0, dc
        )
    else:
        fixed_sched = ql.Schedule(
            settle, mat, ql.Period(1, ql.Years), cal,
            ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False,
        )
        ois_idx = ql.Sofr(curve_handle)
        swap = ql.OvernightIndexedSwap(
            ql.OvernightIndexedSwap.Payer, notional, fixed_sched, 0.0, dc, ois_idx
        )

    swap.setPricingEngine(ql.DiscountingSwapEngine(curve_handle))
    par_rate_pct = float(swap.fairRate()) * 100.0
    annuity = abs(float(swap.fixedLegBPS())) / (notional * 1e-4)
    return par_rate_pct, annuity


def calculate_swap_dv01(tenor: float, notional: float = 10_000_000.0, fixed_rate: float = 4.0, frequency: int = 2) -> float:
    """
    Calculate swap dollar value of a basis point (DV01) in currency units.
    """
    annuity = calculate_swap_annuity(tenor, fixed_rate, frequency)
    return notional * annuity * 0.0001


def calculate_notional_for_target_dv01(
    tenor: float,
    target_dv01: float,
    fixed_rate: float = 4.0,
    frequency: int = 2,
    annuity: Optional[float] = None,
) -> float:
    """
    Calculate required swap notional to achieve a target DV01.
    """
    eff_annuity = float(annuity) if annuity is not None else calculate_swap_annuity(tenor, fixed_rate, frequency)
    if eff_annuity <= 0.0:
        return 0.0
    dv01_per_unit = eff_annuity * 0.0001
    return target_dv01 / dv01_per_unit


class RatesRVBacktester:
    """
    Bridges RatesRVEngine signals to the unified PortfolioBacktester.
    Runs generate_trade_ideas over a date range, converts abstract signals
    to executable Swap trades priced at point-in-time entry par rates with
    discounted par-swap annuity DV01-neutral sizing, closes/MTMs prior trades
    on each rebalance (no infinite stacking), and evaluates PnL via PortfolioBacktester.
    """

    def __init__(
        self,
        start_date: dt.date,
        end_date: dt.date,
        ccy: str = "USD",
        curve_key: str = "us_swap_curve",
        sizing_mode: str = "dv01_target",  # "dv01_target" or "fixed_notional"
        target_dv01: float = 10_000.0,
        fixed_notional: float = 10_000_000.0,
        max_notional: Optional[float] = None,
        conviction_weighted: bool = False,
        bid_ask_bps: float = 0.0,
        slippage_bps: float = 0.0,
        data_access: Any = None,
    ):
        self.start_date = start_date
        self.end_date = end_date
        self.ccy = str(ccy).upper()
        self.curve_key = curve_key
        self.sizing_mode = sizing_mode.lower()
        self.target_dv01 = target_dv01
        self.fixed_notional = fixed_notional
        self.max_notional = max_notional
        self.conviction_weighted = conviction_weighted
        self.bid_ask_bps = float(bid_ask_bps)
        self.slippage_bps = float(slippage_bps)
        self.data_status: DataStatus = DataStatus.VALID

        self.engine = RatesRVEngine(data_access=data_access) if data_access is not None else RatesRVEngine()
        bt_kwargs: Dict[str, Any] = {
            "default_slippage_bps": self.slippage_bps,
            "default_bid_ask_bps": self.bid_ask_bps,
        }
        if data_access is not None:
            bt_kwargs["data_access"] = data_access
        self.backtester = PortfolioBacktester(start_date, end_date, **bt_kwargs)

    def _pillar_table(self) -> Dict[float, tuple[str, str]]:
        return _HKD_PILLAR_TICKERS if self.ccy == "HKD" else _USD_PILLAR_TICKERS

    def _map_tenor_to_tickers(self, tenor_str: str) -> dict:
        """Map abstract tenor string (e.g. '10Y', '2s10s', '5s30s') to swap curve tickers."""
        table = self._pillar_table()
        all_pillar_fields = {spec_key: ticker for spec_key, ticker in table.values()}

        if self.ccy not in ("USD", "HKD"):
            return {}

        t_clean = str(tenor_str or "").strip()
        t_upper = t_clean.upper()

        single_tenors = {"1Y": 1.0, "2Y": 2.0, "3Y": 3.0, "5Y": 5.0, "7Y": 7.0, "10Y": 10.0, "30Y": 30.0}
        if t_upper in single_tenors:
            tenor_yr = single_tenors[t_upper]
            res = dict(all_pillar_fields)
            res["tenor"] = tenor_yr
            if tenor_yr in table:
                res["tenor_ticker"] = table[tenor_yr][1]
            return res

        spread_map = {
            "2S10S": (2.0, 10.0),
            "5S30S": (5.0, 30.0),
            "2S5S": (2.0, 5.0),
            "10S30S": (10.0, 30.0),
        }
        if t_upper in spread_map:
            t1, t2 = spread_map[t_upper]
            if t1 not in table or t2 not in table:
                return {}
            res = dict(all_pillar_fields)
            res.update({
                "tenor": 0.0,
                "leg1_tenor": t1,
                "leg2_tenor": t2,
                "leg1_ticker": table[t1][1],
                "leg2_ticker": table[t2][1],
            })
            return res

        return {}

    def _collect_point_in_time_pillars(self, as_of_date: dt.date, tickers: dict) -> Dict[float, float]:
        """Load available point-in-time curve pillar rates <= as_of_date from DAO."""
        table = self._pillar_table()
        pillar_rates: Dict[float, float] = {}
        for tenor_yr, (spec_key, default_ticker) in table.items():
            tk = tickers.get(spec_key, default_ticker)
            if not tk:
                continue
            val = self.backtester._get_price_on_or_before(tk, as_of_date, max_lookback_days=10)
            if val is not None and math.isfinite(val):
                pillar_rates[tenor_yr] = float(val)
        return pillar_rates

    def _resolve_entry_par_and_annuity(
        self,
        tenor: float,
        as_of_date: dt.date,
        tickers: dict,
    ) -> Optional[tuple[float, float]]:
        """Resolve exact entry-date par swap rate (%) and discounted par-swap annuity from DAO."""
        pillar_rates = self._collect_point_in_time_pillars(as_of_date, tickers)
        if not pillar_rates:
            return None

        try:
            par_rate, annuity = calculate_discounted_swap_annuity(
                tenor, pillar_rates, as_of_date, currency=self.ccy
            )
            if math.isfinite(par_rate) and math.isfinite(annuity) and annuity > 0.0:
                return par_rate, annuity
        except (RuntimeError, ValueError) as exc:
            logger.warning("Discounted swap curve failed for %s %sY on %s: %s", self.ccy, tenor, as_of_date, exc)

        # If exact tenor pillar exists directly, compute closed-form discounted par annuity at that rate
        if tenor in pillar_rates:
            par_rate = pillar_rates[tenor]
            freq = 4 if self.ccy == "HKD" else 1
            annuity = calculate_swap_annuity(tenor, par_rate, frequency=freq)
            return par_rate, annuity

        return None

    def _compute_trade_notional(
        self,
        tenor: float,
        fixed_rate: float,
        conviction: Optional[float] = None,
        annuity: Optional[float] = None,
    ) -> float:
        """Compute trade notional according to sizing_mode and risk parameters."""
        if self.sizing_mode == "fixed_notional":
            notional = self.fixed_notional
        else:
            effective_target_dv01 = self.target_dv01
            if self.conviction_weighted and conviction is not None and conviction > 0:
                effective_target_dv01 *= (float(conviction) / 5.0)
            freq = 4 if self.ccy == "HKD" else 1
            notional = calculate_notional_for_target_dv01(
                tenor, effective_target_dv01, fixed_rate, frequency=freq, annuity=annuity
            )

        if self.max_notional is not None and self.max_notional > 0:
            notional = min(notional, self.max_notional)

        return float(notional)

    def _build_swap_specs(
        self,
        *,
        entry_date: dt.date,
        tenor: float,
        fixed_rate: float,
        notional: float,
        trade_type: str,
        tickers: dict,
    ) -> dict:
        specs: Dict[str, Any] = {
            "fixed_rate": float(fixed_rate),
            "tenor": float(tenor),
            "notional": float(notional),
            "entry_date": entry_date,
            "type": trade_type,
            "currency": self.ccy,
            "bid_ask_spread_bps": self.bid_ask_bps,
            "slippage_bps": self.slippage_bps,
            "close_bid_ask_bps": self.bid_ask_bps,
            "close_slippage_bps": self.slippage_bps,
        }
        for spec_key, _ in self._pillar_table().values():
            if spec_key in tickers and tickers[spec_key]:
                specs[spec_key] = tickers[spec_key]
        if self.ccy == "HKD":
            specs["fixing_ticker"] = "HIHD03M Index"
        return specs

    def run(self, rebalance_days: int = 30) -> pd.DataFrame:
        """Run signal generation and execute rebalanced trades without stacking open swaps."""
        curr = self.start_date
        active_specs: List[dict] = []

        while curr < self.end_date:
            # Close / MTM any existing open swaps at the rebalance date (prevents infinite stacking)
            if active_specs:
                for open_spec in active_specs:
                    open_spec["exit_date"] = curr
                    open_spec["close_bid_ask_bps"] = self.bid_ask_bps
                    open_spec["close_slippage_bps"] = self.slippage_bps
                active_specs = []

            try:
                ideas_df = self.engine.generate_trade_ideas(
                    currency=self.ccy,
                    curve_key=self.curve_key,
                    as_of_date=curr,
                    lookback_days=65,
                )
            except (ValueError, KeyError, TypeError, RuntimeError) as exc:
                logger.warning("Failed to generate ideas for %s: %s", curr, exc)
                ideas_df = pd.DataFrame()

            if not ideas_df.empty:
                top_idea = ideas_df.iloc[0]

                strategy = top_idea["Strategy"]
                direction = top_idea["Direction"]
                tenor_str = top_idea["Tenor"]
                conviction = top_idea.get("Conviction", 5)

                trade_id_base = f"{curr.strftime('%Y%m%d')}_{strategy}_{tenor_str}"
                tickers = self._map_tenor_to_tickers(tenor_str)

                if tickers:
                    if strategy == "Outright":
                        par_info = self._resolve_entry_par_and_annuity(tickers["tenor"], curr, tickers)
                        if par_info is None:
                            logger.warning("Entry par swap rate unavailable for %s %s on %s; skipping", self.ccy, tenor_str, curr)
                            self.data_status = DataStatus.UNAVAILABLE
                        else:
                            fixed_rate, annuity = par_info
                            trade_type = "payer" if direction == "PAY" else "receiver"
                            notional = self._compute_trade_notional(
                                tickers["tenor"], fixed_rate, conviction, annuity=annuity
                            )
                            specs = self._build_swap_specs(
                                entry_date=curr,
                                tenor=tickers["tenor"],
                                fixed_rate=fixed_rate,
                                notional=notional,
                                trade_type=trade_type,
                                tickers=tickers,
                            )
                            self.backtester.add_trade(f"{trade_id_base}_{str(uuid.uuid4())[:4]}", "Swap", specs)
                            active_specs.append(self.backtester.trades[-1])

                    elif strategy == "Curve Trade":
                        leg1_tenor = float(tickers.get("leg1_tenor", 2.0))
                        leg2_tenor = float(tickers.get("leg2_tenor", 10.0))
                        if direction == "STEEPENER":
                            leg1_type, leg2_type = "receiver", "payer"
                        else:
                            leg1_type, leg2_type = "payer", "receiver"

                        par1 = self._resolve_entry_par_and_annuity(leg1_tenor, curr, tickers)
                        par2 = self._resolve_entry_par_and_annuity(leg2_tenor, curr, tickers)
                        if par1 is None or par2 is None:
                            logger.warning("Entry par swap rates unavailable for %s %s on %s; skipping", self.ccy, tenor_str, curr)
                            self.data_status = DataStatus.UNAVAILABLE
                        else:
                            fixed_rate_1, annuity_1 = par1
                            fixed_rate_2, annuity_2 = par2

                            if self.sizing_mode == "fixed_notional":
                                leg1_notional = float(self.fixed_notional)
                                leg2_notional = leg1_notional * (annuity_1 / annuity_2) if annuity_2 > 0.0 else 0.0
                            else:
                                # DV01-neutral sizing weighted by each leg's discounted par-swap annuity
                                leg1_notional = self._compute_trade_notional(
                                    leg1_tenor, fixed_rate_1, conviction, annuity=annuity_1
                                )
                                leg2_notional = self._compute_trade_notional(
                                    leg2_tenor, fixed_rate_2, conviction, annuity=annuity_2
                                )

                            if self.max_notional is not None and self.max_notional > 0:
                                peak = max(leg1_notional, leg2_notional)
                                if peak > self.max_notional:
                                    scale = float(self.max_notional) / peak
                                    leg1_notional *= scale
                                    leg2_notional *= scale

                            leg1_specs = self._build_swap_specs(
                                entry_date=curr,
                                tenor=leg1_tenor,
                                fixed_rate=fixed_rate_1,
                                notional=leg1_notional,
                                trade_type=leg1_type,
                                tickers=tickers,
                            )
                            leg2_specs = self._build_swap_specs(
                                entry_date=curr,
                                tenor=leg2_tenor,
                                fixed_rate=fixed_rate_2,
                                notional=leg2_notional,
                                trade_type=leg2_type,
                                tickers=tickers,
                            )

                            self.backtester.add_trade(f"{trade_id_base}_leg1", "Swap", leg1_specs)
                            active_specs.append(self.backtester.trades[-1])
                            self.backtester.add_trade(f"{trade_id_base}_leg2", "Swap", leg2_specs)
                            active_specs.append(self.backtester.trades[-1])

            curr += dt.timedelta(days=rebalance_days)

        self.backtester.run_backtest()
        if self.backtester.data_status == DataStatus.UNAVAILABLE:
            self.data_status = DataStatus.UNAVAILABLE

        results = self.backtester.get_aggregated_results()
        if not results:
            return pd.DataFrame()

        return pd.DataFrame(results)
