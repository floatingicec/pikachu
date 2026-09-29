"""Universal institutional DataCutBadge component for freshness and provenance certification (Gate G2)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import dash_mantine_components as dmc
from dash_iconify import DashIconify
from src.data.sync_freshness import get_latest_market_date


def render_data_cut_badge(
    as_of: str | date | datetime | None = None,
    source: str | None = None,
    cut: str | None = "NY Close",
    status: str = "LIVE",
    size: str = "sm",
) -> dmc.Group:
    """Render a standardized institutional timestamp and pricing cut badge."""
    if as_of is None:
        effective_date = get_latest_market_date().isoformat()
    elif isinstance(as_of, (date, datetime)):
        effective_date = as_of.strftime("%Y-%m-%d")
    else:
        effective_date = str(as_of)[:10]

    elements = [
        dmc.Badge(
            f"📅 As of: {effective_date}",
            c="indigo",
            variant="filled",
            size=size,
            leftSection=DashIconify(icon="akar-icons:calendar", width=12),
        )
    ]
    if cut:
        elements.append(
            dmc.Badge(
                f"Cut: {cut}",
                c="gray",
                variant="outline",
                size="xs" if size == "sm" else size,
            )
        )
    if source:
        elements.append(
            dmc.Badge(
                f"Src: {source}",
                c="teal",
                variant="outline",
                size="xs" if size == "sm" else size,
            )
        )
    return dmc.Group(elements, gap="xs", align="center", id="institutional-datacut-badge")


__all__ = ["render_data_cut_badge"]
