"""
Canonical FX Forward and NDF Pricing Engine (LSEG Adfin FWDS / FxDatesAndRates Aligned).

Provides mathematically rigorous pricing for:
- Outright forward rates from spot and forward points (with standard market pip scaling conventions)
- Points calculation from outright rates
- Theoretical forward pricing via Covered Interest Parity (CIP)
- Implied yield calculation from forward points and benchmark curve rates
- Forward-forward calendar spreads and annualized roll yields
- Cross-currency basis (CIP deviation in bps)
- Market-specific turn-adjusted and OIS meeting-stepped broken-date interpolation and daily ladders
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Literal, Optional, Tuple, Union


class FXForwardPricer:
    """
    Canonical instrument pricing engine for FX Forwards, NDFs, Forward Points, and Calendar Spreads.
    """

    @staticmethod
    def pip_scale(pair: str) -> float:
        """
        Returns the standard market convention divisor for forward points.
        - JPY pairs (USDJPY, EURJPY, GBPJPY): 100.0 (points are in sen / 0.01)
        - Asian non-deliverables / high-unit currencies (KRW, IDR, TWD, HUF): 1.0 (points quoted in full units)
        - Standard G10 / EM pairs (EURUSD, GBPUSD, AUDUSD, USDCNH): 10000.0 (points quoted in pips / 0.0001)
        """
        clean = (
            pair.upper()
            .replace(" ", "")
            .replace("CURNCY", "")
            .replace("/", "")
            .replace("-", "")
        )
        if "JPY" in clean:
            return 100.0
        # High nominal currencies quoted outright in full units
        if any(ccy in clean for ccy in ("KRW", "IDR", "TWD", "HUF", "CLP", "COP")):
            return 1.0
        return 10000.0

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
    ) -> float:
        """
        Calculates theoretical forward rate via Covered Interest Parity (CIP):
        Money Market convention:
            F = Spot * (1 + r_quote * tau) / (1 + r_base * tau)
        Continuous convention:
            F = Spot * exp((r_quote - r_base) * tau)
        """
        if spot <= 0:
            raise ValueError(f"Spot must be positive, got {spot}")
        if tenor_years < 0:
            raise ValueError(f"tenor_years cannot be negative, got {tenor_years}")
        if tenor_years == 0:
            return float(spot)

        if convention == "continuous":
            return float(spot * math.exp((r_quote - r_base) * tenor_years))

        # Default Money Market (linear ACT/360 or ACT/365)
        base_factor = 1.0 + r_base * tenor_years
        quote_factor = 1.0 + r_quote * tenor_years
        if base_factor <= 0:
            raise ValueError(f"Base discount factor 1 + r_base*tau must be positive, got {base_factor}")
        return float(spot * (quote_factor / base_factor))

    @classmethod
    def implied_quote_yield(
        cls,
        spot: float,
        outright: float,
        r_base: float,
        tenor_years: float,
    ) -> float:
        """
        Derives the quote currency implied yield from market outright forward and base interest rate:
            1 + r_quote * tau = (F / S) * (1 + r_base * tau)
            r_quote = [ (F / S) * (1 + r_base * tau) - 1 ] / tau
        """
        if spot <= 0 or outright <= 0:
            raise ValueError(f"Spot and outright must be positive, got spot={spot}, outright={outright}")
        if tenor_years <= 0:
            raise ValueError(f"tenor_years must be positive, got {tenor_years}")

        base_factor = 1.0 + r_base * tenor_years
        quote_factor = (outright / spot) * base_factor
        return float((quote_factor - 1.0) / tenor_years)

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

        delta_t = far_tenor_years - near_tenor_years
        spread_outright = far_outright - near_outright
        forward_forward_rate = far_outright / near_outright
        annualized_spread = (spread_outright / near_outright) / delta_t

        return {
            "near_outright": float(near_outright),
            "far_outright": float(far_outright),
            "delta_tenor_years": float(delta_t),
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
        )
        basis = (implied_r_quote - r_quote) * 10000.0
        return float(basis)

    @classmethod
    def basis_divisor(cls, pair: str) -> float:
        """
        Returns the standard money market day count basis divisor (360.0 or 365.0) for an FX pair.
        - ACT/365: GBP, AUD, NZD, CAD quote conventions
        - ACT/360: Standard USD, EUR, JPY, CHF, CNH, and EM currencies
        """
        clean = (
            pair.upper()
            .replace(" ", "")
            .replace("CURNCY", "")
            .replace("/", "")
            .replace("-", "")
            .replace("_", "")
        )
        quote_ccy = clean[3:6] if len(clean) >= 6 else clean
        if any(quote_ccy.startswith(c) for c in ("GBP", "AUD", "NZD", "CAD")):
            return 365.0
        return 360.0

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
        if isinstance(val, dt.datetime):
            return val.date()
        if isinstance(val, dt.date):
            return val
        return dt.date.fromisoformat(str(val)[:10])

    @classmethod
    def _normalize_turn_entry(
        cls,
        turn: dict[str, Any],
        spot: float,
        pair: str,
        day_count_basis: float | None = None,
    ) -> dict[str, Any]:
        """
        Normalizes any turn dictionary into a canonical LSEG Adfin turn record with:
        - turn_start (last pre-turn good value date)
        - turn_end (first post-turn good value date)
        - accrual_days = (turn_end - turn_start).days
        - turn_days
        - jump_points_calc and jump_rate_bps_calc
        """
        raw_start = turn.get("turn_start") or turn.get("turn_date")
        t_start = cls._to_date(raw_start)
        t_date = cls._to_date(turn.get("turn_date") or t_start)

        if turn.get("turn_end") is not None:
            t_end = cls._to_date(turn["turn_end"])
        else:
            try:
                from src.strategies.turn_detector import add_joint_business_days
                t_end = add_joint_business_days(t_start, 1, pair=pair)
            except Exception:
                t_end = t_start + dt.timedelta(days=1)

        if t_end <= t_start:
            t_end = t_start + dt.timedelta(days=1)

        accrual_days = max(1, (t_end - t_start).days)
        t_days = float(turn.get("turn_days", accrual_days))

        if "jump_points" in turn and turn["jump_points"] is not None:
            jk = float(turn["jump_points"])
            j_bps = (
                cls.points_to_turn_jump(
                    spot=spot,
                    points_turn=jk,
                    pair=pair,
                    turn_days=t_days,
                    day_count_basis=day_count_basis,
                )
                if spot > 0
                else 0.0
            )
        elif "jump_rate_bps" in turn and turn["jump_rate_bps"] is not None:
            j_bps = float(turn["jump_rate_bps"])
            jk = cls.turn_jump_to_points(
                spot=spot,
                jump_rate_bps=j_bps,
                pair=pair,
                turn_days=t_days,
                day_count_basis=day_count_basis,
            )
        else:
            jk = 0.0
            j_bps = 0.0

        ttype = str(turn.get("turn_type", "Year-End"))
        sig = str(turn.get("signature", ttype))
        src = str(turn.get("source", "explicit"))

        return {
            **turn,
            "turn_date": t_date,
            "turn_start": t_start,
            "turn_end": t_end,
            "accrual_days": accrual_days,
            "turn_days": t_days,
            "turn_type": ttype,
            "signature": sig,
            "source": src,
            "jump_points_calc": float(jk),
            "jump_rate_bps_calc": float(j_bps),
        }

    @staticmethod
    def _turn_accrual_fraction(d: dt.date, turn_norm: dict[str, Any]) -> float:
        """
        Returns the fraction in [0.0, 1.0] of the turn jump accrued by settlement date ``d``.
        - d <= turn_start: 0.0 (no jump on or before the last pre-turn value date)
        - d >= turn_end:   1.0 (full jump on or after the first post-turn value date)
        - turn_start < d < turn_end: linear pro-rata by calendar night across the turn window.
        """
        t_start = turn_norm["turn_start"]
        t_end = turn_norm["turn_end"]
        if d <= t_start:
            return 0.0
        if d >= t_end:
            return 1.0
        n_days = max(1, (t_end - t_start).days)
        return float((d - t_start).days) / float(n_days)

    @classmethod
    def _auto_resolve_turns(
        cls,
        t1: dt.date,
        t2: dt.date,
        spot: float,
        pair: str,
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
        day_count_basis: float | None = None,
    ) -> list[dict[str, Any]]:
        try:
            from src.pricing.turn_predictor import TurnPredictor
            return TurnPredictor.resolve_turns(
                pair=pair,
                start_date=t1,
                end_date=t2,
                spot=spot,
                turn_overrides=turn_overrides,
                day_count_basis=day_count_basis,
            )
        except Exception:
            try:
                from src.strategies.turn_detector import get_turns_in_interval
                return get_turns_in_interval(t1, t2, pair=pair)
            except Exception:
                return []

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
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        LSEG Refinitiv Adfin FWDS / academic piecewise turn-adjusted broken date interpolation.

        1. Identifies discrete turn windows [turn_start, turn_end] intersecting (t1, t2]
        2. Strips out turn jumps to calculate the underlying smooth daily slope:
           m_smooth = ( (FP2 - FP1) - sum(J_k) ) / (t2 - t1)
        3. Re-injects turn jumps accrued up to broken date t via fractional window accrual alpha_k(t):
           FP(t) = FP1 + m_smooth * (t - t1) + sum_k J_k * (alpha_k(t) - alpha_k(t1))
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
            turns = cls._auto_resolve_turns(t1, t2, spot, pair, turn_overrides=turn_overrides, day_count_basis=day_count_basis)

        straddling_turns: list[dict[str, Any]] = []
        applied_turns: list[dict[str, Any]] = []
        j_total = 0.0
        j_accrued = 0.0

        for turn in turns:
            tn = cls._normalize_turn_entry(turn, spot=spot, pair=pair, day_count_basis=day_count_basis)
            alpha_1 = cls._turn_accrual_fraction(t1, tn)
            alpha_2 = cls._turn_accrual_fraction(t2, tn)
            if alpha_2 > alpha_1:
                jk = tn["jump_points_calc"]
                jk_bracket = jk * (alpha_2 - alpha_1)
                straddling_turns.append(tn)
                j_total += jk_bracket

                alpha_t = cls._turn_accrual_fraction(t, tn)
                if alpha_t > alpha_1:
                    j_accrued += jk * (alpha_t - alpha_1)
                    applied_turns.append({**tn, "accrual_fraction": float(round(alpha_t - alpha_1, 4))})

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
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Constructs a complete forward curve for arbitrary broken/grid dates using piecewise
        turn-adjusted interpolation across multiple market standard pillars.
        """
        if len(pillar_dates) != len(pillar_points):
            raise ValueError("pillar_dates and pillar_points must have identical length")
        if len(pillar_dates) < 2:
            raise ValueError("At least 2 pillars required to construct forward curve")

        sorted_pillars = sorted(
            [(cls._to_date(d), float(p)) for d, p in zip(pillar_dates, pillar_points)],
            key=lambda x: x[0],
        )

        results: list[dict[str, Any]] = []
        p_dates = [p[0] for p in sorted_pillars]
        p_points = [p[1] for p in sorted_pillars]

        for gd in grid_dates:
            g_dt = cls._to_date(gd)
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
                turn_overrides=turn_overrides,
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

        parsed_meetings = []
        if meetings:
            for m in meetings:
                m_date = cls._to_date(m.get("meeting_date", t0))
                delta = float(m["delta_bps"]) * 1e-4 if "delta_bps" in m else float(m.get("delta_rate", 0.0))
                parsed_meetings.append({**m, "meeting_date": m_date, "delta_rate": delta})
            parsed_meetings.sort(key=lambda x: x["meeting_date"])

        df = 1.0
        daily_rates = []
        crossed_meetings = []
        current_r = initial_rate

        for i in range(total_days):
            cur_date = t0 + dt.timedelta(days=i)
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
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Interpolates broken dates along the front end of the curve by accounting for both
        discrete central bank meeting policy rate shifts (OIS steps) and market-specific calendar turns.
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
                "turn_adjustment": 0.0,
                "initial_slope_daily": 0.0,
                "current_slope_daily": 0.0,
                "total_turn_jump": 0.0,
                "meetings_applied": [],
                "turns_applied": [],
                "turns_straddling": [],
            }

        scale = cls.pip_scale(pair)
        basis = day_count_basis if day_count_basis is not None else cls.basis_divisor(pair)

        if meetings is None:
            try:
                from src.strategies.turn_detector import get_central_bank_meetings
                meetings = get_central_bank_meetings(pair, start_date=t1, end_date=t2)
            except Exception:
                meetings = []

        if turns is None:
            turns = cls._auto_resolve_turns(t1, t2, spot, pair, turn_overrides=turn_overrides, day_count_basis=basis)

        # Process straddling central bank meetings
        straddling_meetings = []
        sum_delta_m_x_rem = 0.0

        for m in meetings:
            m_date = cls._to_date(m.get("meeting_date", t1))
            if t1 < m_date <= t2:
                delta = float(m["delta_bps"]) * 1e-4 if "delta_bps" in m else float(m.get("delta_rate", 0.0))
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

        # Process discrete calendar turn jumps (supports both jump_points and jump_rate_bps)
        total_turn_jump = 0.0
        accrued_turn_jump = 0.0
        applied_turns: list[dict[str, Any]] = []
        straddling_turns: list[dict[str, Any]] = []

        for turn in turns:
            tn = cls._normalize_turn_entry(turn, spot=spot, pair=pair, day_count_basis=basis)
            alpha_1 = cls._turn_accrual_fraction(t1, tn)
            alpha_2 = cls._turn_accrual_fraction(t2, tn)
            if alpha_2 > alpha_1:
                jk = tn["jump_points_calc"]
                total_turn_jump += jk * (alpha_2 - alpha_1)
                straddling_turns.append(tn)
                alpha_t = cls._turn_accrual_fraction(t, tn)
                if alpha_t > alpha_1:
                    accrued_turn_jump += jk * (alpha_t - alpha_1)
                    applied_turns.append({**tn, "accrual_fraction": float(round(alpha_t - alpha_1, 4))})

        # Solve initial smooth slope m_0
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
            "turn_adjustment": float(round(adjustment, 5)),
            "initial_slope_daily": float(m0),
            "current_slope_daily": float(current_slope),
            "total_turn_jump": float(total_turn_jump),
            "meetings_applied": applied_meetings,
            "meetings_straddling": straddling_meetings,
            "turns_applied": applied_turns,
            "turns_straddling": straddling_turns,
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
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Generates the full front-end forward curve taking into account central bank meeting dates,
        OIS step pricing, and discrete market-specific calendar turns.
        """
        t0 = cls._to_date(val_date) if val_date else dt.date.today()
        end_horizon = t0 + dt.timedelta(days=days_lookahead + 14)
        scale = cls.pip_scale(pair)
        basis = day_count_basis if day_count_basis is not None else cls.basis_divisor(pair)

        if meetings is None:
            try:
                from src.strategies.turn_detector import get_central_bank_meetings
                meetings = get_central_bank_meetings(pair, start_date=t0, end_date=end_horizon)
            except Exception:
                meetings = []

        if turns is None:
            turns = cls._auto_resolve_turns(t0, end_horizon, spot, pair, turn_overrides=turn_overrides, day_count_basis=basis)

        norm_turns = [
            cls._normalize_turn_entry(t, spot=spot, pair=pair, day_count_basis=basis)
            for t in turns
        ]

        base_meetings = [m for m in meetings if m.get("leg") == "base"]
        quote_meetings = [m for m in meetings if m.get("leg") == "quote"]

        results = []
        cumulative_points = 0.0

        for d in range(days_lookahead + 1):
            cur_date = t0 + dt.timedelta(days=d)
            prev_date = cur_date - dt.timedelta(days=1)

            res_base = cls.ois_meeting_step_rate(t0, cur_date, base_rate, base_meetings, day_count_basis=basis)
            res_quote = cls.ois_meeting_step_rate(t0, cur_date, quote_rate, quote_meetings, day_count_basis=basis)

            r_base_inst = res_base["instantaneous_rate"]
            r_quote_inst = res_quote["instantaneous_rate"]

            smooth_daily_slope = spot * ((r_quote_inst - r_base_inst) / basis) * scale
            turn_daily_pts = 0.0
            if d > 0:
                for tn in norm_turns:
                    d_alpha = cls._turn_accrual_fraction(cur_date, tn) - cls._turn_accrual_fraction(prev_date, tn)
                    if d_alpha > 0.0:
                        turn_daily_pts += tn["jump_points_calc"] * d_alpha

            daily_slope = smooth_daily_slope + turn_daily_pts

            # 1W forward points starting at cur_date (including any turn jump crossed in [cur_date, cur_date + 7d])
            date_1w = cur_date + dt.timedelta(days=7)
            res_1w_base = cls.ois_meeting_step_rate(cur_date, date_1w, r_base_inst, base_meetings, day_count_basis=basis)
            res_1w_quote = cls.ois_meeting_step_rate(cur_date, date_1w, r_quote_inst, quote_meetings, day_count_basis=basis)
            fwd_1w_smooth = spot * (((res_1w_quote["ois_rate"] - res_1w_base["ois_rate"]) * 7.0) / basis) * scale
            turn_1w_pts = sum(
                tn["jump_points_calc"] * max(0.0, cls._turn_accrual_fraction(date_1w, tn) - cls._turn_accrual_fraction(cur_date, tn))
                for tn in norm_turns
            )
            fwd_1w_points = fwd_1w_smooth + turn_1w_pts

            if d == 0:
                cumulative_points = 0.0
            else:
                cumulative_points += daily_slope

            outright = cls.points_to_outright(spot, cumulative_points, pair)

            meeting_today = [m for m in meetings if cls._to_date(m.get("meeting_date")) == cur_date]
            meeting_event = meeting_today[0].get("description", "") if meeting_today else ""

            results.append({
                "date": cur_date,
                "days": d,
                "forward_points": float(round(cumulative_points, 4)),
                "daily_slope": float(round(daily_slope, 5)),
                "smooth_daily_slope": float(round(smooth_daily_slope, 5)),
                "turn_daily_points": float(round(turn_daily_pts, 5)),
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
        turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
        schedule_mode: Literal["calendar", "value_dates"] = "calendar",
    ) -> list[dict[str, Any]]:
        """
        Builds a comprehensive day-by-day FX forward points ladder (LSEG FWDS / FxDatesAndRates),
        incorporating market-specific turns (predicted from past similar turns or manually overridden)
        and central bank meeting policy rate steps.

        Supports:
        - schedule_mode='calendar': every calendar date d in [0, days_lookahead]
        - schedule_mode='value_dates': strictly valid joint business settlement dates with period_days and pts_per_day
        """
        t0 = cls._to_date(val_date) if val_date else dt.date.today()
        end_date = t0 + dt.timedelta(days=days_lookahead)
        scale = cls.pip_scale(pair)
        basis = day_count_basis if day_count_basis is not None else cls.basis_divisor(pair)

        if meetings is None:
            try:
                from src.strategies.turn_detector import get_central_bank_meetings
                meetings = get_central_bank_meetings(
                    pair, start_date=t0, end_date=end_date + dt.timedelta(days=7)
                )
            except Exception:
                meetings = []

        if turns is None:
            turns = cls._auto_resolve_turns(
                t0, end_date + dt.timedelta(days=7), spot, pair, turn_overrides=turn_overrides, day_count_basis=basis
            )

        norm_turns = [
            cls._normalize_turn_entry(t, spot=spot, pair=pair, day_count_basis=basis)
            for t in turns
        ]

        # Map both turn_start/turn_date and turn_end so the ladder flags the turn window clearly
        turn_start_map: dict[dt.date, dict[str, Any]] = {}
        turn_window_map: dict[dt.date, dict[str, Any]] = {}
        for tn in norm_turns:
            turn_start_map[tn["turn_start"]] = tn
            turn_start_map[tn["turn_date"]] = tn
            cur_w = tn["turn_start"]
            while cur_w <= tn["turn_end"]:
                turn_window_map[cur_w] = tn
                cur_w += dt.timedelta(days=1)

        try:
            from src.strategies.turn_detector import add_joint_business_days, is_joint_business_day
        except Exception:
            is_joint_business_day = lambda d, pair=None: d.weekday() < 5
            add_joint_business_days = lambda d, n, pair=None: d + dt.timedelta(days=n)

        tenor_milestones = {
            0: "Spot", 1: "ON", 2: "TN", 3: "SN",
            7: "1W", 14: "2W", 21: "3W",
            30: "1M", 60: "2M", 90: "3M",
            120: "4M", 150: "5M", 180: "6M",
            270: "9M", 360: "1Y", 365: "1Y",
        }

        raw_daily: list[dict[str, Any]] = []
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
                    turns=norm_turns,
                    day_count_basis=basis,
                )

                pts = res["broken_points"]
                outright = res["broken_outright"]
                daily_slope = (pts - prev_points) if d > 0 else res["current_slope_daily"]
                smooth_slope = res["current_slope_daily"]
                turn_daily = daily_slope - smooth_slope if d > 0 else 0.0
                prev_points = pts

                raw_daily.append({
                    "date": cur_date,
                    "days": d,
                    "pts": pts,
                    "naive_points": res["naive_points"],
                    "turn_adjustment": res["turn_adjustment"],
                    "outright": outright,
                    "daily_slope": daily_slope,
                    "smooth_daily_slope": smooth_slope,
                    "turn_daily_points": turn_daily,
                })

        # Scenario B: Front-end OIS + Turns model
        else:
            raw_curve = cls.front_end_ois_forward_curve(
                spot=spot,
                pair=pair,
                val_date=t0,
                days_lookahead=days_lookahead,
                base_rate=base_rate if base_rate is not None else 0.05,
                quote_rate=quote_rate if quote_rate is not None else 0.03,
                meetings=meetings,
                turns=norm_turns,
                day_count_basis=basis,
            )
            start_pts = raw_curve[0]["forward_points"] if raw_curve else 0.0
            end_pts = raw_curve[-1]["forward_points"] if raw_curve else 0.0
            total_n = max(1, len(raw_curve) - 1)

            for d, item in enumerate(raw_curve):
                pts = item["forward_points"]
                naive_pts = start_pts + (end_pts - start_pts) * (float(d) / float(total_n))
                raw_daily.append({
                    "date": item["date"],
                    "days": d,
                    "pts": pts,
                    "naive_points": naive_pts,
                    "turn_adjustment": pts - naive_pts,
                    "outright": item["outright"],
                    "daily_slope": item["daily_slope"],
                    "smooth_daily_slope": item["smooth_daily_slope"],
                    "turn_daily_points": item["turn_daily_points"],
                })

        # Format final ladder in either 'calendar' or 'value_dates' schedule mode
        ladder: list[dict[str, Any]] = []
        prev_vd_date = t0
        prev_vd_pts = raw_daily[0]["pts"] if raw_daily else 0.0

        for item in raw_daily:
            cur_date = item["date"]
            d = item["days"]
            is_good_vd = is_joint_business_day(cur_date, pair=pair)

            if schedule_mode == "value_dates" and d > 0 and not is_good_vd:
                continue

            eff_val_date = cur_date if is_good_vd else add_joint_business_days(cur_date, 1, pair=pair)
            pts = item["pts"]
            outright = item["outright"]

            if schedule_mode == "value_dates":
                period_days = max(1, (cur_date - prev_vd_date).days) if d > 0 else 0
                period_points = (pts - prev_vd_pts) if d > 0 else 0.0
                pts_per_day = (period_points / float(period_days)) if period_days > 0 else item["daily_slope"]
                daily_slope = pts_per_day
                prev_vd_date = cur_date
                prev_vd_pts = pts
            else:
                period_days = 1 if d > 0 else 0
                period_points = item["daily_slope"] if d > 0 else 0.0
                pts_per_day = item["daily_slope"]
                daily_slope = item["daily_slope"]

            turn_entry = turn_start_map.get(cur_date) or (turn_window_map.get(cur_date) if schedule_mode == "value_dates" and item["turn_daily_points"] != 0 else None)
            turn_type = str(turn_entry.get("turn_type", "")) if turn_entry else ""
            turn_sig = str(turn_entry.get("signature", "")) if turn_entry else ""
            turn_src = str(turn_entry.get("source", "")) if turn_entry else ""
            turn_bps = float(turn_entry.get("jump_rate_bps_calc", 0.0)) if turn_entry else None

            m_today = [m for m in meetings if cls._to_date(m.get("meeting_date")) == cur_date]
            cb_meeting = str(m_today[0].get("central_bank", "")) if m_today else ""
            step_bps = float(m_today[0].get("delta_bps", 0.0)) if m_today else 0.0

            if cb_meeting and turn_type:
                event_badge = f"[CB] {cb_meeting} ({step_bps:+g} bps) | [Turn] {turn_type}"
            elif cb_meeting:
                event_badge = f"[CB] {cb_meeting} ({step_bps:+g} bps)"
            elif turn_type:
                event_badge = f"[Turn] {turn_type}" + (f" ({turn_bps:+.0f} bps)" if turn_bps else "")
            else:
                event_badge = ""

            implied_carry = (pts_per_day / (spot * scale)) * basis * 100.0

            ladder.append({
                "date": cur_date,
                "value_date": eff_val_date,
                "days": d,
                "tenor": tenor_milestones.get(d, f"+{d}d"),
                "period_days": int(period_days),
                "period_points": float(round(period_points, 4)),
                "pts_per_day": float(round(pts_per_day, 4)),
                "forward_points": float(round(pts, 4)),
                "naive_points": float(round(item["naive_points"], 4)),
                "turn_adjustment": float(round(item["turn_adjustment"], 4)),
                "outright": float(round(outright, 6)),
                "daily_slope": float(round(daily_slope, 4)),
                "smooth_pts_per_day": float(round(item["smooth_daily_slope"], 4)),
                "turn_pts_per_day": float(round(item["turn_daily_points"], 4)),
                "implied_carry_pct": float(round(implied_carry, 3)),
                "turn_type": turn_type,
                "turn_signature": turn_sig,
                "turn_source": turn_src,
                "turn_rate_bps": turn_bps,
                "cb_meeting": cb_meeting,
                "cb_step_bps": step_bps if cb_meeting else None,
                "event": event_badge,
                "is_turn": bool(turn_type),
                "is_meeting": bool(cb_meeting),
            })

        return ladder
