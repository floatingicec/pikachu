"""Reusable enterprise UI banner for live freshness, SLA health, and lineage."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

import dash_bootstrap_components as dbc
from dash import html

from src.data.access.types import DataResult, DataStatus


def render_freshness_badge(
    dataset_id: str,
    result: Optional[DataResult] = None,
    refresh_button_id: str = "refresh-btn",
) -> dbc.Card:
    """Render high-density enterprise freshness, SLA, and lineage banner."""
    is_valid = result is not None and result.status == DataStatus.VALID
    is_degraded = result is not None and result.status == DataStatus.DEGRADED

    if result and result.as_of:
        if isinstance(result.as_of, (datetime, date)):
            as_of_str = result.as_of.strftime("%Y-%m-%d")
        else:
            as_of_str = str(result.as_of)[:10]
    else:
        as_of_str = "Unknown"

    if result and result.ingested_at:
        if isinstance(result.ingested_at, datetime):
            dt_val = result.ingested_at
            if dt_val.tzinfo is not None:
                from datetime import timezone as _tz
                dt_val = dt_val.astimezone(_tz.utc)
            ingested_str = dt_val.strftime("%Y-%m-%d %H:%M UTC")
        elif isinstance(result.ingested_at, date):
            ingested_str = result.ingested_at.strftime("%Y-%m-%d")
        else:
            ingested_str = str(result.ingested_at)
    else:
        ingested_str = "N/A"

    provider_str = result.source if (result and result.source) else "Governed Store"

    if is_valid:
        pill = html.Span("🟢 LIVE / FRESH", className="badge bg-success me-2 px-2 py-1")
        border_class = "border-success-subtle"
    elif is_degraded:
        pill = html.Span("⚠️ LKG CACHED", className="badge bg-warning text-dark me-2 px-2 py-1")
        border_class = "border-warning-subtle"
    else:
        pill = html.Span("🔴 STALE / DELAYED", className="badge bg-danger me-2 px-2 py-1")
        border_class = "border-danger-subtle"

    popover_id = f"lineage-popover-{dataset_id.replace('.', '-')}"
    target_id = f"lineage-target-{dataset_id.replace('.', '-')}"

    sla_health = getattr(result, "sla_status", "N/A") if result is not None else "N/A"
    raw_status = getattr(result, "status", "N/A") if result is not None else "N/A"
    quality_status_str = raw_status.value if hasattr(raw_status, "value") else str(raw_status)

    return dbc.Card(
        [
            dbc.CardBody(
                [
                    dbc.Row(
                        [
                            dbc.Col(
                                [
                                    html.Div(
                                        [
                                            pill,
                                            html.Span(f"As-Of: {as_of_str}", className="fw-bold me-3 text-white"),
                                            html.Small(f"Provider: {provider_str}", className="text-muted me-3"),
                                            html.A(
                                                "ℹ️ Lineage",
                                                id=target_id,
                                                href="#",
                                                className="small text-info text-decoration-none me-3",
                                            ),
                                            dbc.Popover(
                                                [
                                                    dbc.PopoverHeader("Data Provenance & SLA Lineage"),
                                                    dbc.PopoverBody(
                                                        [
                                                            html.P(
                                                                [html.Strong("Dataset ID: "), dataset_id],
                                                                className="mb-1 small",
                                                            ),
                                                            html.P(
                                                                [html.Strong("Observation Date: "), as_of_str],
                                                                className="mb-1 small",
                                                            ),
                                                            html.P(
                                                                [html.Strong("Ingested At: "), ingested_str],
                                                                className="mb-1 small",
                                                            ),
                                                            html.P(
                                                                [html.Strong("SLA Health: "), sla_health],
                                                                className="mb-1 small",
                                                            ),
                                                            html.P(
                                                                [html.Strong("Quality Status: "), quality_status_str],
                                                                className="mb-0 small text-muted",
                                                            ),
                                                        ]
                                                    ),
                                                ],
                                                id=popover_id,
                                                target=target_id,
                                                trigger="hover",
                                                placement="bottom",
                                            ),
                                        ],
                                        className="d-flex align-items-center",
                                    ),
                                ],
                                md=8,
                            ),
                            dbc.Col(
                                [
                                    dbc.Button(
                                        "🔄 Force Ingestion Sync",
                                        id=refresh_button_id,
                                        color="outline-primary",
                                        size="sm",
                                        className="float-end shadow-sm",
                                    ),
                                ],
                                md=4,
                            ),
                        ],
                        className="align-items-center",
                    ),
                ],
                className="py-2 px-3",
            ),
        ],
        className=f"bg-black {border_class} mb-3 shadow-sm",
    )


__all__ = ["render_freshness_badge"]
