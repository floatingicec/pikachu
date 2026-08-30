"""Synthesis module for sidecar storage, rolling macro themes, and dynamic topical digests."""
from .sidecar_store import SidecarStore
from .macro_themes import MacroThemesAggregator, MacroThemeDigest
from .topical_digest import TopicalDigestAggregator

__all__ = [
    "SidecarStore",
    "MacroThemesAggregator",
    "MacroThemeDigest",
    "TopicalDigestAggregator",
]
