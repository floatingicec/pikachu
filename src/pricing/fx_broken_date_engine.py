"""
FX Broken Date and Turn-Aware Calendar Roll Engine.
Provides high-precision calendar-day forward point curves, turn isolation, and daily pip roll ladders.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator

logger = logging.getLogger(__name__)


@dataclass
class TurnEvent:
    name: str
    turn_type: str  # "TOY" (Year-End), "QE" (Quarter-End), "ME" (Month-End), "CB" (Central Bank)
    start_date: date
    end_date: date
    premium_pips: float
    description: str


class FXBrokenDateEngine:
    """
    Institutional FX Broken-Date & Daily Pip Roll Engine.
    Generates exact day-by-day forward points and isolates turn jump discontinuities.
    """

    STANDARD_TENOR_DAYS = {
        "ON": 1,
        "TN": 1,
        "SN": 1,
        "1W": 7,
        "2W": 14,
        "3W": 21,
        "1M": 30,
        "2M": 60,
        "3M": 90,
        "4M": 120,
        "5M": 150,
        "6M": 180,
        "9M": 270,
        "1Y": 360,
        "18M": 540,
        "2Y": 720,
    }

    def __init__(self, ccy_pair: str = "EURUSD", spot: float = 1.0850, pip_scale: float = 10000.0):
        self.ccy_pair = ccy_pair.upper()
        self.spot = float(spot)
        self.pip_scale = 100.0 if "JPY" in self.ccy_pair else float(pip_scale)

    def detect_calendar_turns(self, as_of: date, max_days: int = 365) -> List[TurnEvent]:
        """
        Identifies calendar turn boundaries (Year-End, Quarter-End, Month-End) across the forward horizon.
        """
        turns: List[TurnEvent] = []
        current = as_of

        for d in range(1, max_days + 1):
            target = as_of + timedelta(days=d)
            next_day = target + timedelta(days=1)

            # Year-End Turn (TOY)
            if target.month == 12 and target.day == 31:
                turns.append(
                    TurnEvent(
                        name=f"Year-End {target.year} (TOY)",
                        turn_type="TOY",
                        start_date=target,
                        end_date=next_day,
                        premium_pips=12.5 if "EUR" in self.ccy_pair else 15.0,
                        description=f"Year-End Balance Sheet & G-SIB Levy Turn {target.year}/{next_day.year}",
                    )
                )
            # Quarter-End Turn (Q1: Mar 31, Q2: Jun 30, Q3: Sep 30)
            elif target.month in (3, 6, 9) and next_day.month != target.month:
                q_num = target.month // 3
                turns.append(
                    TurnEvent(
                        name=f"Q{q_num} Quarter-End Turn",
                        turn_type="QE",
                        start_date=target,
                        end_date=next_day,
                        premium_pips=3.5,
                        description=f"Q{q_num} Bank Reporting & Balance Sheet Window Dressing",
                    )
                )
            # Month-End Turn (other months)
            elif next_day.month != target.month and target.month not in (3, 6, 9, 12):
                turns.append(
                    TurnEvent(
                        name=f"{target.strftime('%b')} Month-End Turn",
                        turn_type="ME",
                        start_date=target,
                        end_date=next_day,
                        premium_pips=1.2,
                        description=f"Monthly Balance Sheet Turn for {target.strftime('%B %Y')}",
                    )
                )

        return turns

    def build_daily_roll_ladder(
        self,
        as_of: date,
        base_tenor_points: Optional[Dict[str, float]] = None,
        turn_overrides: Optional[List[TurnEvent]] = None,
        max_days: int = 365,
    ) -> pd.DataFrame:
        """
        Constructs an exact day-by-day ($d \in [0, max_days]$) broken-date ladder with pip roll carry.
        """
        # Default benchmark points if not supplied
        if not base_tenor_points:
            base_tenor_points = {
                "ON": 0.15,
                "TN": 0.15,
                "SN": 0.15,
                "1W": 1.20,
                "1M": 5.40,
                "2M": 11.20,
                "3M": 18.50,
                "6M": 42.00,
                "9M": 70.00,
                "1Y": 98.00,
            }

        # Tenor Days Mapping
        days_points = [(0, 0.0)]
        for tenor, pts in base_tenor_points.items():
            if tenor in self.STANDARD_TENOR_DAYS:
                days_points.append((self.STANDARD_TENOR_DAYS[tenor], pts))

        days_points = sorted(list(set(days_points)), key=lambda x: x[0])
        knots_x = np.array([x[0] for x in days_points], dtype=float)
        knots_y = np.array([x[1] for x in days_points], dtype=float)

        # Monotonic PCHIP Interpolation for smooth base curve
        pchip = PchipInterpolator(knots_x, knots_y)

        # Detect or apply turn events
        turn_events = turn_overrides if turn_overrides is not None else self.detect_calendar_turns(as_of, max_days)
        turn_lookup = {t.start_date: t for t in turn_events}

        records = []
        cum_turn_pips = 0.0

        for d in range(0, max_days + 1):
            settle_date = as_of + timedelta(days=d)
            base_pips = float(pchip(d))

            # Check if this date activates a turn jump
            turn_tag = "—"
            turn_jump = 0.0
            if settle_date in turn_lookup:
                evt = turn_lookup[settle_date]
                turn_tag = evt.name
                turn_jump = evt.premium_pips
                cum_turn_pips += turn_jump

            total_fwd_points = base_pips + cum_turn_pips
            outright_fwd = self.spot + (total_fwd_points / self.pip_scale)

            # Implied annualized basis / yield diff
            if d > 0:
                implied_rate_diff_pct = ((outright_fwd / self.spot - 1.0) * (360.0 / d)) * 100.0
            else:
                implied_rate_diff_pct = 0.0

            records.append({
                "settle_date": settle_date,
                "days_from_spot": d,
                "forward_outright": outright_fwd,
                "forward_points": total_fwd_points,
                "base_points": base_pips,
                "turn_component_pips": cum_turn_pips,
                "turn_tag": turn_tag,
                "turn_jump_pips": turn_jump,
                "implied_rate_diff_pct": implied_rate_diff_pct,
            })

        df = pd.DataFrame(records)

        # Calculate daily pip roll change: d_points/dt
        df["daily_pip_roll"] = df["forward_points"].diff().fillna(0.0)
        df["daily_carry_base"] = df["base_points"].diff().fillna(0.0)

        return df

    def get_turn_summary(self, as_of: date, max_days: int = 365) -> pd.DataFrame:
        """
        Summarizes isolated turn premiums, jump sizes, and annualized carry costs.
        """
        turns = self.detect_calendar_turns(as_of, max_days)
        records = []
        for t in turns:
            days_to_turn = (t.start_date - as_of).days
            ann_rate_impact_bps = (t.premium_pips / self.pip_scale) * (360.0 / 1.0) * 10000.0
            records.append({
                "turn_name": t.name,
                "turn_type": t.turn_type,
                "start_date": t.start_date.isoformat(),
                "end_date": t.end_date.isoformat(),
                "days_to_turn": days_to_turn,
                "turn_premium_pips": t.premium_pips,
                "annualized_turn_bps": ann_rate_impact_bps,
                "description": t.description,
            })
        return pd.DataFrame(records)

