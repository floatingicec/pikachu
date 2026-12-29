"""Shared UI chrome for Rates Desk pages: provenance bar & Trade Idea Funnel staging."""

from __future__ import annotations

from datetime import date, datetime
import logging
import math
from typing import Any, Iterable, Optional, Sequence

import dash_bootstrap_components as dbc
from dash import dcc, html
import pandas as pd

from src.analytics.engines.trade_idea_funnel_engine import CANDIDATE_COLUMNS
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

_LIVE_TOKENS = {"VALID", "LIVE", "FRESH", "OK"}
_DEGRADED_TOKENS = {"DEGRADED", "LKG", "STALE", "PARTIAL", "CACHED"}


def _normalize_provenance_status(status: Any) -> tuple[str, str, str]:
    """Map DataStatus or raw string into (pill_label, badge_class, border_class)."""
    raw = status.value if hasattr(status, "value") else status
    token = str(raw or "").strip().upper()
    if token in _LIVE_TOKENS:
        return "🟢 LIVE / FRESH", "badge bg-success me-2 px-2 py-1", "border-success-subtle"
    if token in _DEGRADED_TOKENS:
        return "⚠️ DEGRADED / LKG", "badge bg-warning text-dark me-2 px-2 py-1", "border-warning-subtle"
    return "🔴 UNAVAILABLE", "badge bg-danger me-2 px-2 py-1", "border-danger-subtle"


def _format_as_of_date(as_of_date: Any) -> str:
    """Format an as-of date value cleanly without raising on None/strings."""
    if not as_of_date:
        return "Unknown"
    if isinstance(as_of_date, (datetime, date)):
        return as_of_date.strftime("%Y-%m-%d")
    return str(as_of_date)[:10]


def _build_missing_feeds_alert(missing_feeds: Optional[Sequence[str] | Iterable[str]]) -> Optional[dbc.Alert]:
    """Return an explicit warning alert when any upstream feeds/tickers are missing."""
    items = [str(x).strip() for x in (missing_feeds or []) if str(x).strip()]
    if not items:
        return None
    return dbc.Alert(
        [
            html.Strong("Missing / Unavailable Feeds: "),
            html.Span(", ".join(items)),
        ],
        color="warning",
        className="mt-2 mb-0 py-1 px-2 small",
    )


def render_rates_provenance_bar(
    status: Any,
    as_of_date: Any,
    source: str,
    snapshot_id: Optional[str] = None,
    missing_feeds: Optional[Sequence[str] | Iterable[str]] = None,
) -> html.Div:
    """Render standardized provenance banner matching freshness_badge conventions."""
    pill_label, pill_cls, border_cls = _normalize_provenance_status(status)
    as_of_str = _format_as_of_date(as_of_date)
    src_str = str(source or "Governed DAO").strip()

    row_items = [
        html.Span(pill_label, className=pill_cls),
        html.Span(f"As-Of: {as_of_str}", className="fw-semibold me-3 text-light small"),
        html.Small(f"Source: {src_str}", className="text-muted me-3"),
    ]
    if snapshot_id:
        row_items.append(html.Small(f"Snapshot: {snapshot_id}", className="text-info me-3 font-monospace"))

    body_children: list[Any] = [html.Div(row_items, className="d-flex flex-wrap align-items-center")]
    missing_alert = _build_missing_feeds_alert(missing_feeds)
    if missing_alert is not None:
        body_children.append(missing_alert)

    card = dbc.Card(
        dbc.CardBody(body_children, className="py-2 px-3"),
        className=f"bg-black {border_cls} mb-3 shadow-sm",
    )
    return html.Div([card], className="rates-provenance-bar")


def _safe_finite(value: Any) -> Optional[float]:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _priority_from_zscore(z_score: Any) -> str:
    z = _safe_finite(z_score)
    if z is None:
        return "Medium"
    if abs(z) >= 2.0:
        return "High"
    if abs(z) >= 1.0:
        return "Medium"
    return "Low"


def _format_trade_evidence(dv01: Any, carry_roll_bps: Any, z_score: Any, rationale: str) -> str:
    tokens: list[str] = []
    z = _safe_finite(z_score)
    if z is not None:
        tokens.append(f"z={z:+.2f}")
    carry = _safe_finite(carry_roll_bps)
    if carry is not None:
        tokens.append(f"carry={carry:+.1f}bps")
    dv = _safe_finite(dv01)
    if dv is not None:
        tokens.append(f"dv01={dv:.2f}")
    note = str(rationale or "").strip()
    if note:
        tokens.append(note)
    return " | ".join(tokens) if tokens else "Staged from Rates Desk"


def stage_rates_trade_idea(
    structure: str,
    legs: Any,
    dv01: Any,
    carry_roll_bps: Any,
    z_score: Any,
    source_page: str,
    currency: str = "",
    rationale: str = "",
) -> dbc.Alert:
    """Persist a single rates trade idea via save_candidates() and return a status alert."""
    ccy = str(currency or "").strip().upper()
    struct = str(structure or "Rates Structure").strip()
    candidate = f"{ccy} {struct}".strip() if ccy else struct
    expr = " / ".join(str(x) for x in legs) if isinstance(legs, (list, tuple)) else str(legs or struct)
    row = {
        "Candidate": candidate,
        "Asset Class": "Rates",
        "Source": str(source_page or "/rates").strip(),
        "Expression": expr,
        "Priority": _priority_from_zscore(z_score),
        "Evidence": _format_trade_evidence(dv01, carry_roll_bps, z_score, rationale),
    }
    df = pd.DataFrame([row], columns=list(CANDIDATE_COLUMNS))
    try:
        from src.core.trade_ideas_db import save_candidates

        save_candidates(df)
    except Exception as exc:
        logger.warning("Failed to stage rates trade idea '%s': %s", candidate, exc)
        return dbc.Alert(
            f"Failed to stage '{candidate}' to Trade Idea Funnel: {exc}",
            color="danger",
            dismissable=True,
            className="mb-0 mt-2",
        )
    return dbc.Alert(
        [
            html.Strong(f"Staged '{candidate}' "),
            html.Span("to Trade Idea Funnel. "),
            dcc.Link("Open Trade Idea Funnel →", href="/trade-idea-funnel", className="alert-link fw-semibold"),
        ],
        color="success",
        dismissable=True,
        className="mb-0 mt-2",
    )


__all__ = ["DataStatus", "render_rates_provenance_bar", "stage_rates_trade_idea"]
