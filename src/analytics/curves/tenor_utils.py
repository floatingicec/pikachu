# -*- coding: utf-8 -*-
"""Canonical Tenor Parsing, Chronological Sorting & Proportional Time-Axis Helpers.

Ensures curve charts across Rates, Liquidity, and Pre-Trade Analytics plot tenors
at their true proportional time in years (e.g., 1Y -> 2Y is 1.0Y apart, 3Y -> 5Y
is 2.0Y apart, 10Y -> 30Y is 20.0Y apart) and sort chronologically (2Y < 10Y)
rather than lexicographically ("10Y" < "2Y").
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

__all__ = [
    "_tenor_sort_key",
    "_tenor_to_years",
    "tenor_to_years",
    "tenor_sort_key",
    "is_spread_tenor",
    "build_numeric_tenor_axis",
    "apply_numeric_tenor_xaxis",
]

_UNIT_TO_YEARS: Dict[str, float] = {
    "D": 1.0 / 365.0,
    "DAY": 1.0 / 365.0,
    "DAYS": 1.0 / 365.0,
    "W": 7.0 / 365.0,
    "WK": 7.0 / 365.0,
    "WKS": 7.0 / 365.0,
    "WEEKS": 7.0 / 365.0,
    "M": 1.0 / 12.0,
    "MO": 1.0 / 12.0,
    "MTH": 1.0 / 12.0,
    "MONTHS": 1.0 / 12.0,
    "Y": 1.0,
    "YR": 1.0,
    "YRS": 1.0,
    "YEARS": 1.0,
}

# Spread labels like "2Y10Y", "5Y30Y", "2s10s", "2s5s10s", "2Y-10Y"
_SPREAD_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:S|Y)\s*[-]?\s*(\d+(?:\.\d+)?)\s*(?:S|Y)(?:\s*[-]?\s*(\d+(?:\.\d+)?)\s*(?:S|Y))?$")
# Forward quarter / FRA segments like "0x3M", "3x6M", "6x9M", "9x12M"
_FRA_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*X\s*(\d+(?:\.\d+)?)\s*([DWMY])?$")
# Forward swap/slice labels like "1m1m", "3m3m", "6m6m", "1y1y", "2y1y", "3y2y", "5y5y"
_FWD_SLICE_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*([DWMY])\s*(\d+(?:\.\d+)?)\s*([DWMY])$")
# Standard outright tenor like "1M", "3M", "1.5Y", "10Y", "30Y"
_OUTRIGHT_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*([A-Z]+)$")


def is_spread_tenor(tenor: str) -> bool:
    """Return True for curve spread / butterfly identifiers such as ``2Y10Y``, ``5Y30Y``, ``2s10s``."""
    t = str(tenor or "").strip().upper()
    if t in {"2Y10Y", "5Y30Y", "2Y5Y", "5Y10Y", "10Y30Y", "2Y30Y"}:
        return True
    if "S" in t and re.match(r"^\d+S\d+S(\d+S)?$", t):
        return True
    m = _FWD_SLICE_RE.match(t)
    if m:
        # Distinguish "2Y10Y" (curve spread: 2Y vs 10Y) from forward slice ("1y1y", "2y1y", "3y2y", "5y5y")
        # Curve spreads in RatesRVScanner are specifically 2Y10Y, 5Y30Y (both Y and leg2 > leg1 with leg2 >= 10)
        v1, u1, v2, u2 = float(m.group(1)), m.group(2), float(m.group(3)), m.group(4)
        if u1 == "Y" and u2 == "Y" and v2 >= 10.0 and v2 > v1 and t == t.upper():
            return True
    return False


def _tenor_to_years(tenor: str) -> float:
    """Convert outright tenor, forward slice, or FRA label to proportional time in years."""
    raw = str(tenor or "").strip()
    t = raw.upper()
    if not t:
        return 999.0
    if t in {"O/N", "ON", "O/NIGHT", "OVERNIGHT"}:
        return 1.0 / 365.0
    if t in {"T/N", "TN"}:
        return 2.0 / 365.0
    if t in {"S/N", "SN"}:
        return 3.0 / 365.0
    if t in {"SW", "1W"}:
        return 7.0 / 365.0

    # FRA / quarterly forward segment: e.g. "0x3M" -> midpoint 1.5M (0.125Y), "3x6M" -> 4.5M (0.375Y)
    m_fra = _FRA_RE.match(t)
    if m_fra:
        s_val = float(m_fra.group(1))
        e_val = float(m_fra.group(2))
        unit = m_fra.group(3) or "M"
        scale = _UNIT_TO_YEARS.get(unit, 1.0 / 12.0)
        return 0.5 * (s_val + e_val) * scale

    # Forward swap slice: e.g. "1m1m" -> 1.5M (0.125Y), "1y1y" -> 1.5Y, "3y2y" -> 4.0Y, "5y5y" -> 7.5Y
    # (Skip curve spreads like "2Y10Y", "5Y30Y" which are handled via tenor_sort_key)
    m_fwd = _FWD_SLICE_RE.match(t)
    if m_fwd and not is_spread_tenor(raw):
        v1, u1, v2, u2 = float(m_fwd.group(1)), m_fwd.group(2), float(m_fwd.group(3)), m_fwd.group(4)
        start_y = v1 * _UNIT_TO_YEARS.get(u1, 1.0)
        len_y = v2 * _UNIT_TO_YEARS.get(u2, 1.0)
        return start_y + 0.5 * len_y

    # Standard outright pillar: e.g. "3M", "6M", "2Y", "10Y", "30Y"
    m_out = _OUTRIGHT_RE.match(t)
    if m_out:
        val = float(m_out.group(1))
        unit = m_out.group(2)
        if unit in _UNIT_TO_YEARS:
            return val * _UNIT_TO_YEARS[unit]

    try:
        return float(t)
    except ValueError:
        return 999.0


def tenor_to_years(tenor: str) -> float:
    """Public alias for ``_tenor_to_years``."""
    return _tenor_to_years(tenor)


def _tenor_sort_key(tenor: str) -> float:
    """Chronological sort key placing outright tenors strictly by years (2Y < 10Y)
    and curve spreads (2Y10Y, 5Y30Y) cleanly after outrights."""
    raw = str(tenor or "").strip()
    t = raw.upper()
    if is_spread_tenor(raw):
        m = _SPREAD_RE.match(t)
        if m:
            leg1 = float(m.group(1))
            leg2 = float(m.group(2))
            return 1000.0 + leg1 * 100.0 + leg2
        return 1999.0
    return _tenor_to_years(raw)


def tenor_sort_key(tenor: str) -> float:
    """Public alias for ``_tenor_sort_key``."""
    return _tenor_sort_key(tenor)


def build_numeric_tenor_axis(
    labels: Sequence[str],
    *,
    min_tick_gap_frac: float = 0.032,
) -> Tuple[List[float], List[float], List[str]]:
    """Map tenor labels to true proportional numeric years plus readable, non-overlapping tick labels.

    All plotted points keep their exact proportional year coordinate ``x_coords``.
    When short-end tenors (e.g. ``1M, 3M, 6M``) sit densely inside a ``30Y`` span,
    only micro-overlapping tick labels are suppressed while preserving ``1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 20Y, 30Y``
    and keeping full tenor labels in hover tooltips.
    """
    lbls = [str(x) for x in labels]
    if not lbls:
        return [], [], []

    # Separate outright/forward numeric tenors from any trailing curve spreads (e.g. 2Y10Y, 5Y30Y)
    raw_xs: List[Optional[float]] = []
    max_outright = 0.0
    for lbl in lbls:
        if is_spread_tenor(lbl):
            raw_xs.append(None)
        else:
            yr = _tenor_to_years(lbl)
            if yr < 900.0 and math.isfinite(yr):
                raw_xs.append(yr)
                if yr > max_outright:
                    max_outright = yr
            else:
                raw_xs.append(None)

    # Assign trailing positions cleanly after outright curve for any spread labels
    spread_step = max(2.0, round(max_outright * 0.12, 1)) if max_outright > 0 else 1.0
    spread_cursor = max_outright + spread_step
    x_coords: List[float] = []
    for x in raw_xs:
        if x is None:
            x_coords.append(round(spread_cursor, 4))
            spread_cursor += spread_step
        else:
            x_coords.append(round(float(x), 6))

    # Build deduplicated, collision-avoided tickvals/ticktext
    span = max(x_coords) - min(x_coords) if len(x_coords) > 1 else 1.0
    min_gap = max(0.0, float(min_tick_gap_frac) * span)

    # Deduplicate same-x points and preserve chronological order
    pairs = sorted(set(zip(x_coords, lbls)), key=lambda p: p[0])
    tickvals: List[float] = []
    ticktext: List[str] = []
    for xv, txt in pairs:
        if not tickvals:
            tickvals.append(xv)
            ticktext.append(txt)
            continue
        if (xv - tickvals[-1]) >= min_gap:
            tickvals.append(xv)
            ticktext.append(txt)
        else:
            # Prefer integer-year milestones (1Y, 2Y, 3Y, 5Y, 10Y) over sub-year ticks when colliding
            if txt.upper().endswith("Y") and not ticktext[-1].upper().endswith("Y"):
                tickvals[-1] = xv
                ticktext[-1] = txt

    # Always ensure the furthest tenor tick is shown
    if pairs and pairs[-1][0] != tickvals[-1]:
        tickvals.append(pairs[-1][0])
        ticktext.append(pairs[-1][1])

    return x_coords, tickvals, ticktext


def apply_numeric_tenor_xaxis(
    fig,
    labels: Sequence[str],
    *,
    title: str = "Maturity (Years)",
    row: Optional[int] = None,
    col: Optional[int] = None,
    tickangle: int = 0,
    min_tick_gap_frac: float = 0.032,
) -> List[float]:
    """Configure a Plotly figure's x-axis to proportional numeric years with tenor tick labels."""
    x_coords, tickvals, ticktext = build_numeric_tenor_axis(labels, min_tick_gap_frac=min_tick_gap_frac)
    xaxis_cfg = dict(
        title=title,
        type="linear",
        tickmode="array",
        tickvals=tickvals,
        ticktext=ticktext,
        tickangle=tickangle,
    )
    if row is not None and col is not None:
        fig.update_xaxes(row=row, col=col, **xaxis_cfg)
    else:
        fig.update_xaxes(**xaxis_cfg)
    return x_coords
