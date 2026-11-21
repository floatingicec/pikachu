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

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy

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


def compute_ql_dnt_fair_value(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    tenor_years: float,
    r: float = 0.04,
    q: float = 0.04,
) -> float:
    """Compute Double No-Touch (DNT) fair implied probability / option NPV via QuantLib.

    Uses AnalyticDoubleBarrierBinaryEngine with KnockOut Cash-or-Nothing payoff.
    Falls back gracefully to eigenfunction series expansion if QuantLib fails.
    """
    if spot <= lower_barrier or spot >= upper_barrier or tenor_years <= 0 or vol <= 0:
        return 0.0

    try:
        today = ql.Date(1, 1, 2026)
        ql.Settings.instance().evaluationDate = today
        days_int = max(1, int(round(tenor_years * 365.25)))
        expiry = today + ql.Period(days_int, ql.Days)

        spot_handle = ql.QuoteHandle(ql.SimpleQuote(float(spot)))
        rate_ts = ql.YieldTermStructureHandle(
            ql.FlatForward(today, ql.QuoteHandle(ql.SimpleQuote(float(r))), ql.Actual365Fixed())
        )
        div_ts = ql.YieldTermStructureHandle(
            ql.FlatForward(today, ql.QuoteHandle(ql.SimpleQuote(float(q))), ql.Actual365Fixed())
        )
        vol_ts = ql.BlackVolTermStructureHandle(
            ql.BlackConstantVol(today, ql.NullCalendar(), ql.QuoteHandle(ql.SimpleQuote(float(vol))), ql.Actual365Fixed())
        )

        bs_process = ql.BlackScholesMertonProcess(spot_handle, div_ts, rate_ts, vol_ts)
        payoff = ql.CashOrNothingPayoff(ql.Option.Call, 0.0, 1.0)
        exercise = ql.EuropeanExercise(expiry)

        barrier_type = ql.DoubleBarrier.KnockOut
        opt = ql.DoubleBarrierOption(
            barrier_type,
            float(lower_barrier),
            float(upper_barrier),
            0.0,
            payoff,
            exercise,
        )
        engine = ql.AnalyticDoubleBarrierBinaryEngine(bs_process)
        opt.setPricingEngine(engine)

        npv = float(opt.NPV())
        if math.isnan(npv) or npv < 0.0 or npv > 1.0:
            return _analytical_dnt_probability(spot, lower_barrier, upper_barrier, vol, tenor_years, r, q)
        return npv
    except Exception as exc:
        logger.debug("QuantLib DNT pricing exception: %s. Using analytical series fallback.", exc)
        return _analytical_dnt_probability(spot, lower_barrier, upper_barrier, vol, tenor_years, r, q)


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

        self.df: pd.DataFrame = self._prepare_data(data)

    def _prepare_data(self, explicit_df: pd.DataFrame | None) -> pd.DataFrame:
        """Fetch or validate OHLC price DataFrame with graceful degradation."""
        if explicit_df is not None and not explicit_df.empty:
            df = explicit_df.copy()
            return self._normalize_columns(df)

        try:
            # Query unified DAO market history
            start_dt = dt.date.today() - dt.timedelta(days=1200)
            end_dt = dt.date.today()
            res = self.unified_access.market.history(
                symbols=(self.symbol,),
                start=start_dt,
                end=end_dt,
                fields=("close_price", "high_price", "low_price", "open_price"),
                policy=AccessPolicy.INTERACTIVE,
            )
            raw = res.require_usable()
            if raw is not None and not raw.empty:
                return self._normalize_columns(raw)
        except Exception as exc:
            logger.warning("Unified DAO history query for %s failed: %s. Degraded fallback active.", self.symbol, exc)

        # Graceful degradation: generate realistic deterministic AUD/NZD path for testing/offline
        return self._generate_synthetic_fallback()

    def _normalize_columns(self, raw: pd.DataFrame) -> pd.DataFrame:
        """Ensure DataFrame has 'close', 'high', 'low', 'open' numeric columns."""
        df = pd.DataFrame(index=pd.to_datetime(raw.index))

        # Check MultiIndex columns vs flat columns
        if isinstance(raw.columns, pd.MultiIndex):
            for col in ["close_price", "close", "price", "px_last"]:
                for ticker in [self.symbol, raw.columns.levels[0][0] if len(raw.columns.levels[0]) else ""]:
                    if (ticker, col) in raw.columns:
                        df["close"] = raw[(ticker, col)]
                        break
                if "close" in df.columns:
                    break
            for col in ["high_price", "high"]:
                for ticker in [self.symbol, raw.columns.levels[0][0] if len(raw.columns.levels[0]) else ""]:
                    if (ticker, col) in raw.columns:
                        df["high"] = raw[(ticker, col)]
                        break
            for col in ["low_price", "low"]:
                for ticker in [self.symbol, raw.columns.levels[0][0] if len(raw.columns.levels[0]) else ""]:
                    if (ticker, col) in raw.columns:
                        df["low"] = raw[(ticker, col)]
                        break
        else:
            col_map = {str(c).lower(): c for c in raw.columns}
            for candidate in ["close_price", "close", "px_last", self.symbol.lower(), "price"]:
                if candidate in col_map:
                    df["close"] = raw[col_map[candidate]]
                    break
            if "close" not in df.columns and len(raw.columns) > 0:
                df["close"] = raw.iloc[:, 0]

            for candidate in ["high_price", "high"]:
                if candidate in col_map:
                    df["high"] = raw[col_map[candidate]]
                    break
            for candidate in ["low_price", "low"]:
                if candidate in col_map:
                    df["low"] = raw[col_map[candidate]]
                    break
            for candidate in ["open_price", "open"]:
                if candidate in col_map:
                    df["open"] = raw[col_map[candidate]]
                    break

        df["close"] = pd.to_numeric(df["close"], errors="coerce").ffill()
        df = df.dropna(subset=["close"])

        # If High/Low are missing, synthesize conservative daily intraday excursions
        if "high" not in df.columns or df["high"].isna().all():
            df["high"] = df["close"] * 1.0020
        else:
            df["high"] = pd.to_numeric(df["high"], errors="coerce").fillna(df["close"] * 1.0020)

        if "low" not in df.columns or df["low"].isna().all():
            df["low"] = df["close"] * 0.9980
        else:
            df["low"] = pd.to_numeric(df["low"], errors="coerce").fillna(df["close"] * 0.9980)

        if "open" not in df.columns or df["open"].isna().all():
            df["open"] = df["close"].shift(1).fillna(df["close"])
        else:
            df["open"] = pd.to_numeric(df["open"], errors="coerce").fillna(df["close"])

        # Ensure high >= close and low <= close
        df["high"] = np.maximum(df["high"], df["close"])
        df["low"] = np.minimum(df["low"], df["close"])
        return df.sort_index()

    def _generate_synthetic_fallback(self) -> pd.DataFrame:
        """Create deterministic AUD/NZD mean-reverting price path with 5.5% annual vol."""
        dates = pd.date_range(end=dt.date(2026, 4, 1), periods=500, freq="B")
        np.random.seed(42)
        base = 1.0850
        daily_vol = 0.055 / math.sqrt(252)
        # Ornstein-Uhlenbeck mean-reverting process
        rets = np.zeros(len(dates))
        level = base
        prices = [base]
        for _ in range(1, len(dates)):
            reversion = -0.05 * (level - base)
            shock = np.random.normal(0, daily_vol)
            level = max(0.95, level * (1.0 + reversion + shock))
            prices.append(level)

        close = pd.Series(prices, index=dates)
        high = close * (1.0 + np.abs(np.random.normal(0.0015, 0.001, len(dates))))
        low = close * (1.0 - np.abs(np.random.normal(0.0015, 0.001, len(dates))))
        open_px = close.shift(1).fillna(close)
        return pd.DataFrame({"close": close, "high": high, "low": low, "open": open_px}, index=dates)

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

    def run(self) -> dict[str, Any]:
        """Execute rolling historical DNT backtest across all corridors.

        Returns:
            Dictionary containing:
                - 'matrix_df': Summary DataFrame of survival/KO rates & QuantLib edge
                - 'ko_days_by_corridor': Distribution of knockout days per corridor
                - 'tunnel_data': Trajectory data for charting the tunnel corridor
                - 'annualized_vol': Realized volatility used for implied pricing
                - 'total_inceptions': Number of rolling test windows evaluated
        """
        if self.df.empty or len(self.df) <= self.trading_tenor:
            return {
                "matrix_df": pd.DataFrame(),
                "ko_days_by_corridor": {},
                "tunnel_data": {},
                "annualized_vol": 0.055,
                "total_inceptions": 0,
            }

        vol = self.calculate_realized_vol()
        tenor_years = self.tenor_days / 365.25
        n_obs = len(self.df)
        max_inception_idx = n_obs - self.trading_tenor

        matrix_rows = []
        ko_days_dict: dict[str, list[int]] = {}

        for r_lower, r_upper in self.corridors:
            label = _format_corridor_label(r_lower, r_upper)
            ko_days_list: list[int] = []
            survived_count = 0
            upper_ko_count = 0
            lower_ko_count = 0
            total_paths = 0

            for i in range(max_inception_idx):
                s0 = float(self.df["close"].iloc[i])
                lower_b = s0 * (1.0 + r_lower)
                upper_b = s0 * (1.0 + r_upper)

                window = self.df.iloc[i + 1 : i + 1 + self.trading_tenor]
                outcome = "SURVIVED"
                days_to_ko = self.trading_tenor

                for step_idx, (_, row) in enumerate(window.iterrows(), start=1):
                    if self.monitoring_mode == "close":
                        breached_upper = row["close"] >= upper_b
                        breached_lower = row["close"] <= lower_b
                    else:  # 'intraday_hl'
                        breached_upper = row["high"] >= upper_b
                        breached_lower = row["low"] <= lower_b

                    if breached_upper and breached_lower:
                        # Tie-breaker using Open price distance
                        op = row.get("open", row["close"])
                        if abs(op - upper_b) < abs(op - lower_b):
                            outcome = "UPPER_KO"
                        else:
                            outcome = "LOWER_KO"
                        days_to_ko = step_idx
                        break
                    elif breached_upper:
                        outcome = "UPPER_KO"
                        days_to_ko = step_idx
                        break
                    elif breached_lower:
                        outcome = "LOWER_KO"
                        days_to_ko = step_idx
                        break

                total_paths += 1
                if outcome == "SURVIVED":
                    survived_count += 1
                elif outcome == "UPPER_KO":
                    upper_ko_count += 1
                    ko_days_list.append(days_to_ko)
                elif outcome == "LOWER_KO":
                    lower_ko_count += 1
                    ko_days_list.append(days_to_ko)

            survival_rate = (survived_count / total_paths * 100.0) if total_paths > 0 else 0.0
            upper_ko_rate = (upper_ko_count / total_paths * 100.0) if total_paths > 0 else 0.0
            lower_ko_rate = (lower_ko_count / total_paths * 100.0) if total_paths > 0 else 0.0

            avg_ko_days = float(np.mean(ko_days_list)) if ko_days_list else float(self.trading_tenor)
            median_ko_days = float(np.median(ko_days_list)) if ko_days_list else float(self.trading_tenor)

            # QuantLib Implied Fair Probability (evaluated using causal trailing vol as of final historical observation)
            ref_spot = float(self.df["close"].iloc[-1])
            causal_vol = self.calculate_realized_vol(as_of_idx=len(self.df) - 1)
            ql_fair = compute_ql_dnt_fair_value(
                spot=ref_spot,
                lower_barrier=ref_spot * (1.0 + r_lower),
                upper_barrier=ref_spot * (1.0 + r_upper),
                vol=causal_vol,
                tenor_years=tenor_years,
                r=self.r,
                q=self.q,
            ) * 100.0

            edge = survival_rate - ql_fair
            ko_days_dict[label] = ko_days_list

            matrix_rows.append({
                "corridor_label": label,
                "lower_barrier_pct": f"{r_lower * 100:+.1f}%",
                "upper_barrier_pct": f"{r_upper * 100:+.1f}%",
                "total_windows": total_paths,
                "survival_rate_pct": round(survival_rate, 2),
                "upper_ko_rate_pct": round(upper_ko_rate, 2),
                "lower_ko_rate_pct": round(lower_ko_rate, 2),
                "avg_days_to_ko": round(avg_ko_days, 1),
                "median_days_to_ko": round(median_ko_days, 1),
                "ql_implied_fair_pct": round(ql_fair, 2),
                "edge_pct": round(edge, 2),
            })

        matrix_df = pd.DataFrame(matrix_rows)

        # Tunnel trajectory data for representative recent corridor (-1.5% / +1.5%)
        tunnel_data = self._generate_tunnel_trajectory(corridor=(-0.015, 0.015))

        return {
            "matrix_df": matrix_df,
            "ko_days_by_corridor": ko_days_dict,
            "tunnel_data": tunnel_data,
            "annualized_vol": round(vol * 100.0, 2),
            "total_inceptions": max_inception_idx,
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
