"""Shared Dash components for global banner and widget-level data quality alerts."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from dash import html

if TYPE_CHECKING:
    from src.data.access.types import DataResult


def collect_text(node: Any) -> str:
    """Recursively extract plain text from nested Dash components, dicts, or lists."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, (int, float, bool)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return " ".join(collect_text(child) for child in node)
    if isinstance(node, dict):
        props = node.get("props", {})
        children = props.get("children", node.get("children"))
        return collect_text(children)
    if hasattr(node, "children"):
        return collect_text(getattr(node, "children"))
    return str(node)


def render_quality_alerts(result: DataResult[Any]) -> tuple[html.Div | None, html.Div | None]:
    """Render (global_banner, widget_alert) for a DataResult.

    Returns (None, None) when the result is fully VALID without warnings.
    """
    from src.data.access.types import DataStatus

    if result.status is DataStatus.VALID and not result.warnings:
        return None, None

    status_str = result.status.value if hasattr(result.status, "value") else str(result.status)
    severity_class = "alert-danger" if result.status in (DataStatus.INVALID, DataStatus.UNAVAILABLE) else "alert-warning"

    warning_msgs = [w.message for w in result.warnings]
    message_text = "; ".join(warning_msgs) if warning_msgs else f"Data status is {status_str}"

    global_banner = html.Div(
        children=[
            html.Strong(f"[{status_str}] Data Quality Warning: "),
            html.Span(message_text),
            html.Span(f" (Coverage: {result.coverage * 100:.1f}%)" if result.coverage < 1.0 else ""),
        ],
        className=f"global-data-alert {severity_class}",
        style={"padding": "10px", "marginBottom": "15px", "borderRadius": "4px"},
    )

    source_text = f"Source: {result.source or 'Unknown'}"
    as_of_text = f" As-of: {result.as_of}" if result.as_of else ""
    freshness_text = f" Freshness: {result.freshness_seconds}s" if result.freshness_seconds is not None else ""

    widget_alert = html.Div(
        children=[
            html.Small(f"{source_text}{as_of_text}{freshness_text} - {message_text}"),
        ],
        className=f"widget-data-alert {severity_class}",
        style={"fontSize": "0.85em", "marginTop": "5px"},
    )

    return global_banner, widget_alert


__all__ = ["collect_text", "render_quality_alerts"]