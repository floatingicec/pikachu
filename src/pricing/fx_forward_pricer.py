"""
Canonical FX Forward and NDF Pricing Engine.

Provides mathematically rigorous pricing for:
- Outright forward rates from spot and forward points (with standard market pip scaling conventions)
- Points calculation from outright rates
- Theoretical forward pricing via Covered Interest Parity (CIP)
- Implied yield calculation from forward points and benchmark curve rates
- Forward-forward calendar spreads and annualized roll yields
- Cross-currency basis (CIP deviation in bps)
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import time
from typing import Any, Dict, List, Optional, Tuple, Union

from src.pricing.valuation_result import (
    ValuationResult,
    ValuationStatus,
    audit_valuation_result,
    compute_inputs_hash,
    make_error_result,
)

logger = logging.getLogger(__name__)


class FXForwardPricer:
    """
    Canonical instrument pricing engine for FX Forwards, NDFs, Forward Points, and Calendar Spreads.
    """

    # Bloomberg standard FX forward-point divisors (10 ** FWD_SCALE) by quote currency
    _PIP_SCALE_1 = frozenset({"KRW", "IDR", "TWD", "PHP", "CLP", "COP", "VND", "ARS"})
    _PIP_SCALE_100 = frozenset({"JPY", "THB", "INR", "HUF"})
    _PIP_SCALE_1000 = frozenset({"CZK"})
    # Standard money-market ACT/365 currencies (all other currencies default to ACT/360)
    _ACT_365_CCYS = frozenset({
        "GBP", "AUD", "NZD", "CAD", "HKD", "SGD", "ZAR",
        "MYR", "THB", "INR", "KRW", "TWD", "ILS", "PLN",
    })
    _TENOR_MILESTONES: Dict[int, str] = {
        0: "Spot", 1: "ON", 2: "TN", 3: "SN",
        7: "1W", 14: "2W", 21: "3W",
        30: "1M", 60: "2M", 90: "3M",
        120: "4M", 150: "5M", 180: "6M",
        270: "9M", 360: "1Y", 365: "1Y",
    }

    @classmethod
    def _clean_pair(cls, pair: str) -> str:
        return (
            pair.upper()
            .replace(" ", "")
            .replace("CURNCY", "")
            .replace("/", "")
            .replace("-", "")
            .replace("_", "")
        )

    @classmethod
    def currency_day_count_basis(cls, currency: str) -> float:
        """Return standard money-market day-count divisor (365.0 or 360.0) for a single currency."""
        ccy = cls._clean_pair(currency)[:3]
        return 365.0 if ccy in cls._ACT_365_CCYS else 360.0

    @classmethod
    def pair_day_count_bases(cls, pair: str) -> Tuple[float, float]:
        """Return (base_day_count_basis, quote_day_count_basis) for a 6-character FX pair."""
        clean = cls._clean_pair(pair)
        if len(clean) >= 6:
            base_ccy = clean[:3]
            quote_ccy = clean[-3:]
            return cls.currency_day_count_basis(base_ccy), cls.currency_day_count_basis(quote_ccy)
        div = cls.currency_day_count_basis(clean)
        return div, div

    @classmethod
    def _resolve_leg_bases(
        cls, pair: str, day_count_basis: float | None
    ) -> Tuple[float, float]:
        """Return (base_basis, quote_basis) honoring per-currency bases unless overridden."""
        if day_count_basis is not None:
            basis = float(day_count_basis)
            if basis <= 0:
                raise ValueError(f"day_count_basis must be positive, got {basis}")
            return basis, basis
        return cls.pair_day_count_bases(pair)

    @classmethod
    def _resolve_cip_leg_taus(
        cls,
        tenor_years: float,
        pair: Optional[str] = None,
        days: Optional[float] = None,
        base_basis: Optional[float] = None,
        quote_basis: Optional[float] = None,
        tau_base: Optional[float] = None,
        tau_quote: Optional[float] = None,
    ) -> Tuple[float, float]:
        """
        Resolve per-leg year fractions (tau_base, tau_quote) respecting per-currency
        ACT/365 vs ACT/360 conventions on each leg independently.
        """
        if pair is not None:
            pair_b, pair_q = cls.pair_day_count_bases(pair)
            if base_basis is None:
                base_basis = pair_b
            if quote_basis is None:
                quote_basis = pair_q

        if days is not None:
            d_val = float(days)
            if d_val < 0:
                raise ValueError(f"days cannot be negative, got {days}")
            b_div = float(base_basis) if base_basis is not None else 360.0
            q_div = float(quote_basis) if quote_basis is not None else 360.0
            if b_div <= 0 or q_div <= 0:
                raise ValueError(f"Day-count bases must be positive, got base={b_div}, quote={q_div}")
            t_b = d_val / b_div
            t_q = d_val / q_div
        elif base_basis is not None and quote_basis is not None and float(base_basis) != float(quote_basis):
            b_div = float(base_basis)
            q_div = float(quote_basis)
            if b_div <= 0 or q_div <= 0:
                raise ValueError(f"Day-count bases must be positive, got base={b_div}, quote={q_div}")
            # Convert actual calendar year fraction (ACT/365) onto each currency's money-market basis
            t_b = float(tenor_years) * (365.0 / b_div)
            t_q = float(tenor_years) * (365.0 / q_div)
        else:
            t_b = float(tenor_years)
            t_q = float(tenor_years)

        if tau_base is not None:
            t_b = float(tau_base)
        if tau_quote is not None:
            t_q = float(tau_quote)
        return t_b, t_q

    @classmethod
    def pip_scale(cls, pair: str) -> float:
        """
        Returns the standard market convention divisor (10 ** FWD_SCALE) for forward points,
        keyed strictly on the quote currency (last 3 letters of the normalized pair):
        - Full-unit NDFs / high-nominal (KRW, IDR, TWD, PHP, CLP, COP, VND, ARS): 1.0 (pip = 1.0)
        - 2-decimal pip currencies (JPY, THB, INR, HUF): 100.0 (pip = 0.01)
        - 3-decimal pip currencies (CZK): 1000.0 (pip = 0.001)
        - Standard 4-decimal G10 & EM (USD, EUR, GBP, AUD, NZD, CAD, CHF, CNH, SGD, HKD, etc.): 10000.0 (pip = 0.0001)
        """
        clean = cls._clean_pair(pair)
        quote = clean[-3:] if len(clean) >= 3 else clean
        if quote in cls._PIP_SCALE_100:
            return 100.0
        if quote in cls._PIP_SCALE_1000:
            return 1000.0
        if quote in cls._PIP_SCALE_1:
            return 1.0
        return 10000.0

    @classmethod
    def pip_value(cls, pair: str) -> float:
        """Returns the price value of 1 forward point (pip) = 1.0 / pip_scale(pair)."""
        return 1.0 / cls.pip_scale(pair)

    @classmethod
    def points_to_outright(cls, spot: float, points: float, pair: str) -> float:
        """
        Converts spot and forward points into the outright forward rate.
        Outright = Spot + (Points / Pip_Scale)
        """
        scale = cls.pip_scale(pair)
        return float(spot + (points / scale))

    @classmethod
    def outright_to_points(cls, spot: float, outright: float, pair: str) -> float:
        """
        Converts spot and outright forward rate into forward points.
        Points = (Outright - Spot) * Pip_Scale
        """
        scale = cls.pip_scale(pair)
        return float((outright - spot) * scale)

    @staticmethod
    def _ensure_finite(**named_values: Optional[float]) -> None:
        """Raise ValueError if any non-None numeric input is NaN or infinite."""
        for name, val in named_values.items():
            if val is not None and not math.isfinite(float(val)):
                raise ValueError(f"{name} must be finite, got {val}")

    @classmethod
    def _evaluate_cip_forward(
        cls,
        spot: float,
        r_base: float,
        r_quote: float,
        t_base: float,
        t_quote: float,
        convention: str,
    ) -> float:
        """Evaluate money-market or continuous CIP forward from resolved per-leg year fractions."""
        if t_base < 0 or t_quote < 0:
            raise ValueError(
                f"Leg year fractions cannot be negative, got tau_base={t_base}, tau_quote={t_quote}"
            )
        if t_base == 0 and t_quote == 0:
            return float(spot)
        if convention == "continuous":
            return float(spot * math.exp(r_quote * t_quote - r_base * t_base))
        base_factor = 1.0 + r_base * t_base
        quote_factor = 1.0 + r_quote * t_quote
        if base_factor <= 0:
            raise ValueError(
                f"Base discount factor 1 + r_base*tau_base must be positive, got {base_factor}"
            )
        return float(spot * (quote_factor / base_factor))

    @classmethod
    def cip_theoretical_forward(
        cls,
        spot: float,
        r_base: float,
        r_quote: float,
        tenor_years: float,
        convention: str = "money_market",
        pair: Optional[str] = None,
        days: Optional[float] = None,
        base_basis: Optional[float] = None,
        quote_basis: Optional[float] = None,
        tau_base: Optional[float] = None,
        tau_quote: Optional[float] = None,
    ) -> float:
        """
        Calculates theoretical forward rate via Covered Interest Parity (CIP) with per-currency
        ACT/365 vs ACT/360 day-count conventions per leg ('money_market' or 'continuous').
        """
        cls._ensure_finite(
            spot=spot, r_base=r_base, r_quote=r_quote, tenor_years=tenor_years,
            days=days, base_basis=base_basis, quote_basis=quote_basis,
            tau_base=tau_base, tau_quote=tau_quote,
        )
        if spot <= 0:
            raise ValueError(f"Spot must be positive, got {spot}")
        if tenor_years < 0:
            raise ValueError(f"tenor_years cannot be negative, got {tenor_years}")
        t_base, t_quote = cls._resolve_cip_leg_taus(
            tenor_years=tenor_years, pair=pair, days=days,
            base_basis=base_basis, quote_basis=quote_basis,
            tau_base=tau_base, tau_quote=tau_quote,
        )
        return cls._evaluate_cip_forward(spot, r_base, r_quote, t_base, t_quote, convention)

    @classmethod
    def implied_quote_yield(
        cls,
        spot: float,
        outright: float,
        r_base: float,
        tenor_years: float,
        pair: Optional[str] = None,
        days: Optional[float] = None,
        base_basis: Optional[float] = None,
        quote_basis: Optional[float] = None,
        tau_base: Optional[float] = None,
        tau_quote: Optional[float] = None,
    ) -> float:
        """
        Derives the quote currency implied yield from market outright forward and base interest rate,
        honouring per-currency ACT/365 vs ACT/360 day-count conventions per leg:
            1 + r_quote * tau_quote = (F / S) * (1 + r_base * tau_base)
            r_quote = [ (F / S) * (1 + r_base * tau_base) - 1 ] / tau_quote
        """
        if spot <= 0 or outright <= 0:
            raise ValueError(f"Spot and outright must be positive, got spot={spot}, outright={outright}")
        t_base, t_quote = cls._resolve_cip_leg_taus(
            tenor_years=tenor_years,
            pair=pair,
            days=days,
            base_basis=base_basis,
            quote_basis=quote_basis,
            tau_base=tau_base,
            tau_quote=tau_quote,
        )
        if t_quote <= 0:
            raise ValueError(f"tau_quote must be positive, got {t_quote}")

        base_factor = 1.0 + r_base * t_base
        quote_factor = (outright / spot) * base_factor
        return float((quote_factor - 1.0) / t_quote)

    @classmethod
    def _discount_factor(
        cls, rate: Optional[float], tenor_years: float, convention: str
    ) -> float:
        """Compute a discount factor under simple or continuous compounding."""
        if rate is None:
            return 1.0
        r = float(rate)
        t = float(tenor_years)
        conv = str(convention or "simple").strip().lower()
        if conv == "continuous":
            return float(math.exp(-r * t))
        if conv == "simple":
            denom = 1.0 + r * t
            if denom <= 0:
                raise ValueError(f"Discount denominator 1 + r*t must be positive, got {denom}")
            return float(1.0 / denom)
        raise ValueError(f"Unsupported discount_convention: {convention!r}")

    @classmethod
    def calendar_spread(
        cls,
        near_outright: float,
        far_outright: float,
        near_tenor_years: float,
        far_tenor_years: float,
        *,
        r_quote: Optional[float] = None,
        r_base: Optional[float] = None,
        notional_base: float = 1.0,
        discount_convention: str = "simple",
    ) -> Dict[str, float]:
        """
        Computes forward-forward rate F(t1, t2), annualized roll yield, and
        quote-currency discounted calendar spread / PV.
        """
        cls._ensure_finite(
            near_outright=near_outright, far_outright=far_outright,
            near_tenor_years=near_tenor_years, far_tenor_years=far_tenor_years,
            r_quote=r_quote, r_base=r_base, notional_base=notional_base,
        )
        if near_tenor_years < 0:
            raise ValueError(f"near_tenor_years cannot be negative, got {near_tenor_years}")
        if far_tenor_years <= near_tenor_years:
            raise ValueError(
                f"far_tenor_years ({far_tenor_years}) must be strictly greater than near_tenor_years ({near_tenor_years})"
            )
        if near_outright <= 0 or far_outright <= 0:
            raise ValueError("Forward outrights must be positive")
        _ = r_base
        dt_yrs = far_tenor_years - near_tenor_years
        spread_outright = far_outright - near_outright
        forward_forward_rate = far_outright / near_outright
        annualized_spread = (spread_outright / near_outright) / dt_yrs
        df_near = cls._discount_factor(r_quote, near_tenor_years, discount_convention)
        df_far = cls._discount_factor(r_quote, far_tenor_years, discount_convention)
        disc_spread = far_outright * (df_far / df_near) - near_outright
        pv_quote = float(notional_base) * (far_outright * df_far - near_outright * df_near)
        return {
            "near_outright": float(near_outright), "far_outright": float(far_outright),
            "delta_tenor_years": float(dt_yrs), "spread_outright": float(spread_outright),
            "forward_forward_ratio": float(forward_forward_rate), "annualized_roll_yield": float(annualized_spread),
            "df_quote_near": float(df_near), "df_quote_far": float(df_far),
            "discounted_spread_outright": float(disc_spread), "pv_quote": float(pv_quote),
        }

    @classmethod
    def cross_currency_basis_bps(
        cls,
        market_outright: float,
        spot: float,
        r_base: float,
        r_quote: float,
        tenor_years: float,
        pair: Optional[str] = None,
        days: Optional[float] = None,
        base_basis: Optional[float] = None,
        quote_basis: Optional[float] = None,
        tau_base: Optional[float] = None,
        tau_quote: Optional[float] = None,
    ) -> float:
        """
        Computes Covered Interest Parity (CIP) deviation in basis points.
        CIP Basis = (Implied Quote Yield - Market Benchmark Quote Yield) * 10,000 bps
        """
        implied_r_quote = cls.implied_quote_yield(
            spot=spot,
            outright=market_outright,
            r_base=r_base,
            tenor_years=tenor_years,
            pair=pair,
            days=days,
            base_basis=base_basis,
            quote_basis=quote_basis,
            tau_base=tau_base,
            tau_quote=tau_quote,
        )
        basis = (implied_r_quote - r_quote) * 10000.0
        return float(basis)

    @classmethod
    def basis_divisor(cls, pair: str) -> float:
        """
        Returns the standard money market day count basis divisor (360.0 or 365.0) for an FX pair's quote currency.
        - ACT/365: GBP, AUD, NZD, CAD, HKD, SGD, ZAR, MYR, THB, INR, KRW, TWD, ILS, PLN
        - ACT/360: Standard USD, EUR, JPY, CHF, CNH, etc.
        """
        clean = cls._clean_pair(pair)
        quote_ccy = clean[-3:] if len(clean) >= 3 else clean
        return cls.currency_day_count_basis(quote_ccy)

    @classmethod
    def turn_jump_to_points(
        cls,
        spot: float,
        jump_rate_bps: float,
        pair: str,
        turn_days: int | float = 5,
        day_count_basis: float | None = None,
    ) -> float:
        """
        Converts an annualized turn jump rate in basis points (bps) into outright forward points (in pips).

        Academic & LSEG Refinitiv Adfin FWDS methodology (Fei 2023, Borio et al. 2018 BIS, Clark 2011):
            J_points = Spot * ( (jump_rate_bps * 1e-4 / basis) * turn_days ) * pip_scale
        """
        basis = day_count_basis if day_count_basis is not None else cls.basis_divisor(pair)
        scale = cls.pip_scale(pair)
        if basis <= 0:
            raise ValueError(f"day_count_basis must be positive, got {basis}")
        delta_fwd = spot * (jump_rate_bps * 1e-4 / basis) * float(turn_days)
        return float(delta_fwd * scale)

    @classmethod
    def points_to_turn_jump(
        cls,
        spot: float,
        points_turn: float,
        pair: str,
        turn_days: int | float = 5,
        day_count_basis: float | None = None,
    ) -> float:
        """
        Inverts forward points (in pips) into the implied annualized turn jump rate in basis points (bps).

        Inverse formula:
            jump_rate_bps = (points_turn / (spot * pip_scale)) * (basis / turn_days) * 1e4
        """
        basis = day_count_basis if day_count_basis is not None else cls.basis_divisor(pair)
        scale = cls.pip_scale(pair)
        if spot <= 0:
            raise ValueError(f"Spot must be positive, got {spot}")
        if turn_days <= 0:
            raise ValueError(f"turn_days must be positive, got {turn_days}")
        if basis <= 0:
            raise ValueError(f"day_count_basis must be positive, got {basis}")
        delta_fwd = points_turn / scale
        jump_rate_decimal = (delta_fwd / spot) * (basis / float(turn_days))
        return float(jump_rate_decimal * 1e4)

    @staticmethod
    def _to_date(val: dt.date | str) -> dt.date:
        if isinstance(val, dt.date) and not isinstance(val, dt.datetime):
            return val
        if isinstance(val, dt.datetime):
            return val.date()
        return dt.date.fromisoformat(str(val)[:10])

    @classmethod
    def _resolve_turn_accrual_date(cls, turn: dict[str, Any], fallback: dt.date) -> dt.date:
        """Return the settlement date on which a discrete turn accrues (``turn_end`` when spanning an interval)."""
        if turn.get("turn_end") is not None:
            t_end = cls._to_date(turn["turn_end"])
            t_start_raw = turn.get("turn_start")
            t_start = cls._to_date(t_start_raw) if t_start_raw is not None else None
            if t_start is None or t_end > t_start:
                return t_end
        raw = turn.get("turn_date") or turn.get("turn_start") or fallback
        return cls._to_date(raw)

    @classmethod
    def _resolve_turn_jump_points(
        cls,
        turn: dict[str, Any],
        spot: float,
        pair: str,
        day_count_basis: float | None = None,
    ) -> float:
        """Resolve a turn record's jump impact in forward pips from points or annualized bps."""
        if turn.get("jump_points") is not None:
            return float(turn["jump_points"])
        if turn.get("jump_rate_bps") is not None:
            return cls.turn_jump_to_points(
                spot=spot,
                jump_rate_bps=float(turn["jump_rate_bps"]),
                pair=pair,
                turn_days=turn.get("turn_days", 5),
                day_count_basis=day_count_basis,
            )
        return 0.0

    @classmethod
    def interpolate_broken_date_points(
        cls,
        broken_date: dt.date | str,
        near_pillar_date: dt.date | str,
        far_pillar_date: dt.date | str,
        near_points: float,
        far_points: float,
        spot: float,
        pair: str,
        turns: list[dict[str, Any]] | None = None,
        day_count_basis: float | None = None,
    ) -> dict[str, Any]:
        """
        LSEG Refinitiv Adfin FWDS / academic piecewise turn-adjusted broken date interpolation.

        Standard naive linear interpolation smears turn jumps across the entire pillar interval,
        distorting broken dates and short-term implied yield curves. The LSEG Adfin piecewise approach:
        1. Identifies discrete turn jumps J_k between near and far pillars (t1 < tau_k <= t2)
        2. Strips out turn jumps to calculate the underlying smooth daily slope:
           m_smooth = ( (FP2 - FP1) - sum(J_k) ) / (t2 - t1)
        3. Re-injects discrete turn jumps crossed up to the broken date t:
           FP(t) = FP1 + m_smooth * (t - t1) + sum_{tau_k <= t} J_k

        Returns:
            dict containing broken_points, broken_outright, naive_points, turn_adjustment,
            smooth_slope_daily, total_turn_jump, and applied turns.
        """
        t = cls._to_date(broken_date)
        t1 = cls._to_date(near_pillar_date)
        t2 = cls._to_date(far_pillar_date)

        if t1 > t2:
            raise ValueError(f"near_pillar_date ({t1}) must be <= far_pillar_date ({t2})")

        total_days = (t2 - t1).days
        elapsed_days = (t - t1).days

        if total_days == 0:
            outright = cls.points_to_outright(spot, near_points, pair)
            return {
                "broken_date": t,
                "broken_points": float(near_points),
                "broken_outright": float(outright),
                "naive_points": float(near_points),
                "turn_adjustment": 0.0,
                "smooth_slope_daily": 0.0,
                "total_turn_jump": 0.0,
                "turns_applied": [],
                "turns_straddling": [],
            }

        if turns is None:
            try:
                from src.pricing.turn_predictor import TurnPredictor
                turns = TurnPredictor.resolve_turns(
                    pair=pair,
                    start_date=t1,
                    end_date=t2,
                    spot=spot,
                    day_count_basis=day_count_basis,
                )
            except Exception:
                try:
                    from src.strategies.turn_detector import get_turns_in_interval
                    turns = get_turns_in_interval(t1, t2, pair=pair)
                except Exception:
                    turns = []

        # Process straddling turns
        straddling_turns: list[dict[str, Any]] = []
        applied_turns: list[dict[str, Any]] = []
        j_total = 0.0
        j_accrued = 0.0

        for turn in turns:
            turn_d = cls._resolve_turn_accrual_date(turn, t1)
            if t1 < turn_d <= t2:
                jk = cls._resolve_turn_jump_points(
                    turn, spot=spot, pair=pair, day_count_basis=day_count_basis
                )

                turn_record = {**turn, "turn_date": turn_d, "jump_points_calc": jk}
                straddling_turns.append(turn_record)
                j_total += jk

                if turn_d <= t:
                    j_accrued += jk
                    applied_turns.append(turn_record)

        # Smooth linear slope stripping discrete turn jumps
        m_smooth = ((far_points - near_points) - j_total) / float(total_days)

        # Broken points via piecewise turn-jump formula
        broken_points = near_points + (m_smooth * float(elapsed_days)) + j_accrued
        broken_outright = cls.points_to_outright(spot, broken_points, pair)

        # Naive linear benchmark without turn awareness
        m_naive = (far_points - near_points) / float(total_days)
        naive_points = near_points + (m_naive * float(elapsed_days))
        turn_adjustment = broken_points - naive_points

        return {
            "broken_date": t,
            "broken_points": float(round(broken_points, 5)),
            "broken_outright": float(round(broken_outright, 6)),
            "naive_points": float(round(naive_points, 5)),
            "turn_adjustment": float(round(turn_adjustment, 5)),
            "smooth_slope_daily": float(m_smooth),
            "total_turn_jump": float(j_total),
            "turns_applied": applied_turns,
            "turns_straddling": straddling_turns,
        }

    @classmethod
    def strip_turn_effect(
        cls,
        near_points: float,
        far_points: float,
        near_date: dt.date | str,
        far_date: dt.date | str,
        spot: float,
        pair: str,
        smooth_slope_daily: float | None = None,
        cip_smooth_points_delta: float | None = None,
        turn_days: int | float = 5,
        turn_type: str = "Year-End",
        day_count_basis: float | None = None,
    ) -> dict[str, Any]:
        """
        Decomposes the observed forward points spread between two pillars straddling a turn
        into smooth interest rate curve contribution and isolated turn jump.

        Delta FP_total = Delta FP_smooth + J_points
        J_points = Delta FP_total - Delta FP_smooth
        turn_rate_bps = points_to_turn_jump(spot, J_points, pair, turn_days)
        """
        t1 = cls._to_date(near_date)
        t2 = cls._to_date(far_date)
        total_days = max(1, (t2 - t1).days)
        total_spread = far_points - near_points

        if cip_smooth_points_delta is not None:
            smooth_spread = float(cip_smooth_points_delta)
        elif smooth_slope_daily is not None:
            smooth_spread = float(smooth_slope_daily * total_days)
        else:
            smooth_spread = 0.0

        turn_points_jump = total_spread - smooth_spread
        turn_jump_bps = cls.points_to_turn_jump(
            spot=spot,
            points_turn=turn_points_jump,
            pair=pair,
            turn_days=turn_days,
            day_count_basis=day_count_basis,
        )

        return {
            "pair": pair,
            "turn_type": turn_type,
            "total_points_spread": float(round(total_spread, 5)),
            "smooth_points_spread": float(round(smooth_spread, 5)),
            "turn_points_jump": float(round(turn_points_jump, 5)),
            "turn_jump_rate_bps": float(round(turn_jump_bps, 2)),
            "turn_days": float(turn_days),
            "near_date": t1,
            "far_date": t2,
        }

    @classmethod
    def turn_adjusted_forward_curve(
        cls,
        grid_dates: list[dt.date | str],
        pillar_dates: list[dt.date | str],
        pillar_points: list[float],
        spot: float,
        pair: str,
        turns: list[dict[str, Any]] | None = None,
        day_count_basis: float | None = None,
    ) -> list[dict[str, Any]]:
        """
        Constructs a complete forward curve for arbitrary broken/grid dates using piecewise
        turn-adjusted interpolation across multiple market standard pillars.
        """
        if len(pillar_dates) != len(pillar_points):
            raise ValueError("pillar_dates and pillar_points must have identical length")
        if len(pillar_dates) < 2:
            raise ValueError("At least 2 pillars required to construct forward curve")

        # Sort pillars by date
        sorted_pillars = sorted(
            [(cls._to_date(d), float(p)) for d, p in zip(pillar_dates, pillar_points)],
            key=lambda x: x[0],
        )

        results: list[dict[str, Any]] = []
        p_dates = [p[0] for p in sorted_pillars]
        p_points = [p[1] for p in sorted_pillars]

        for gd in grid_dates:
            g_dt = cls._to_date(gd)
            # Find bracket [p_dates[i], p_dates[i+1]]
            if g_dt <= p_dates[0]:
                bracket_i = 0
            elif g_dt >= p_dates[-1]:
                bracket_i = len(p_dates) - 2
            else:
                bracket_i = 0
                for i in range(len(p_dates) - 1):
                    if p_dates[i] <= g_dt <= p_dates[i + 1]:
                        bracket_i = i
                        break

            res = cls.interpolate_broken_date_points(
                broken_date=g_dt,
                near_pillar_date=p_dates[bracket_i],
                far_pillar_date=p_dates[bracket_i + 1],
                near_points=p_points[bracket_i],
                far_points=p_points[bracket_i + 1],
                spot=spot,
                pair=pair,
                turns=turns,
                day_count_basis=day_count_basis,
            )
            results.append(res)

        return results

    @classmethod
    def ois_meeting_step_rate(
        cls,
        val_date: dt.date | str,
        tenor_date: dt.date | str,
        initial_rate: float,
        meetings: list[dict[str, Any]] | None = None,
        compounding: str = "daily",
        day_count_basis: float = 360.0,
    ) -> dict[str, Any]:
        """
        Calculates the exact OIS zero/fixing rate and instantaneous rate path across a central bank
        meeting schedule where the policy rate steps discretely on meeting dates.

        Parameters:
        - val_date: Value / spot date
        - tenor_date: Maturity / settlement date
        - initial_rate: Initial policy / overnight rate in decimal (e.g. 0.0525 for 5.25%)
        - meetings: List of meeting dicts, each with 'meeting_date' and 'delta_bps' (or 'delta_rate')
        - compounding: 'daily' (standard OIS ACT/360 or ACT/365 compounding) or 'simple' (day-weighted average)
        - day_count_basis: 360.0 or 365.0
        """
        t0 = cls._to_date(val_date)
        t1 = cls._to_date(tenor_date)
        total_days = (t1 - t0).days

        if total_days <= 0:
            return {
                "val_date": t0,
                "tenor_date": t1,
                "days": 0,
                "ois_rate": float(initial_rate),
                "instantaneous_rate": float(initial_rate),
                "discount_factor": 1.0,
                "meetings_crossed": [],
            }

        # Parse and sort meetings
        parsed_meetings = []
        if meetings:
            for m in meetings:
                m_date = cls._to_date(m.get("meeting_date", t0))
                delta = float(m["delta_bps"]) * 1e-4 if "delta_bps" in m else float(m.get("delta_rate", 0.0))
                parsed_meetings.append({**m, "meeting_date": m_date, "delta_rate": delta})
            parsed_meetings.sort(key=lambda x: x["meeting_date"])

        # Determine daily rates and compounding
        df = 1.0
        daily_rates = []
        crossed_meetings = []
        current_r = initial_rate

        for i in range(total_days):
            cur_date = t0 + dt.timedelta(days=i)
            # Apply any meetings on cur_date
            for m in parsed_meetings:
                if m["meeting_date"] == cur_date:
                    current_r += m["delta_rate"]
                    crossed_meetings.append(m)
            daily_rates.append(current_r)
            df *= 1.0 / (1.0 + current_r / day_count_basis)

        if compounding == "daily":
            bar_r = (1.0 / df - 1.0) * (day_count_basis / float(total_days))
        else:
            bar_r = sum(daily_rates) / float(total_days)
            df = 1.0 / (1.0 + bar_r * (total_days / day_count_basis))

        return {
            "val_date": t0,
            "tenor_date": t1,
            "days": total_days,
            "ois_rate": float(round(bar_r, 6)),
            "instantaneous_rate": float(round(current_r, 6)),
            "discount_factor": float(round(df, 8)),
            "meetings_crossed": crossed_meetings,
        }

    @classmethod
    def _resolve_meetings_for_interval(
        cls,
        pair: str,
        start_date: dt.date,
        end_date: dt.date,
        meetings: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        """Return provided meetings or load scheduled central bank meetings for [start_date, end_date]."""
        if meetings is not None:
            return meetings
        try:
            from src.strategies.turn_detector import get_central_bank_meetings
            return get_central_bank_meetings(pair, start_date=start_date, end_date=end_date)
        except Exception as exc:
            logger.warning("Failed to resolve central bank meetings for %s: %s", pair, exc)
            return []

    @classmethod
    def _collect_straddling_meetings(
        cls,
        meetings: list[dict[str, Any]],
        t1: dt.date,
        t2: dt.date,
        spot: float,
        scale: float,
        base_basis: float,
        quote_basis: float,
    ) -> Tuple[list[dict[str, Any]], float]:
        """Collect central bank meetings in (t1, t2] using per-leg day-count bases."""
        straddling_meetings: list[dict[str, Any]] = []
        sum_delta_m_x_rem = 0.0
        for m in meetings:
            m_date = cls._to_date(m.get("meeting_date", t1))
            if not (t1 < m_date <= t2):
                continue
            delta = (
                float(m["delta_bps"]) * 1e-4
                if "delta_bps" in m
                else float(m.get("delta_rate", 0.0))
            )
            leg = str(m.get("leg", "quote")).lower()
            leg_sign = -1.0 if leg == "base" else 1.0
            leg_basis = base_basis if leg == "base" else quote_basis
            delta_eff = delta * leg_sign
            delta_m = spot * (delta_eff / leg_basis) * scale
            rem_days = (t2 - m_date).days
            sum_delta_m_x_rem += delta_m * rem_days
            straddling_meetings.append({
                **m,
                "meeting_date": m_date,
                "delta_rate_eff": delta_eff,
                "delta_m": delta_m,
                "rem_days": rem_days,
            })
        straddling_meetings.sort(key=lambda x: x["meeting_date"])
        return straddling_meetings, sum_delta_m_x_rem

    @classmethod
    def _collect_interval_turns(
        cls,
        turns: list[dict[str, Any]] | None,
        t: dt.date,
        t1: dt.date,
        t2: dt.date,
        spot: float,
        pair: str,
        quote_basis: float,
    ) -> Tuple[float, float, list[dict[str, Any]]]:
        """Collect calendar turns in (t1, t2] and accrued turns up to broken_date t."""
        total_turn_jump = 0.0
        accrued_turn_jump = 0.0
        applied_turns: list[dict[str, Any]] = []
        if turns is None:
            return total_turn_jump, accrued_turn_jump, applied_turns
        for turn in turns:
            td = cls._resolve_turn_accrual_date(turn, t1)
            if t1 < td <= t2:
                jk = cls._resolve_turn_jump_points(
                    turn, spot=spot, pair=pair, day_count_basis=quote_basis
                )
                total_turn_jump += jk
                if td <= t:
                    accrued_turn_jump += jk
                    applied_turns.append({**turn, "turn_date": td, "jump_points_calc": jk})
        return total_turn_jump, accrued_turn_jump, applied_turns

    @classmethod
    def _evaluate_meeting_step_points(
        cls,
        t: dt.date,
        t1: dt.date,
        t2: dt.date,
        near_points: float,
        far_points: float,
        spot: float,
        pair: str,
        straddling_meetings: list[dict[str, Any]],
        sum_delta_m_x_rem: float,
        total_turn_jump: float,
        accrued_turn_jump: float,
        applied_turns: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Evaluate piecewise meeting-step and turn-adjusted forward points at broken_date t."""
        total_days = (t2 - t1).days
        elapsed_days = (t - t1).days
        m0 = ((far_points - near_points) - total_turn_jump - sum_delta_m_x_rem) / float(total_days)
        broken_points = near_points + (m0 * float(elapsed_days)) + accrued_turn_jump
        current_slope = m0
        applied_meetings: list[dict[str, Any]] = []
        for m in straddling_meetings:
            m_date = m["meeting_date"]
            if m_date <= t:
                broken_points += m["delta_m"] * float((t - m_date).days)
                current_slope += m["delta_m"]
                applied_meetings.append(m)
        broken_outright = cls.points_to_outright(spot, broken_points, pair)
        m_naive = (far_points - near_points) / float(total_days)
        naive_points = near_points + (m_naive * float(elapsed_days))
        adjustment = broken_points - naive_points
        return {
            "broken_date": t,
            "broken_points": float(round(broken_points, 5)),
            "broken_outright": float(round(broken_outright, 6)),
            "naive_points": float(round(naive_points, 5)),
            "meeting_adjustment": float(round(adjustment, 5)),
            "initial_slope_daily": float(m0),
            "current_slope_daily": float(current_slope),
            "meetings_applied": applied_meetings,
            "turns_applied": applied_turns,
        }

    @classmethod
    def interpolate_broken_date_with_meeting_steps(
        cls,
        broken_date: dt.date | str,
        near_pillar_date: dt.date | str,
        far_pillar_date: dt.date | str,
        near_points: float,
        far_points: float,
        spot: float,
        pair: str,
        meetings: list[dict[str, Any]] | None = None,
        turns: list[dict[str, Any]] | None = None,
        day_count_basis: float | None = None,
    ) -> dict[str, Any]:
        """
        Interpolates broken dates along the front end of the curve by accounting for discrete
        central bank meeting dates and policy rate shifts (OIS steps), respecting per-leg
        ACT/360 vs ACT/365 day-count conventions.
        """
        t = cls._to_date(broken_date)
        t1 = cls._to_date(near_pillar_date)
        t2 = cls._to_date(far_pillar_date)
        if t1 > t2:
            raise ValueError(f"near_pillar_date ({t1}) must be <= far_pillar_date ({t2})")
        if (t2 - t1).days == 0:
            outright = cls.points_to_outright(spot, near_points, pair)
            return {
                "broken_date": t, "broken_points": float(near_points),
                "broken_outright": float(outright), "naive_points": float(near_points),
                "meeting_adjustment": 0.0, "initial_slope_daily": 0.0,
                "current_slope_daily": 0.0, "meetings_applied": [], "turns_applied": [],
            }
        scale = cls.pip_scale(pair)
        base_basis, quote_basis = cls._resolve_leg_bases(pair, day_count_basis)
        eff_meetings = cls._resolve_meetings_for_interval(pair, t1, t2, meetings)
        straddling, sum_dm_rem = cls._collect_straddling_meetings(
            eff_meetings, t1, t2, spot, scale, base_basis, quote_basis
        )
        total_turn, accrued_turn, applied_turns = cls._collect_interval_turns(
            turns, t, t1, t2, spot, pair, quote_basis
        )
        return cls._evaluate_meeting_step_points(
            t, t1, t2, near_points, far_points, spot, pair,
            straddling, sum_dm_rem, total_turn, accrued_turn, applied_turns,
        )

    @classmethod
    def _resolve_ois_curve_context(
        cls,
        pair: str,
        val_date: dt.date | str | None,
        days_lookahead: int,
        meetings: list[dict[str, Any]] | None,
        turns: list[dict[str, Any]] | None,
        day_count_basis: float | None,
    ) -> dict[str, Any]:
        """Resolve day-count bases, per-leg meeting schedules, and turn lookup for OIS curves."""
        t0 = cls._to_date(val_date) if val_date else dt.date.today()
        scale = cls.pip_scale(pair)
        base_basis, quote_basis = cls._resolve_leg_bases(pair, day_count_basis)
        basis = float(day_count_basis) if day_count_basis is not None else quote_basis
        eff_meetings = cls._resolve_meetings_for_interval(
            pair, t0, t0 + dt.timedelta(days=days_lookahead + 14), meetings
        )
        base_meetings = [m for m in eff_meetings if str(m.get("leg", "quote")).lower() == "base"]
        quote_meetings = [m for m in eff_meetings if str(m.get("leg", "quote")).lower() == "quote"]
        turns_by_date: dict[dt.date, list[dict[str, Any]]] = {}
        if turns:
            for tr in turns:
                td = cls._resolve_turn_accrual_date(tr, t0)
                turns_by_date.setdefault(td, []).append(tr)
        return {
            "t0": t0, "scale": scale, "base_basis": base_basis, "quote_basis": quote_basis,
            "basis": basis, "eff_meetings": eff_meetings, "base_meetings": base_meetings,
            "quote_meetings": quote_meetings, "turns_by_date": turns_by_date,
        }

    @classmethod
    def _compute_ois_curve_step(
        cls,
        d: int,
        spot: float,
        pair: str,
        base_rate: float,
        quote_rate: float,
        ctx: dict[str, Any],
        cumulative_points: float,
    ) -> Tuple[dict[str, Any], float]:
        """Compute one daily OIS forward curve step including 1W roll and turn jumps."""
        t0, scale, basis = ctx["t0"], ctx["scale"], ctx["basis"]
        b_basis, q_basis = ctx["base_basis"], ctx["quote_basis"]
        b_mtgs, q_mtgs = ctx["base_meetings"], ctx["quote_meetings"]
        cur_date = t0 + dt.timedelta(days=d)
        res_b = cls.ois_meeting_step_rate(t0, cur_date, base_rate, b_mtgs, day_count_basis=b_basis)
        res_q = cls.ois_meeting_step_rate(t0, cur_date, quote_rate, q_mtgs, day_count_basis=q_basis)
        r_b_inst, r_q_inst = res_b["instantaneous_rate"], res_q["instantaneous_rate"]
        daily_slope = spot * ((r_q_inst / q_basis) - (r_b_inst / b_basis)) * scale
        turns_by_date = ctx["turns_by_date"]
        turn_jump_today = (
            sum(cls._resolve_turn_jump_points(tr, spot=spot, pair=pair, day_count_basis=basis) for tr in turns_by_date.get(cur_date, []))
            if d > 0 else 0.0
        )
        end_1w = cur_date + dt.timedelta(days=7)
        res_1w_b = cls.ois_meeting_step_rate(cur_date, end_1w, r_b_inst, b_mtgs, day_count_basis=b_basis)
        res_1w_q = cls.ois_meeting_step_rate(cur_date, end_1w, r_q_inst, q_mtgs, day_count_basis=q_basis)
        turn_jump_1w = sum(
            cls._resolve_turn_jump_points(tr, spot=spot, pair=pair, day_count_basis=basis)
            for off in range(1, 8) for tr in turns_by_date.get(cur_date + dt.timedelta(days=off), [])
        )
        fwd_1w = spot * (((res_1w_q["ois_rate"] / q_basis) - (res_1w_b["ois_rate"] / b_basis)) * 7.0) * scale + turn_jump_1w
        cum_pts = 0.0 if d == 0 else cumulative_points + daily_slope + turn_jump_today
        meeting_today = [m for m in ctx["eff_meetings"] if cls._to_date(m.get("meeting_date")) == cur_date]
        row = {
            "date": cur_date, "days": d, "forward_points": float(round(cum_pts, 4)),
            "daily_slope": float(round(daily_slope, 5)), "turn_jump_points": float(round(turn_jump_today, 5)),
            "effective_daily_slope": float(round(daily_slope + turn_jump_today, 5)),
            "fwd_1w_points": float(round(fwd_1w, 4)), "outright": float(round(cls.points_to_outright(spot, cum_pts, pair), 6)),
            "base_ois_rate": float(round(res_b["ois_rate"] * 100.0, 4)),
            "quote_ois_rate": float(round(res_q["ois_rate"] * 100.0, 4)),
            "base_inst_rate": float(round(r_b_inst * 100.0, 4)), "quote_inst_rate": float(round(r_q_inst * 100.0, 4)),
            "is_meeting": bool(meeting_today),
            "meeting_event": cls._distinct_joined_labels(meeting_today, "description"),
        }
        return row, cum_pts

    @classmethod
    def front_end_ois_forward_curve(
        cls,
        spot: float,
        pair: str,
        val_date: dt.date | str | None = None,
        days_lookahead: int = 90,
        base_rate: float = 0.05,
        quote_rate: float = 0.03,
        meetings: list[dict[str, Any]] | None = None,
        turns: list[dict[str, Any]] | None = None,
        day_count_basis: float | None = None,
    ) -> list[dict[str, Any]]:
        """
        Generates the full front-end forward curve taking into account central bank meeting dates
        and OIS step pricing, producing discrete steps in forward slopes and 1W roll points.
        """
        ctx = cls._resolve_ois_curve_context(pair, val_date, days_lookahead, meetings, turns, day_count_basis)
        results: list[dict[str, Any]] = []
        cumulative_points = 0.0
        for d in range(days_lookahead + 1):
            row, cumulative_points = cls._compute_ois_curve_step(
                d, spot, pair, base_rate, quote_rate, ctx, cumulative_points
            )
            results.append(row)
        return results

    @classmethod
    def _resolve_ladder_events(
        cls,
        pair: str,
        t0: dt.date,
        end_date: dt.date,
        spot: float,
        basis: float,
        meetings: list[dict[str, Any]] | None,
        turns: list[dict[str, Any]] | None,
    ) -> Tuple[list[dict[str, Any]], list[dict[str, Any]], dict[dt.date, list[dict[str, Any]]]]:
        """Resolve meetings, turns, and multi-event turns_by_date lookup for the ladder horizon."""
        eff_meetings = cls._resolve_meetings_for_interval(
            pair, t0, end_date + dt.timedelta(days=7), meetings
        )
        if turns is None:
            try:
                from src.pricing.turn_predictor import TurnPredictor
                eff_turns = TurnPredictor.resolve_turns(
                    pair=pair,
                    start_date=t0,
                    end_date=end_date + dt.timedelta(days=7),
                    spot=spot,
                    day_count_basis=basis,
                )
            except Exception as exc:
                logger.warning("TurnPredictor.resolve_turns failed for %s: %s; falling back to turn_detector", pair, exc)
                try:
                    from src.strategies.turn_detector import get_turns_in_interval
                    eff_turns = get_turns_in_interval(t0, end_date + dt.timedelta(days=7), pair=pair)
                except Exception as fallback_exc:
                    logger.warning("Fallback get_turns_in_interval failed for %s: %s", pair, fallback_exc)
                    eff_turns = []
        else:
            eff_turns = turns
        turns_by_date: dict[dt.date, list[dict[str, Any]]] = {}
        for tr in eff_turns:
            td = cls._resolve_turn_accrual_date(tr, t0)
            turns_by_date.setdefault(td, []).append(tr)
        return eff_meetings, eff_turns, turns_by_date

    @staticmethod
    def _distinct_joined_labels(items: list[dict[str, Any]], key: str) -> str:
        """Join non-empty distinct string values for a field using ' + '."""
        labels = [str(item.get(key) or "").strip() for item in items]
        return " + ".join(dict.fromkeys(lbl for lbl in labels if lbl))

    @classmethod
    def _format_ladder_day_events(
        cls,
        cur_date: dt.date,
        meetings: list[dict[str, Any]],
        turns_by_date: dict[dt.date, list[dict[str, Any]]],
        spot: float,
        pair: str,
        basis: float,
        d: int,
    ) -> dict[str, Any]:
        """Aggregate all same-day turns and central bank meetings for a ladder date."""
        day_turns = turns_by_date.get(cur_date, [])
        turn_type = cls._distinct_joined_labels(day_turns, "turn_type")
        turn_jump_today = (
            sum(
                cls._resolve_turn_jump_points(tr, spot=spot, pair=pair, day_count_basis=basis)
                for tr in day_turns
            )
            if (d > 0 and day_turns)
            else 0.0
        )
        m_today = [m for m in meetings if cls._to_date(m.get("meeting_date")) == cur_date]
        cb_meeting = cls._distinct_joined_labels(m_today, "central_bank")
        step_bps = float(sum(float(m.get("delta_bps", 0.0)) for m in m_today)) if m_today else 0.0
        parts = []
        if cb_meeting:
            parts.append(f"[CB] {cb_meeting} ({step_bps:+g} bps)")
        if turn_type:
            parts.append(f"[Turn] {turn_type}")
        return {
            "turn_type": turn_type,
            "turn_jump_today": float(turn_jump_today),
            "cb_meeting": cb_meeting,
            "cb_step_bps": step_bps if cb_meeting else None,
            "event": " | ".join(parts),
            "is_turn": bool(turn_type),
            "is_meeting": bool(cb_meeting),
        }

    @classmethod
    def _build_ladder_row(
        cls,
        cur_date: dt.date,
        d: int,
        pts: float,
        outright: float,
        daily_slope: float,
        spot: float,
        scale: float,
        basis: float,
        events: dict[str, Any],
        turn_jump_override: float | None = None,
    ) -> dict[str, Any]:
        """Construct a standardized daily points ladder row."""
        implied_carry = (daily_slope / (spot * scale)) * basis * 100.0
        turn_jump = events["turn_jump_today"] if turn_jump_override is None else turn_jump_override
        return {
            "date": cur_date,
            "days": d,
            "tenor": cls._TENOR_MILESTONES.get(d, f"+{d}d"),
            "forward_points": float(round(pts, 4)),
            "outright": float(round(outright, 6)),
            "daily_slope": float(round(daily_slope, 4)),
            "turn_jump_points": float(round(turn_jump, 4)),
            "implied_carry_pct": float(round(implied_carry, 3)),
            "turn_type": events["turn_type"],
            "cb_meeting": events["cb_meeting"],
            "cb_step_bps": events["cb_step_bps"],
            "event": events["event"],
            "is_turn": events["is_turn"],
            "is_meeting": events["is_meeting"],
        }

    @classmethod
    def _build_pillar_ladder(
        cls,
        spot: float,
        pair: str,
        t0: dt.date,
        days_lookahead: int,
        pillar_dates: list[dt.date | str],
        pillar_points: list[float],
        meetings: list[dict[str, Any]],
        turns: list[dict[str, Any]],
        turns_by_date: dict[dt.date, list[dict[str, Any]]],
        day_count_basis: float | None,
        scale: float,
        basis: float,
    ) -> list[dict[str, Any]]:
        """Build daily ladder by piecewise meeting-step & turn interpolation across pillars."""
        sorted_pillars = sorted(
            [(cls._to_date(d), float(p)) for d, p in zip(pillar_dates, pillar_points)],
            key=lambda x: x[0],
        )
        p_dates = [p[0] for p in sorted_pillars]
        p_points = [p[1] for p in sorted_pillars]
        ladder: list[dict[str, Any]] = []
        prev_points = 0.0
        for d in range(days_lookahead + 1):
            cur_date = t0 + dt.timedelta(days=d)
            if cur_date <= p_dates[0]:
                bi = 0
            elif cur_date >= p_dates[-1]:
                bi = len(p_dates) - 2
            else:
                bi = next((i for i in range(len(p_dates) - 1) if p_dates[i] <= cur_date <= p_dates[i + 1]), 0)
            res = cls.interpolate_broken_date_with_meeting_steps(
                broken_date=cur_date, near_pillar_date=p_dates[bi], far_pillar_date=p_dates[bi + 1],
                near_points=p_points[bi], far_points=p_points[bi + 1],
                spot=spot, pair=pair, meetings=meetings, turns=turns, day_count_basis=day_count_basis,
            )
            pts = res["broken_points"]
            daily_slope = (pts - prev_points) if d > 0 else res["current_slope_daily"]
            prev_points = pts
            events = cls._format_ladder_day_events(cur_date, meetings, turns_by_date, spot, pair, basis, d)
            ladder.append(cls._build_ladder_row(cur_date, d, pts, res["broken_outright"], daily_slope, spot, scale, basis, events))
        return ladder

    @classmethod
    def _build_ois_ladder(
        cls,
        spot: float,
        pair: str,
        t0: dt.date,
        days_lookahead: int,
        base_rate: float | None,
        quote_rate: float | None,
        meetings: list[dict[str, Any]],
        turns: list[dict[str, Any]],
        turns_by_date: dict[dt.date, list[dict[str, Any]]],
        day_count_basis: float | None,
        scale: float,
        basis: float,
    ) -> list[dict[str, Any]]:
        """Build daily ladder from front-end OIS step curve and discrete turn jumps."""
        if base_rate is None or quote_rate is None:
            raise ValueError(
                "UNAVAILABLE: base_rate and quote_rate must be provided for OIS ladder mode"
            )
        raw_curve = cls.front_end_ois_forward_curve(
            spot=spot,
            pair=pair,
            val_date=t0,
            days_lookahead=days_lookahead,
            base_rate=base_rate,
            quote_rate=quote_rate,
            meetings=meetings,
            turns=turns,
            day_count_basis=day_count_basis,
        )
        ladder: list[dict[str, Any]] = []
        for d, item in enumerate(raw_curve):
            cur_date = item["date"]
            daily_slope = item.get("effective_daily_slope", item["daily_slope"])
            events = cls._format_ladder_day_events(cur_date, meetings, turns_by_date, spot, pair, basis, d)
            ladder.append(cls._build_ladder_row(
                cur_date, d, item["forward_points"], item["outright"], daily_slope,
                spot, scale, basis, events, turn_jump_override=float(item.get("turn_jump_points", 0.0)),
            ))
        return ladder

    @classmethod
    def _filter_value_dates_ladder(
        cls, ladder: list[dict[str, Any]], pair: str
    ) -> list[dict[str, Any]]:
        """Filter ladder rows to joint business value dates and compute period accrual metrics."""
        from src.strategies.turn_detector import is_joint_business_day

        vd_ladder: list[dict[str, Any]] = []
        prev_row: dict[str, Any] | None = None
        for row in ladder:
            if not is_joint_business_day(row["date"], pair=pair):
                continue
            rec = dict(row)
            if prev_row is None:
                p_days, p_pts, pts_per_day = 0, 0.0, float(rec["daily_slope"])
            else:
                p_days = max((rec["date"] - prev_row["date"]).days, 1)
                p_pts = float(rec["forward_points"]) - float(prev_row["forward_points"])
                pts_per_day = p_pts / float(p_days)
            rec["period_days"] = int(p_days)
            rec["period_points"] = float(round(p_pts, 4))
            rec["pts_per_day"] = float(round(pts_per_day, 5))
            vd_ladder.append(rec)
            prev_row = rec
        return vd_ladder

    @classmethod
    def build_daily_points_ladder(
        cls,
        spot: float,
        pair: str,
        val_date: dt.date | str | None = None,
        days_lookahead: int = 60,
        pillar_dates: list[dt.date | str] | None = None,
        pillar_points: list[float] | None = None,
        base_rate: float | None = 0.05,
        quote_rate: float | None = 0.03,
        meetings: list[dict[str, Any]] | None = None,
        turns: list[dict[str, Any]] | None = None,
        day_count_basis: float | None = None,
        schedule_mode: str = "calendar",
    ) -> list[dict[str, Any]]:
        """
        Builds a comprehensive day-by-day FX forward points ladder, preserving per-leg
        day-count bases and aggregating multi-event same-day turns and CB meetings.
        """
        t0 = cls._to_date(val_date) if val_date else dt.date.today()
        end_date = t0 + dt.timedelta(days=days_lookahead)
        scale = cls.pip_scale(pair)
        basis = day_count_basis if day_count_basis is not None else cls.basis_divisor(pair)
        eff_meetings, eff_turns, turns_by_date = cls._resolve_ladder_events(
            pair, t0, end_date, spot, basis, meetings, turns
        )
        if pillar_dates and pillar_points and len(pillar_dates) == len(pillar_points) and len(pillar_dates) >= 2:
            ladder = cls._build_pillar_ladder(
                spot, pair, t0, days_lookahead, pillar_dates, pillar_points,
                eff_meetings, eff_turns, turns_by_date, day_count_basis, scale, basis,
            )
        else:
            ladder = cls._build_ois_ladder(
                spot, pair, t0, days_lookahead, base_rate, quote_rate,
                eff_meetings, eff_turns, turns_by_date, day_count_basis, scale, basis,
            )
        if str(schedule_mode or "calendar").lower() == "value_dates":
            return cls._filter_value_dates_ladder(ladder, pair)
        return ladder

    @classmethod
    def _compute_forward_valuation_payload(
        cls, spot: float, strike_outright: float, r_base: float, r_quote: float,
        tenor_years: float, pair: str, notional_base: float, direction: float,
        base_curr_norm: str, fx_rate_quote_to_base: Optional[float], days: Optional[float],
    ) -> Tuple[Dict[str, Any], float, str, Optional[float], Dict[str, float]]:
        """Compute exact CIP forward valuation, quote-currency PV, delta, and FX conversion."""
        cls._ensure_finite(
            spot=spot, strike_outright=strike_outright, r_base=r_base, r_quote=r_quote,
            tenor_years=tenor_years, notional_base=notional_base, direction=direction,
            fx_rate_quote_to_base=fx_rate_quote_to_base, days=days,
        )
        clean = cls._clean_pair(pair)
        if len(clean) < 6:
            raise ValueError(f"Expected 6-character FX pair, got {pair!r}")
        base_ccy, quote_ccy = clean[:3], clean[-3:]
        fair_outright = cls.cip_theoretical_forward(spot, r_base, r_quote, tenor_years, pair=pair, days=days)
        t_base, t_quote = cls._resolve_cip_leg_taus(tenor_years=tenor_years, pair=pair, days=days)
        quote_factor, base_factor = 1.0 + float(r_quote) * t_quote, 1.0 + float(r_base) * t_base
        if quote_factor <= 0:
            raise ValueError(f"Quote discount denominator must be positive, got {quote_factor}")
        df_quote = 1.0 / quote_factor
        pv_quote = float(direction) * float(notional_base) * (fair_outright - float(strike_outright)) * df_quote
        delta_quote = float(direction) * float(notional_base) * (1.0 / base_factor)
        cls._ensure_finite(pv_quote=pv_quote, delta_quote=delta_quote)
        if fx_rate_quote_to_base is not None:
            fx_to_base: Optional[float] = float(fx_rate_quote_to_base)
        elif quote_ccy == base_curr_norm:
            fx_to_base = 1.0
        elif base_ccy == base_curr_norm:
            fx_to_base = 1.0 / float(spot)
        else:
            fx_to_base = None
        raw = {
            "pair": clean, "base_currency": base_ccy, "quote_currency": quote_ccy,
            "spot": float(spot), "strike_outright": float(strike_outright),
            "fair_outright": float(fair_outright), "df_quote": float(df_quote),
            "tau_base": float(t_base), "tau_quote": float(t_quote),
            "notional_base": float(notional_base), "direction": float(direction),
            "pv_quote": float(pv_quote), "delta_quote": float(delta_quote),
        }
        return raw, float(pv_quote), quote_ccy, fx_to_base, {"delta_quote": float(delta_quote), "fair_outright": float(fair_outright)}

    @classmethod
    def price_forward_result(
        cls,
        spot: float,
        strike_outright: float,
        r_base: float,
        r_quote: float,
        tenor_years: float,
        pair: str,
        *,
        notional_base: float = 1_000_000.0,
        direction: float = 1.0,
        base_currency: str = "USD",
        fx_rate_quote_to_base: Optional[float] = None,
        valuation_date: Optional[dt.date | str] = None,
        days: Optional[float] = None,
    ) -> ValuationResult[Dict[str, Any]]:
        """Price an outright FX forward and return an audited canonical ValuationResult."""
        t0 = time.perf_counter()
        clean = cls._clean_pair(pair)
        quote_ccy = clean[-3:] if len(clean) >= 6 else clean
        base_curr_norm = str(base_currency or "USD").strip().upper()
        val_date: Optional[dt.date] = None
        inputs_hash = compute_inputs_hash({
            "spot": spot, "strike_outright": strike_outright, "r_base": r_base,
            "r_quote": r_quote, "tenor_years": tenor_years, "pair": clean,
            "notional_base": notional_base, "direction": direction,
            "base_currency": base_curr_norm, "fx_rate_quote_to_base": fx_rate_quote_to_base,
            "valuation_date": valuation_date, "days": days,
        })
        try:
            val_date = cls._to_date(valuation_date) if valuation_date is not None else None
            raw, pv_quote, q_ccy, fx_to_base, greeks = cls._compute_forward_valuation_payload(
                spot, strike_outright, r_base, r_quote, tenor_years, pair,
                notional_base, direction, base_curr_norm, fx_rate_quote_to_base, days,
            )
        except Exception as exc:
            return make_error_result(
                str(exc), pricing_model="FXForwardPricer.CIP", currency=quote_ccy,
                base_currency=base_curr_norm, valuation_date=val_date,
                inputs_hash=inputs_hash, execution_time_ms=(time.perf_counter() - t0) * 1000.0,
            )
        result = ValuationResult[Dict[str, Any]](
            status=ValuationStatus.OK, value=raw, present_value=pv_quote,
            currency=q_ccy, base_currency=base_curr_norm, fx_rate_to_base=fx_to_base,
            greeks=greeks, pricing_model="FXForwardPricer.CIP", valuation_date=val_date,
            inputs_hash=inputs_hash, execution_time_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return audit_valuation_result(result)
