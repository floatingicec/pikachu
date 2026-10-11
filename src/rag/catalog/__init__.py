"""Institutional Data Catalog module for Pikachu RAG."""
from .institutional_catalog import (
    INSTITUTIONAL_DATA_CATALOG,
    get_catalog_entries,
    get_categories_summary,
    match_sources_for_query,
)

__all__ = [
    "INSTITUTIONAL_DATA_CATALOG",
    "get_catalog_entries",
    "get_categories_summary",
    "match_sources_for_query",
]
