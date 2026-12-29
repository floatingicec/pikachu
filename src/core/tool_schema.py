# -*- coding: utf-8 -*-
"""Shared JSON-Schema -> Pydantic v2 input model builder for LangChain tools."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, create_model

JSON_SCHEMA_TYPE_MAP: Dict[str, Any] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "object": Dict[str, Any],
    "array": List[Any],
}


def json_schema_to_pydantic(
    tool_name: str,
    parameters: Optional[Dict[str, Any]],
) -> type[BaseModel]:
    """Build a strict Pydantic v2 args_schema from a JSON Schema object."""
    schema = parameters if isinstance(parameters, dict) else {}
    props = schema.get("properties", {}) if isinstance(schema.get("properties"), dict) else {}
    required = set(schema.get("required", []) or [])
    field_defs: Dict[str, Any] = {}

    for prop_name, prop_spec in props.items():
        spec = prop_spec if isinstance(prop_spec, dict) else {}
        base_type = JSON_SCHEMA_TYPE_MAP.get(str(spec.get("type", "")).lower(), Any)
        desc = str(spec.get("description", "") or "")
        if prop_name in required and "default" not in spec:
            field_defs[prop_name] = (base_type, Field(..., description=desc))
        elif "default" in spec:
            default_val = spec["default"]
            field_type = base_type if default_val is not None else Optional[base_type]
            field_defs[prop_name] = (field_type, Field(default=default_val, description=desc))
        else:
            field_defs[prop_name] = (Optional[base_type], Field(default=None, description=desc))

    safe_cls = "".join(part.capitalize() for part in str(tool_name).split("_")) or "Tool"
    return create_model(f"{safe_cls}ToolInput", **field_defs)


__all__ = ["JSON_SCHEMA_TYPE_MAP", "json_schema_to_pydantic"]
