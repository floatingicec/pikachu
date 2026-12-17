# -*- coding: utf-8 -*-
"""Local & market-intelligence ingestion collectors for Institutional RAG."""
from __future__ import annotations

from src.rag.ingestion.collectors.bloomberg_commentary import BloombergCommentaryCollector
from src.rag.ingestion.collectors.google_trends_collector import (
    DEFAULT_MACRO_BASKETS,
    GoogleTrendsCollector,
)

__all__ = [
    "BloombergCommentaryCollector",
    "GoogleTrendsCollector",
    "DEFAULT_MACRO_BASKETS",
]
