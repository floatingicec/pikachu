# -*- coding: utf-8 -*-
"""Reusable compact parameter-label + mouseover tooltip helpers for Dash UIs."""

from __future__ import annotations

from typing import Any

from dash import html
import dash_bootstrap_components as dbc


def param_label(
    text: str,
    hint: str,
    tip_id: str,
    *,
    bold: bool = False,
    block: bool = False,
    extra_class: str = "",
) -> html.Span:
    """Render a form label with an inline `?` hint badge and Bootstrap hover tooltip."""
    lbl_cls = " ".join(
        part
        for part in (
            "small mb-0 pika-hint-label",
            "fw-bold" if bold else "",
            "d-inline-flex align-items-center gap-1",
            extra_class,
        )
        if part
    )
    wrapper_cls = "d-block" if block else "d-inline-block"
    return html.Span(
        [
            html.Label(
                [
                    html.Span(text),
                    html.Span("?", className="pika-hint-badge", tabIndex=0),
                ],
                id=tip_id,
                className=lbl_cls,
            ),
            dbc.Tooltip(
                hint,
                target=tip_id,
                placement="top",
                delay={"show": 120, "hide": 40},
                class_name="pika-param-tooltip",
            ),
        ],
        className=wrapper_cls,
    )


def with_tooltip(
    component: Any,
    hint: str,
    target_id: str,
    *,
    placement: str = "top",
) -> html.Span:
    """Attach a styled hover tooltip to an existing Dash component by its `target_id`."""
    return html.Span(
        [
            component,
            dbc.Tooltip(
                hint,
                target=target_id,
                placement=placement,
                delay={"show": 120, "hide": 40},
                class_name="pika-param-tooltip",
            ),
        ],
        className="d-inline-block",
    )
