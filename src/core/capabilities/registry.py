# -*- coding: utf-8 -*-
"""
registry.py — Unified Capability Registry for Pikachu Quant Engines.

Provides lazy-loaded, Pydantic-validated, DAO-first capability descriptors
for 2-step dynamic discovery and orchestration (`discover_capabilities` /
`invoke_capability`) across Copilot and MCP.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple, Union

import pandas as pd
from pydantic import ValidationError

from src.core.tool_schema import json_schema_to_pydantic

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CapabilitySpec:
    """Immutable descriptor for a single orchestratable project engine."""

    capability_id: str
    domain: str
    title: str
    description: str
    parameters: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], str]
    read_only: bool = True
    tags: Tuple[str, ...] = ()

    def to_metadata(self) -> Dict[str, Any]:
        """Serialize JSON-safe capability metadata (excluding handler)."""
        return {
            "capability_id": self.capability_id,
            "domain": self.domain,
            "title": self.title,
            "description": self.description,
            "parameters": dict(self.parameters),
            "read_only": self.read_only,
            "tags": list(self.tags),
        }


def format_df_markdown(df: Any, title: str = "", max_rows: int = 20) -> str:
    """Format a DataFrame as compact markdown or return DataStatus.UNAVAILABLE."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        prefix = f"{title}: " if title else ""
        return f"DataStatus.UNAVAILABLE: {prefix}no rows returned."
    view = df.head(max_rows)
    header = f"**{title}** ({len(df)} rows, showing {len(view)})\n" if title else ""
    try:
        table = view.to_markdown(index=not isinstance(view.index, pd.RangeIndex))
    except Exception:
        table = view.to_string()
    return f"{header}{table}"


def format_kv_markdown(title: str, data: Dict[str, Any]) -> str:
    """Format a flat dictionary of analytical metrics as readable markdown."""
    lines = [f"**{title}**"]
    for key, val in data.items():
        if isinstance(val, float):
            rendered = f"{val:,.6g}"
        elif isinstance(val, (list, tuple)) and len(val) > 8:
            rendered = f"[{len(val)} items]"
        else:
            rendered = str(val)
        lines.append(f"- **{key}**: {rendered}")
    return "\n".join(lines)


def parse_csv_or_list(val: Any) -> List[str]:
    """Parse a comma-separated string or iterable into a clean list of strings."""
    if val is None:
        return []
    if isinstance(val, str):
        return [item.strip() for item in val.split(",") if item.strip()]
    if isinstance(val, Iterable):
        return [str(item).strip() for item in val if str(item).strip()]
    return [str(val).strip()] if str(val).strip() else []


def extract_close_series(df: Any, symbol: str) -> pd.Series:
    """Extract a numeric close_price Series from MultiIndex or single-level DAO frames."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        raise ValueError(f"No historical frame available for {symbol}")
    sym_upper = str(symbol).strip().upper()
    if isinstance(df.columns, pd.MultiIndex):
        for col in df.columns:
            lvl0 = str(col[0]).strip().upper()
            lvl1 = str(col[1]).strip().lower() if len(col) > 1 else ""
            if (lvl0 == sym_upper or lvl0.startswith(sym_upper)) and ("close" in lvl1 or lvl1 == ""):
                ser = pd.to_numeric(df[col], errors="coerce").dropna()
                if not ser.empty:
                    ser.name = sym_upper
                    return ser
        for col in df.columns:
            lvl0 = str(col[0]).strip().upper()
            if lvl0 == sym_upper or lvl0.startswith(sym_upper):
                ser = pd.to_numeric(df[col], errors="coerce").dropna()
                if not ser.empty:
                    ser.name = sym_upper
                    return ser
    else:
        for candidate in (symbol, sym_upper, "close_price", "close", "Close", "PX_LAST"):
            if candidate in df.columns:
                ser = pd.to_numeric(df[candidate], errors="coerce").dropna()
                if not ser.empty:
                    ser.name = sym_upper
                    return ser
        if len(df.columns) == 1:
            ser = pd.to_numeric(df.iloc[:, 0], errors="coerce").dropna()
            if not ser.empty:
                ser.name = sym_upper
                return ser
    raise ValueError(f"Could not extract close_price series for {symbol}")


def _score_spec(spec: CapabilitySpec, query_tokens: List[str]) -> int:
    if not query_tokens:
        return 1
    cid = spec.capability_id.lower()
    title = spec.title.lower()
    desc = spec.description.lower()
    domain = spec.domain.lower()
    tags = " ".join(t.lower() for t in spec.tags)
    score = 0
    for tok in query_tokens:
        if tok == cid or tok == domain:
            score += 8
        elif tok in cid:
            score += 6
        if tok in title:
            score += 5
        if tok in tags:
            score += 4
        if tok in desc:
            score += 2
    return score


def _coerce_params(raw_params: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if raw_params is None or raw_params == "":
        return {}, None
    if isinstance(raw_params, str):
        try:
            parsed = json.loads(raw_params)
        except json.JSONDecodeError as exc:
            return None, f"Invalid parameters JSON string: {exc}"
        if not isinstance(parsed, dict):
            return None, "Invalid parameters: JSON string must decode to an object."
        return parsed, None
    if isinstance(raw_params, dict):
        return dict(raw_params), None
    return None, f"Invalid parameters: expected object or JSON string, got {type(raw_params).__name__}."


class CapabilityRegistry:
    """Thread-safe registry for discovering and invoking quant engine capabilities."""

    def __init__(self) -> None:
        self._specs: Dict[str, CapabilitySpec] = {}

    def register(self, spec: CapabilitySpec) -> None:
        if spec.capability_id in self._specs:
            raise ValueError(f"Duplicate capability_id: {spec.capability_id}")
        self._specs[spec.capability_id] = spec

    def get(self, capability_id: str) -> Optional[CapabilitySpec]:
        return self._specs.get(str(capability_id or "").strip())

    def list_all(self, *, read_only_only: bool = False) -> List[CapabilitySpec]:
        specs = sorted(self._specs.values(), key=lambda s: s.capability_id)
        if read_only_only:
            return [s for s in specs if s.read_only]
        return specs

    def domains(self) -> List[str]:
        return sorted({s.domain for s in self._specs.values()})

    def search(
        self,
        query: str = "",
        domain: Optional[str] = None,
        limit: int = 12,
        read_only_only: bool = True,
    ) -> List[CapabilitySpec]:
        clean_domain = str(domain or "").strip().lower()
        tokens = [t for t in str(query or "").lower().replace("_", " ").replace(".", " ").split() if t]
        candidates = self.list_all(read_only_only=read_only_only)
        if clean_domain:
            candidates = [s for s in candidates if s.domain.lower() == clean_domain]
        scored: List[Tuple[int, str, CapabilitySpec]] = []
        for spec in candidates:
            sc = _score_spec(spec, tokens)
            if sc > 0:
                scored.append((sc, spec.capability_id, spec))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [item[2] for item in scored[: max(1, int(limit))]]

    def format_discovery_markdown(
        self,
        query: str = "",
        domain: Optional[str] = None,
        limit: int = 12,
        read_only_only: bool = True,
    ) -> str:
        hits = self.search(query=query, domain=domain, limit=limit, read_only_only=read_only_only)
        if not hits:
            avail = ", ".join(self.domains())
            return (
                f"No matching capabilities found for query='{query}' domain='{domain or ''}'. "
                f"Available domains: {avail}."
            )
        lines = [
            f"**Matched Capabilities ({len(hits)} of {len(self._specs)} total):**",
            f"Domains: {', '.join(self.domains())}",
            "",
        ]
        for spec in hits:
            props = spec.parameters.get("properties", {})
            req = set(spec.parameters.get("required", []) or [])
            arg_bits = [f"{k}{'*' if k in req else ''}" for k in props]
            lines.append(f"- `{spec.capability_id}` [{spec.domain}] — **{spec.title}**: {spec.description}")
            lines.append(f"  params: {', '.join(arg_bits) if arg_bits else '(none)'}")
        lines.append("\nInvoke with `invoke_capability(capability_id=..., params={...})`. (* = required)")
        return "\n".join(lines)

    def invoke(
        self,
        capability_id: str,
        params: Optional[Union[Dict[str, Any], str]] = None,
        *,
        read_only_only: bool = True,
    ) -> str:
        cid = str(capability_id or "").strip()
        spec = self._specs.get(cid)
        if spec is None:
            suggestions = [s.capability_id for s in self.search(cid, limit=4, read_only_only=read_only_only)]
            hint = f" Closest matches: {', '.join(suggestions)}." if suggestions else ""
            return (
                f"DataStatus.UNAVAILABLE: Unknown capability '{cid}'.{hint} "
                "Call discover_capabilities to list valid capability IDs."
            )
        if read_only_only and not spec.read_only:
            return f"DataStatus.UNAVAILABLE: Capability '{cid}' is not read-only."

        raw_dict, err = _coerce_params(params)
        if err is not None:
            return err

        safe_name = cid.replace(".", "_")
        model_cls = json_schema_to_pydantic(safe_name, spec.parameters)
        try:
            validated = model_cls.model_validate(raw_dict)
        except ValidationError as exc:
            return f"Invalid parameters for '{cid}': {exc}"

        cleaned = {k: v for k, v in validated.model_dump().items() if v is not None}
        try:
            return str(spec.handler(cleaned))
        except Exception as exc:
            logger.warning("Capability '%s' failed: %s", cid, exc)
            return f"DataStatus.UNAVAILABLE: {cid} failed — {exc}"


__all__ = [
    "CapabilityRegistry",
    "CapabilitySpec",
    "extract_close_series",
    "format_df_markdown",
    "format_kv_markdown",
    "parse_csv_or_list",
]
