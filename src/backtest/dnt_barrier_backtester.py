"""AUD/NZD 1-Month Double No-Touch (DNT) Barrier Historical Backtest & Knockout Rate Matrix.

Workflow 5.3:
Given an OHLC (or Close) history for a currency pair (default AUDNZD Curncy),
evaluates rolling N-day Double No-Touch (DNT) option corridors.
Computes empirical survival rates, upper/lower knockout rates, average days to KO,
QuantLib analytic double-barrier fair probabilities, and empirical edge.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any

import numpy as np
import pandas as pd
import QuantLib as ql

from src.backtest.ql_curve_cache import ql_eval_date
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy, DataStatus

logger = logging.getLogger(__name__)

DEFAULT_CORRIDORS: list[tuple[float, float]] = [
    (-0.010, 0.010),
    (-0.015, 0.015),
    (-0.020, 0.020),
    (-0.025, 0.025),
    (-0.015, 0.020),
    (-0.020, 0.015),
]


def _format_corridor_label(r_lower: float, r_upper: float) -> str:
    """Format corridor bounds as percentage string (e.g. -1.5% / +1.5%)."""
    return f"{r_lower * 100:+.1f}% / {r_upper * 100:+.1f}%"


def _analytical_dnt_probability(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    tenor_years: float,
    r: float = 0.04,
    q: float = 0.04,
    n_terms: int = 80,
) -> float:
    """Exact Pelsser (2000) series expansion for double-barrier survival with drift."""
    if spot <= lower_barrier or spot >= upper_barrier or tenor_years <= 0 or vol <= 0:
        return 0.0

    vol_sq = vol ** 2
    if vol_sq <= 1e-12:
        return 0.0

    mu = (r - q) - 0.5 * vol_sq
    x0 = math.log(spot / lower_barrier)
    H = math.log(upper_barrier / lower_barrier)

    if H <= 0:
        return 0.0

    alpha = -mu / vol_sq
    beta = -0.5 * (mu ** 2) / vol_sq

    prob = 0.0
    for n in range(1, n_terms + 1):
        lambda_n = n * math.pi / H
        denom = (lambda_n ** 2) + (alpha ** 2)
        c_n = (2.0 * lambda_n / (H * denom)) * (1.0 - ((-1.0) ** n) * math.exp(-alpha * H))
        decay = math.exp(-0.5 * ((lambda_n * vol) ** 2) * tenor_years)
        prob += c_n * math.sin(lambda_n * x0) * decay

    drift_transformation = math.exp(alpha * x0 + beta * tenor_years)
    fair_value = math.exp(-r * tenor_years) * prob * drift_transformation
    return float(np.clip(fair_value, 0.0, 1.0))


def _price_dnt_quantlib(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    tenor_years: float,
    r: float,
    q: float,
    as_of_date: dt.date | None = None,
) -> float:
    """Price Double No-Touch option NPV using QuantLib AnalyticDoubleBarrierBinaryEngine."""
    calc_dt = as_of_date or dt.date(2026, 1, 2)
    with ql_eval_date(calc_dt) as today:
        expiry = today + ql.Period(max(1, int(round(tenor_years * 365.25))), ql.Days)
        dc = ql.Actual365Fixed()
        spot_h = ql.QuoteHandle(ql.SimpleQuote(float(spot)))
        rate_ts = ql.YieldTermStructureHandle(ql.FlatForward(today, float(r), dc))
        div_ts = ql.YieldTermStructureHandle(ql.FlatForward(today, float(q), dc))
        vol_ts = ql.BlackVolTermStructureHandle(
            ql.BlackConstantVol(today, ql.NullCalendar(), float(vol), dc)
        )
        bs_proc = ql.BlackScholesMertonProcess(spot_h, div_ts, rate_ts, vol_ts)
        opt = ql.DoubleBarrierOption(
            ql.DoubleBarrier.KnockOut,
            float(lower_barrier),
            float(upper_barrier),
            0.0,
            ql.CashOrNothingPayoff(ql.Option.Call, 0.0, 1.0),
            ql.EuropeanExercise(expiry),
        )
        opt.setPricingEngine(ql.AnalyticDoubleBarrierBinaryEngine(bs_proc))
        return float(opt.NPV())


def compute_ql_dnt_fair_value(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    tenor_years: float,
    r: float = 0.04,
    q: float = 0.04,
    as_of_date: dt.date | None = None,
    monitoring_mode: str = "continuous",
    rr25: float | None = None,
    bf25: float | None = None,
) -> float:
    """Compute Double No-Touch (DNT) fair NPV via QuantLib with optional BGK & Vanna-Volga."""
    if spot <= lower_barrier or spot >= upper_barrier or tenor_years <= 0 or vol <= 0:
        return 0.0
    from src.pricing.ql_opt import bgk_adjust_barriers, ql_opt

    mode = str(monitoring_mode or "continuous").strip().lower()
    dt_years = (1.0 / 252.0) if mode == "close" else 0.0
    if rr25 is not None or bf25 is not None:
        res = ql_opt.price_dnt_option(
            spot=spot, lower_barrier=lower_barrier, upper_barrier=upper_barrier,
            rd=r, rf=q, vol=vol, tau=tenor_years, notional=1.0,
            as_of_date=as_of_date, rr25=rr25, bf25=bf25, monitoring_dt_years=dt_years,
        )
        return float(res.get("price", 0.0))
    l_eff, u_eff = bgk_adjust_barriers(lower_barrier, upper_barrier, vol, dt_years)
    try:
        npv = _price_dnt_quantlib(spot, l_eff, u_eff, vol, tenor_years, r, q, as_of_date=as_of_date)
        if math.isnan(npv) or npv < 0.0 or npv > 1.0:
            return _analytical_dnt_probability(spot, l_eff, u_eff, vol, tenor_years, r, q)
        return npv
    except Exception as exc:
        logger.debug("QuantLib DNT pricing exception: %s. Using analytical series fallback.", exc)
        return _analytical_dnt_probability(spot, l_eff, u_eff, vol, tenor_years, r, q)


class DNTBarrierBacktester:
    """Historical Double No-Touch (DNT) Barrier Backtest & Knockout Matrix Engine.

    Evaluates empirical barrier knockout behavior and calculates statistical edge
    versus Black-Scholes / QuantLib theoretical double-barrier fair pricing.
    """

    def __init__(
        self,
        symbol: str = "AUDNZD Curncy",
        tenor_days: int = 30,
        monitoring_mode: str = "intraday_hl",
        corridors: list[tuple[float, float]] | None = None,
        data: pd.DataFrame | None = None,
        data_access: Any = dao,
        unified_access: Any = unified_dao,
        vol_override: float | None = None,
        r: float = 0.04,
        q: float = 0.04,
    ):
        self.symbol = symbol
        self.tenor_days = int(tenor_days)
        self.trading_tenor = max(5, int(round(self.tenor_days * (21.0 / 30.0))))
        self.monitoring_mode = str(monitoring_mode).lower()  # 'intraday_hl' or 'close'
        self.corridors = corridors or list(DEFAULT_CORRIDORS)
        self.data_access = data_access
        self.unified_access = unified_access
        self.vol_override = vol_override
        self.r = r
        self.q = q
        self.data_status: DataStatus = DataStatus.UNAVAILABLE
        self.has_intraday_hl: bool = False

        self.df: pd.DataFrame = self._prepare_data(data)

    def _prepare_data(self, explicit_df: pd.DataFrame | None) -> pd.DataFrame:
        """Fetch or validate OHLC price DataFrame with strict BACKTEST policy and fail-closed semantics."""
        if explicit_df is not None:
            if explicit_df.empty:
                self.data_status = DataStatus.UNAVAILABLE
                return pd.DataFrame()
            norm = self._normalize_columns(explicit_df.copy())
            self.data_status = DataStatus.UNAVAILABLE if norm.empty else DataStatus.VALID
            return norm

        try:
            end_dt = dt.date.today()
            start_dt = end_dt - dt.timedelta(days=1200)
            cutoff = dt.datetime(end_dt.year, end_dt.month, end_dt.day, 23, 59, 59, tzinfo=dt.timezone.utc)
            res = self.unified_access.market.history(
                symbols=(self.symbol,),
                start=start_dt,
                end=end_dt,
                fields=("close_price", "high_price", "low_price", "open_price"),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=cutoff,
            )
            raw = res.require_usable()
            if raw is not None and not raw.empty:
                norm = self._normalize_columns(raw)
                self.data_status = DataStatus.UNAVAILABLE if norm.empty else DataStatus.VALID
                return norm
        except Exception as exc:
            logger.warning("Unified DAO history query for %s failed (%s); failing closed.", self.symbol, exc)

        self.data_status = DataStatus.UNAVAILABLE
        return pd.DataFrame()

    def _extract_multiindex_ohlc(self, raw: pd.DataFrame, df: pd.DataFrame) -> None:
        """Populate close/high/low columns from a MultiIndex DAO DataFrame."""
        first_lvl = raw.columns.levels[0][0] if len(raw.columns.levels[0]) else ""
        tickers = [self.symbol, first_lvl]
        field_groups = {
            "close": ("close_price", "close", "price", "px_last"),
            "high": ("high_price", "high"),
            "low": ("low_price", "low"),
            "open": ("open_price", "open"),
        }
        for target_col, aliases in field_groups.items():
            for col in aliases:
                for ticker in tickers:
                    if (ticker, col) in raw.columns:
                        df[target_col] = raw[(ticker, col)]
                        break
                if target_col in df.columns:
                    break

    def _extract_flat_ohlc(self, raw: pd.DataFrame, df: pd.DataFrame) -> None:
        """Populate close/high/low/open columns from a flat-column DataFrame."""
        col_map = {str(c).lower(): c for c in raw.columns}
        for candidate in ("close_price", "close", "px_last", self.symbol.lower(), "price"):
            if candidate in col_map:
                df["close"] = raw[col_map[candidate]]
                break
        if "close" not in df.columns and len(raw.columns) > 0:
            df["close"] = raw.iloc[:, 0]
        for target_col, aliases in (
            ("high", ("high_price", "high")),
            ("low", ("low_price", "low")),
            ("open", ("open_price", "open")),
        ):
            for candidate in aliases:
                if candidate in col_map:
                    df[target_col] = raw[col_map[candidate]]
                    break

    def _normalize_columns(self, raw: pd.DataFrame) -> pd.DataFrame:
        """Ensure DataFrame has close/high/low/open without synthesizing fake intraday excursions."""
        df = pd.DataFrame(index=pd.to_datetime(raw.index))
        if isinstance(raw.columns, pd.MultiIndex):
            self._extract_multiindex_ohlc(raw, df)
        else:
            self._extract_flat_ohlc(raw, df)

        if "close" not in df.columns:
            return pd.DataFrame()
        df["close"] = pd.to_numeric(df["close"], errors="coerce").ffill()
        df = df.dropna(subset=["close"])
        if df.empty:
            return df

        has_hl = (
            "high" in df.columns and not df["high"].isna().all()
            and "low" in df.columns and not df["low"].isna().all()
        )
        self.has_intraday_hl = bool(has_hl)
        if has_hl:
            df["high"] = np.maximum(pd.to_numeric(df["high"], errors="coerce").fillna(df["close"]), df["close"])
            df["low"] = np.minimum(pd.to_numeric(df["low"], errors="coerce").fillna(df["close"]), df["close"])
        else:
            logger.warning("%s: real high/low OHLC missing; monitoring falls back to close-only", self.symbol)
            df["high"] = df["close"]
            df["low"] = df["close"]

        if "open" not in df.columns or df["open"].isna().all():
            df["open"] = df["close"].shift(1).fillna(df["close"])
        else:
            df["open"] = pd.to_numeric(df["open"], errors="coerce").fillna(df["close"])
        return df.sort_index()

    def calculate_realized_vol(self, as_of_idx: int | None = None) -> float:
        """Calculate annualized historical volatility from log returns.

        Args:
            as_of_idx: If provided, computes realized volatility strictly using the
                historical data up to index `as_of_idx` (inclusive) to prevent lookahead bias.
                If None, uses the full dataset available to the backtester.
        """
        if self.vol_override is not None and self.vol_override > 0:
            return float(self.vol_override)
        
        hist_df = self.df.iloc[: as_of_idx + 1] if as_of_idx is not None else self.df
        if len(hist_df) < 5:
            return 0.055
        log_rets = np.log(hist_df["close"] / hist_df["close"].shift(1)).dropna()
        if len(log_rets) < 2:
            return 0.055
        vol = float(log_rets.std() * math.sqrt(252))
        return max(0.01, vol if not math.isnan(vol) else 0.055)

    def _eval_window_ko(self, window: pd.DataFrame, lower_b: float, upper_b: float) -> tuple[str, int]:
        """Determine first-passage knockout outcome and step for one DNT window."""
        use_close_only = self.monitoring_mode == "close" or not self.has_intraday_hl
        for step_idx, (_, row) in enumerate(window.iterrows(), start=1):
            hi_px = row["close"] if use_close_only else row["high"]
            lo_px = row["close"] if use_close_only else row["low"]
            breached_upper = hi_px >= upper_b
            breached_lower = lo_px <= lower_b
            if breached_upper and breached_lower:
                op = row.get("open", row["close"])
                outcome = "UPPER_KO" if abs(op - upper_b) < abs(op - lower_b) else "LOWER_KO"
                return outcome, step_idx
            if breached_upper:
                return "UPPER_KO", step_idx
            if breached_lower:
                return "LOWER_KO", step_idx
        return "SURVIVED", self.trading_tenor

    def _simulate_corridor_paths(
        self, r_lower: float, r_upper: float, inception_vols: list[float], tenor_years: float,
    ) -> tuple[dict[str, Any], list[int]]:
        """Evaluate all rolling windows for a single corridor using causal per-inception vol."""
        ko_days_list: list[int] = []
        ql_fair_list: list[float] = []
        survived_count, upper_ko_count, lower_ko_count = 0, 0, 0
        max_inception_idx = len(inception_vols)

        for i in range(max_inception_idx):
            s0 = float(self.df["close"].iloc[i])
            lower_b, upper_b = s0 * (1.0 + r_lower), s0 * (1.0 + r_upper)
            idx_val = self.df.index[i]
            bar_dt = idx_val.date() if hasattr(idx_val, "date") else None
            ql_fair_list.append(
                compute_ql_dnt_fair_value(
                    s0, lower_b, upper_b, inception_vols[i], tenor_years,
                    r=self.r, q=self.q, as_of_date=bar_dt, monitoring_mode=self.monitoring_mode,
                ) * 100.0
            )
            outcome, days_to_ko = self._eval_window_ko(self.df.iloc[i + 1 : i + 1 + self.trading_tenor], lower_b, upper_b)
            if outcome == "SURVIVED":
                survived_count += 1
            elif outcome == "UPPER_KO":
                upper_ko_count += 1
                ko_days_list.append(days_to_ko)
            else:
                lower_ko_count += 1
                ko_days_list.append(days_to_ko)

        total_paths = max_inception_idx
        survival_rate = (survived_count / total_paths * 100.0) if total_paths > 0 else 0.0
        ql_fair = float(np.mean(ql_fair_list)) if ql_fair_list else 0.0
        row = {
            "corridor_label": _format_corridor_label(r_lower, r_upper),
            "lower_barrier_pct": f"{r_lower * 100:+.1f}%",
            "upper_barrier_pct": f"{r_upper * 100:+.1f}%",
            "total_windows": total_paths,
            "survival_rate_pct": round(survival_rate, 2),
            "upper_ko_rate_pct": round((upper_ko_count / total_paths * 100.0) if total_paths > 0 else 0.0, 2),
            "lower_ko_rate_pct": round((lower_ko_count / total_paths * 100.0) if total_paths > 0 else 0.0, 2),
            "avg_days_to_ko": round(float(np.mean(ko_days_list)) if ko_days_list else float(self.trading_tenor), 1),
            "median_days_to_ko": round(float(np.median(ko_days_list)) if ko_days_list else float(self.trading_tenor), 1),
            "ql_implied_fair_pct": round(ql_fair, 2),
            "edge_pct": round(survival_rate - ql_fair, 2),
        }
        return row, ko_days_list

    def run(self) -> dict[str, Any]:
        """Execute rolling historical DNT backtest across all corridors with causal per-inception vol."""
        if self.df.empty or len(self.df) <= self.trading_tenor:
            return {
                "matrix_df": pd.DataFrame(),
                "ko_days_by_corridor": {},
                "tunnel_data": {},
                "annualized_vol": 0.055,
                "total_inceptions": 0,
                "inception_vols": [],
                "data_status": DataStatus.UNAVAILABLE,
            }

        tenor_years = self.tenor_days / 365.25
        n_obs = len(self.df)
        max_inception_idx = n_obs - self.trading_tenor
        inception_vols = [self.calculate_realized_vol(as_of_idx=i) for i in range(max_inception_idx)]

        matrix_rows = []
        ko_days_dict: dict[str, list[int]] = {}
        for r_lower, r_upper in self.corridors:
            row_dict, ko_days_list = self._simulate_corridor_paths(r_lower, r_upper, inception_vols, tenor_years)
            ko_days_dict[row_dict["corridor_label"]] = ko_days_list
            matrix_rows.append(row_dict)

        latest_vol = self.calculate_realized_vol(as_of_idx=n_obs - 1)
        return {
            "matrix_df": pd.DataFrame(matrix_rows),
            "ko_days_by_corridor": ko_days_dict,
            "tunnel_data": self._generate_tunnel_trajectory(corridor=(-0.015, 0.015)),
            "annualized_vol": round(latest_vol * 100.0, 2),
            "total_inceptions": max_inception_idx,
            "inception_vols": inception_vols,
            "data_status": self.data_status,
        }

    def _generate_tunnel_trajectory(self, corridor: tuple[float, float]) -> dict[str, Any]:
        """Generate tunnel bands and spot history for the most recent window."""
        recent_slice = self.df.tail(self.trading_tenor * 3)
        if recent_slice.empty:
            return {}

        dates = [d.strftime("%Y-%m-%d") for d in recent_slice.index]
        spot = recent_slice["close"].tolist()
        s_anchor = spot[0]
        lower_barrier = [round(s_anchor * (1.0 + corridor[0]), 4)] * len(dates)
        upper_barrier = [round(s_anchor * (1.0 + corridor[1]), 4)] * len(dates)

        # Determine status of recent trajectory
        status = "SURVIVED"
        for val in spot:
            if val >= upper_barrier[0]:
                status = "UPPER_KO"
                break
            elif val <= lower_barrier[0]:
                status = "LOWER_KO"
                break

        return {
            "dates": dates,
            "spot": spot,
            "lower_barrier": lower_barrier,
            "upper_barrier": upper_barrier,
            "status": status,
            "corridor_label": _format_corridor_label(corridor[0], corridor[1]),
        }
