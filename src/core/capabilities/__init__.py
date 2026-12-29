# -*- coding: utf-8 -*-
"""Unified Capability Registry package for dynamic Copilot & MCP orchestration."""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional, Union

from src.core.capabilities.fx_vol import register_fx_vol_capabilities
from src.core.capabilities.rates_macro import register_rates_macro_capabilities
from src.core.capabilities.registry import CapabilityRegistry, CapabilitySpec
from src.core.capabilities.risk_portfolio_signals import (
    register_risk_portfolio_signals_capabilities,
)

_LOCK = threading.Lock()
_SINGLETON: Optional[CapabilityRegistry] = None


def _build_default_registry() -> CapabilityRegistry:
    reg = CapabilityRegistry()
    register_fx_vol_capabilities(reg)
    register_rates_macro_capabilities(reg)
    register_risk_portfolio_signals_capabilities(reg)
    return reg


def get_capability_registry() -> CapabilityRegistry:
    """Return the thread-safe singleton CapabilityRegistry with all 32 DAO-first engines."""
    global _SINGLETON
    if _SINGLETON is None:
        with _LOCK:
            if _SINGLETON is None:
                _SINGLETON = _build_default_registry()
    return _SINGLETON


def discover_capabilities(
    query: str = "",
    domain: Optional[str] = None,
    limit: int = 12,
    read_only_only: bool = True,
) -> str:
    """Discover registered quantitative capabilities matching a query or domain."""
    return get_capability_registry().format_discovery_markdown(
        query=query,
        domain=domain,
        limit=limit,
        read_only_only=read_only_only,
    )


def invoke_capability(
    capability_id: str,
    params: Optional[Union[Dict[str, Any], str]] = None,
    read_only_only: bool = True,
) -> str:
    """Validate parameters and invoke a registered quantitative capability."""
    return get_capability_registry().invoke(
        capability_id=capability_id,
        params=params,
        read_only_only=read_only_only,
    )


__all__ = [
    "CapabilityRegistry",
    "CapabilitySpec",
    "discover_capabilities",
    "get_capability_registry",
    "invoke_capability",
]
