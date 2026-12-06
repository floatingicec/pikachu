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
import math
from typing import Any, Dict, List, Optional, Tuple, Union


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
        ACT/365 vs ACT/360 day-count conventions per leg:
        Money Market convention:
            F = Spot * (1 + r_quote * tau_quote) / (1 + r_base * tau_base)
        Continuous convention:
            F = Spot * exp(r_quote * tau_quote - r_base * tau_base)

        Parameters:
        - spot: Current spot rate (e.g. 1.0850 EURUSD or 155.00 USDJPY)
        - r_base: Base currency interest rate / zero rate in decimal (e.g. 0.035 for 3.5%)
        - r_quote: Quote currency interest rate / zero rate in decimal (e.g. 0.050 for 5.0%)
        - tenor_years: Time to maturity as year fraction (e.g. 90/360 = 0.25)
        - convention: 'money_market' (default linear) or 'continuous'
        - pair: Optional FX pair (e.g. 'GBPUSD') to resolve per-leg ACT/365 vs ACT/360 bases
        - days: Optional exact calendar days to maturity (computes tau_base=days/base_basis, tau_quote=days/quote_basis)
        - base_basis / quote_basis: Optional explicit day-count divisors (360.0 or 365.0) per leg
        - tau_base / tau_quote: Optional explicit per-leg year fractions
        """
        if spot <= 0:
            raise ValueError(f"Spot must be positive, got {spot}")
        if tenor_years < 0:
            raise ValueError(f"tenor_years cannot be negative, got {tenor_years}")

        t_base, t_quote = cls._resolve_cip_leg_taus(
            tenor_years=tenor_years,
            pair=pair,
            days=days,
            base_basis=base_basis,
            quote_basis=quote_basis,
            tau_base=tau_base,
            tau_quote=tau_quote,
        )
        if t_base < 0 or t_quote < 0:
            raise ValueError(f"Leg year fractions cannot be negative, got tau_base={t_base}, tau_quote={t_quote}")
        if t_base == 0 and t_quote == 0:
            return float(spot)

        if convention == "continuous":
            return float(spot * math.exp(r_quote * t_quote - r_base * t_base))

        # Money Market linear CIP with per-currency leg day-count fractions
        base_factor = 1.0 + r_base * t_base
        quote_factor = 1.0 + r_quote * t_quote
        if base_factor <= 0:
            raise ValueError(f"Base discount factor 1 + r_base*tau_base must be positive, got {base_factor}")
        return float(spot * (quote_factor / base_factor))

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
    def calendar_spread(
        cls,
        near_outright: float,
        far_outright: float,
        near_tenor_years: float,
        far_tenor_years: float,
    ) -> Dict[str, float]:
        """
        Computes forward-forward rate F(t1, t2) and annualized forward spread.
        spread_outright = F(t2) - F(t1)
        annualized_roll_yield = (F(t2) - F(t1)) / F(t1) * (1 / (t2 - t1))
        """
        if far_tenor_years <= near_tenor_years:
            raise ValueError(
                f"far_tenor_years ({far_tenor_years}) must be strictly greater than near_tenor_years ({near_tenor_years})"
            )
        if near_outright <= 0 or far_outright <= 0:
            raise ValueError("Forward outrights must be positive")

        dt = far_tenor_years - near_tenor_years
        spread_outright = far_outright - near_outright
        forward_forward_rate = far_outright / near_outright
        annualized_spread = (spread_outright / near_outright) / dt

        return {
            "near_outright": float(near_outright),
            "far_outright": float(far_outright),
            "delta_tenor_years": float(dt),
            "spread_outright": float(spread_outright),
            "forward_forward_ratio": float(forward_forward_rate),
            "annualized_roll_yield": float(annualized_spread),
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
        central bank meeting dates and policy rate shifts (OIS steps).

        Matches both surrounding market pillars (FP1 and FP2) exactly, while modeling the
        slope shifts at each central bank meeting:
            m(t) = m_0 + sum_{tau_k <= t} Delta m_k
            FP(t) = FP1 + m_0 * (t - t1) + sum_{tau_k <= t} Delta m_k * (t - tau_k) + sum J_turn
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
                "meeting_adjustment": 0.0,
                "initial_slope_daily": 0.0,
                "current_slope_daily": 0.0,
                "meetings_applied": [],
                "turns_applied": [],
            }

        scale = cls.pip_scale(pair)
        basis = day_count_basis if day_count_basis is not None else cls.basis_divisor(pair)

        if meetings is None:
            try:
                from src.strategies.turn_detector import get_central_bank_meetings
                meetings = get_central_bank_meetings(pair, start_date=t1, end_date=t2)
            except Exception:
                meetings = []

        # Process straddling central bank meetings
        straddling_meetings = []
        sum_delta_m_x_rem = 0.0

        for m in meetings:
            m_date = cls._to_date(m.get("meeting_date", t1))
            if t1 < m_date <= t2:
                delta = float(m["delta_bps"]) * 1e-4 if "delta_bps" in m else float(m.get("delta_rate", 0.0))
                # Leg orientation: quote rate hike increases forward points (+), base rate hike lowers points (-)
                leg = m.get("leg", "quote")
                leg_sign = -1.0 if leg == "base" else 1.0
                delta_eff = delta * leg_sign
                delta_m = spot * (delta_eff / basis) * scale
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

        # Process any discrete calendar turn jumps (Year-End, Quarter-End)
        total_turn_jump = 0.0
        accrued_turn_jump = 0.0
        applied_turns = []
        if turns is not None:
            for turn in turns:
                td = cls._resolve_turn_accrual_date(turn, t1)
                if t1 < td <= t2:
                    jk = cls._resolve_turn_jump_points(
                        turn, spot=spot, pair=pair, day_count_basis=basis
                    )
                    total_turn_jump += jk
                    if td <= t:
                        accrued_turn_jump += jk
                        applied_turns.append({**turn, "turn_date": td, "jump_points_calc": jk})

        # Solve initial slope m_0
        m0 = ((far_points - near_points) - total_turn_jump - sum_delta_m_x_rem) / float(total_days)

        # Evaluate at broken date t
        broken_points = near_points + (m0 * float(elapsed_days)) + accrued_turn_jump
        current_slope = m0
        applied_meetings = []

        for m in straddling_meetings:
            m_date = m["meeting_date"]
            if m_date <= t:
                broken_points += m["delta_m"] * float((t - m_date).days)
                current_slope += m["delta_m"]
                applied_meetings.append(m)

        broken_outright = cls.points_to_outright(spot, broken_points, pair)

        # Naive linear benchmark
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
        t0 = cls._to_date(val_date) if val_date else dt.date.today()
        scale = cls.pip_scale(pair)
        if day_count_basis is not None:
            base_basis = float(day_count_basis)
            quote_basis = float(day_count_basis)
            basis = float(day_count_basis)
        else:
            base_basis, quote_basis = cls.pair_day_count_bases(pair)
            basis = quote_basis

        if meetings is None:
            try:
                from src.strategies.turn_detector import get_central_bank_meetings
                meetings = get_central_bank_meetings(
                    pair, start_date=t0, end_date=t0 + dt.timedelta(days=days_lookahead + 14)
                )
            except Exception:
                meetings = []

        # Split meetings by leg
        base_meetings = [m for m in meetings if m.get("leg") == "base"]
        quote_meetings = [m for m in meetings if m.get("leg") == "quote"]

        # Map explicit turns by accrual settlement date when provided
        turns_by_date: dict[dt.date, list[dict[str, Any]]] = {}
        if turns:
            for tr in turns:
                td = cls._resolve_turn_accrual_date(tr, t0)
                turns_by_date.setdefault(td, []).append(tr)

        results = []
        cumulative_points = 0.0

        for d in range(days_lookahead + 1):
            cur_date = t0 + dt.timedelta(days=d)

            # OIS rate calculations with per-currency leg day-count bases
            res_base = cls.ois_meeting_step_rate(t0, cur_date, base_rate, base_meetings, day_count_basis=base_basis)
            res_quote = cls.ois_meeting_step_rate(t0, cur_date, quote_rate, quote_meetings, day_count_basis=quote_basis)

            r_base_inst = res_base["instantaneous_rate"]
            r_quote_inst = res_quote["instantaneous_rate"]

            # Daily incremental slope (pure OIS carry slope using per-leg day count)
            daily_slope = spot * ((r_quote_inst / quote_basis) - (r_base_inst / base_basis)) * scale

            # Discrete turn jump landing on cur_date (for d >= 1)
            turn_jump_today = 0.0
            if d > 0 and cur_date in turns_by_date:
                turn_jump_today = sum(
                    cls._resolve_turn_jump_points(tr, spot=spot, pair=pair, day_count_basis=basis)
                    for tr in turns_by_date[cur_date]
                )

            # 1W forward points starting at cur_date
            res_1w_base = cls.ois_meeting_step_rate(cur_date, cur_date + dt.timedelta(days=7), r_base_inst, base_meetings, day_count_basis=base_basis)
            res_1w_quote = cls.ois_meeting_step_rate(cur_date, cur_date + dt.timedelta(days=7), r_quote_inst, quote_meetings, day_count_basis=quote_basis)
            turn_jump_1w = sum(
                cls._resolve_turn_jump_points(tr, spot=spot, pair=pair, day_count_basis=basis)
                for offset in range(1, 8)
                for tr in turns_by_date.get(cur_date + dt.timedelta(days=offset), [])
            )
            fwd_1w_points = spot * (((res_1w_quote["ois_rate"] / quote_basis) - (res_1w_base["ois_rate"] / base_basis)) * 7.0) * scale + turn_jump_1w

            # Cumulative CIP forward points + discrete turn jumps
            if d == 0:
                cumulative_points = 0.0
            else:
                cumulative_points += daily_slope + turn_jump_today

            outright = cls.points_to_outright(spot, cumulative_points, pair)

            # Meeting on this day?
            meeting_today = [m for m in meetings if cls._to_date(m.get("meeting_date")) == cur_date]
            meeting_event = meeting_today[0].get("description", "") if meeting_today else ""

            results.append({
                "date": cur_date,
                "days": d,
                "forward_points": float(round(cumulative_points, 4)),
                "daily_slope": float(round(daily_slope, 5)),
                "turn_jump_points": float(round(turn_jump_today, 5)),
                "effective_daily_slope": float(round(daily_slope + turn_jump_today, 5)),
                "fwd_1w_points": float(round(fwd_1w_points, 4)),
                "outright": float(round(outright, 6)),
                "base_ois_rate": float(round(res_base["ois_rate"] * 100.0, 4)),
                "quote_ois_rate": float(round(res_quote["ois_rate"] * 100.0, 4)),
                "base_inst_rate": float(round(r_base_inst * 100.0, 4)),
                "quote_inst_rate": float(round(r_quote_inst * 100.0, 4)),
                "is_meeting": bool(meeting_today),
                "meeting_event": meeting_event,
            })

        return results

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
        Builds a comprehensive day-by-day FX forward points ladder, explicitly flagging
        any dates encountering calendar turns (Year-End, Quarter-End, IMM) or central bank
        meeting policy rate steps (FOMC, ECB, BOJ, etc.).

        Returns a list of structured daily records ready for tabular and graphical display.
        """
        t0 = cls._to_date(val_date) if val_date else dt.date.today()
        end_date = t0 + dt.timedelta(days=days_lookahead)
        scale = cls.pip_scale(pair)
        basis = day_count_basis if day_count_basis is not None else cls.basis_divisor(pair)

        # 1. Resolve central bank meetings
        if meetings is None:
            try:
                from src.strategies.turn_detector import get_central_bank_meetings
                meetings = get_central_bank_meetings(
                    pair, start_date=t0, end_date=end_date + dt.timedelta(days=7)
                )
            except Exception:
                meetings = []

        # 2. Resolve calendar turns
        if turns is None:
            try:
                from src.pricing.turn_predictor import TurnPredictor
                turns = TurnPredictor.resolve_turns(
                    pair=pair,
                    start_date=t0,
                    end_date=end_date + dt.timedelta(days=7),
                    spot=spot,
                    day_count_basis=basis,
                )
            except Exception:
                try:
                    from src.strategies.turn_detector import get_turns_in_interval
                    turns = get_turns_in_interval(
                        t0, end_date + dt.timedelta(days=7), pair=pair
                    )
                except Exception:
                    turns = []

        turn_map = {cls._resolve_turn_accrual_date(t, t0): t for t in turns}

        # Standard milestone labels
        tenor_milestones = {
            0: "Spot", 1: "ON", 2: "TN", 3: "SN",
            7: "1W", 14: "2W", 21: "3W",
            30: "1M", 60: "2M", 90: "3M",
            120: "4M", 150: "5M", 180: "6M",
            270: "9M", 360: "1Y", 365: "1Y"
        }

        ladder = []
        prev_points = 0.0

        # Scenario A: Interpolate across user/market pillars
        if pillar_dates and pillar_points and len(pillar_dates) == len(pillar_points) and len(pillar_dates) >= 2:
            sorted_pillars = sorted(
                [(cls._to_date(d), float(p)) for d, p in zip(pillar_dates, pillar_points)],
                key=lambda x: x[0],
            )
            p_dates = [p[0] for p in sorted_pillars]
            p_points = [p[1] for p in sorted_pillars]

            for d in range(days_lookahead + 1):
                cur_date = t0 + dt.timedelta(days=d)

                # Find bracket
                if cur_date <= p_dates[0]:
                    bi = 0
                elif cur_date >= p_dates[-1]:
                    bi = len(p_dates) - 2
                else:
                    bi = 0
                    for i in range(len(p_dates) - 1):
                        if p_dates[i] <= cur_date <= p_dates[i + 1]:
                            bi = i
                            break

                res = cls.interpolate_broken_date_with_meeting_steps(
                    broken_date=cur_date,
                    near_pillar_date=p_dates[bi],
                    far_pillar_date=p_dates[bi + 1],
                    near_points=p_points[bi],
                    far_points=p_points[bi + 1],
                    spot=spot,
                    pair=pair,
                    meetings=meetings,
                    turns=turns,
                    day_count_basis=basis,
                )

                pts = res["broken_points"]
                outright = res["broken_outright"]
                daily_slope = (pts - prev_points) if d > 0 else res["current_slope_daily"]
                prev_points = pts

                # Check turn and meetings
                turn_entry = turn_map.get(cur_date)
                turn_type = str(turn_entry.get("turn_type", "")) if turn_entry else ""

                m_today = [m for m in meetings if cls._to_date(m.get("meeting_date")) == cur_date]
                cb_meeting = str(m_today[0].get("central_bank", "")) if m_today else ""
                step_bps = float(m_today[0].get("delta_bps", 0.0)) if m_today else 0.0

                # Form badge
                if cb_meeting and turn_type:
                    event_badge = f"[CB] {cb_meeting} ({step_bps:+g} bps) | [Turn] {turn_type}"
                elif cb_meeting:
                    event_badge = f"[CB] {cb_meeting} ({step_bps:+g} bps)"
                elif turn_type:
                    event_badge = f"[Turn] {turn_type}"
                else:
                    event_badge = ""

                implied_carry = (daily_slope / (spot * scale)) * basis * 100.0

                turn_jump_today = (
                    cls._resolve_turn_jump_points(turn_entry, spot=spot, pair=pair, day_count_basis=basis)
                    if (d > 0 and turn_entry)
                    else 0.0
                )

                ladder.append({
                    "date": cur_date,
                    "days": d,
                    "tenor": tenor_milestones.get(d, f"+{d}d"),
                    "forward_points": float(round(pts, 4)),
                    "outright": float(round(outright, 6)),
                    "daily_slope": float(round(daily_slope, 4)),
                    "turn_jump_points": float(round(turn_jump_today, 4)),
                    "implied_carry_pct": float(round(implied_carry, 3)),
                    "turn_type": turn_type,
                    "cb_meeting": cb_meeting,
                    "cb_step_bps": step_bps if cb_meeting else None,
                    "event": event_badge,
                    "is_turn": bool(turn_type),
                    "is_meeting": bool(cb_meeting),
                })

        # Scenario B: Front-end OIS model
        else:
            raw_curve = cls.front_end_ois_forward_curve(
                spot=spot,
                pair=pair,
                val_date=t0,
                days_lookahead=days_lookahead,
                base_rate=base_rate if base_rate is not None else 0.05,
                quote_rate=quote_rate if quote_rate is not None else 0.03,
                meetings=meetings,
                turns=turns,
                day_count_basis=basis,
            )

            for d, item in enumerate(raw_curve):
                cur_date = item["date"]
                pts = item["forward_points"]
                outright = item["outright"]
                daily_slope = item.get("effective_daily_slope", item["daily_slope"])
                turn_jump_today = float(item.get("turn_jump_points", 0.0))

                turn_entry = turn_map.get(cur_date)
                turn_type = str(turn_entry.get("turn_type", "")) if turn_entry else ""

                m_today = [m for m in meetings if cls._to_date(m.get("meeting_date")) == cur_date]
                cb_meeting = str(m_today[0].get("central_bank", "")) if m_today else ""
                step_bps = float(m_today[0].get("delta_bps", 0.0)) if m_today else 0.0

                if cb_meeting and turn_type:
                    event_badge = f"[CB] {cb_meeting} ({step_bps:+g} bps) | [Turn] {turn_type}"
                elif cb_meeting:
                    event_badge = f"[CB] {cb_meeting} ({step_bps:+g} bps)"
                elif turn_type:
                    event_badge = f"[Turn] {turn_type}"
                else:
                    event_badge = ""

                implied_carry = (daily_slope / (spot * scale)) * basis * 100.0

                ladder.append({
                    "date": cur_date,
                    "days": d,
                    "tenor": tenor_milestones.get(d, f"+{d}d"),
                    "forward_points": float(round(pts, 4)),
                    "outright": float(round(outright, 6)),
                    "daily_slope": float(round(daily_slope, 4)),
                    "turn_jump_points": float(round(turn_jump_today, 4)),
                    "implied_carry_pct": float(round(implied_carry, 3)),
                    "turn_type": turn_type,
                    "cb_meeting": cb_meeting,
                    "cb_step_bps": step_bps if cb_meeting else None,
                    "event": event_badge,
                    "is_turn": bool(turn_type),
                    "is_meeting": bool(cb_meeting),
                })

        if str(schedule_mode or "calendar").lower() == "value_dates":
            from src.strategies.turn_detector import is_joint_business_day

            vd_ladder: list[dict[str, Any]] = []
            prev_row: dict[str, Any] | None = None
            for row in ladder:
                if not is_joint_business_day(row["date"], pair=pair):
                    continue
                rec = dict(row)
                if prev_row is None:
                    p_days = 0
                    p_pts = 0.0
                    pts_per_day = float(rec["daily_slope"])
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

        return ladder
