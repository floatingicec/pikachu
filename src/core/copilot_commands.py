# -*- coding: utf-8 -*-
"""
copilot_commands.py — Typed Page Command Contracts & Normalization Helpers.

Zero-Dash-import shared module used by Copilot tools, the global Action Bus
dispatcher, and subscribed function pages (e.g. /backtest Single & Matrix).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
import uuid
from dataclasses import asdict, is_dataclass
from typing import Any, Dict, Mapping, Optional, Sequence

from pydantic import BaseModel, Field

PAGE_COMMAND_VERSION = 1

_HORIZON_ALIASES: Dict[str, str] = {
    "1w": "1W", "1wk": "1W", "1week": "1W", "5d": "1W", "7d": "1W",
    "2w": "2W", "2wk": "2W", "2weeks": "2W", "10d": "2W", "14d": "2W",
    "1m": "1M", "1mo": "1M", "1month": "1M", "21d": "1M", "30d": "1M",
    "3m": "3M", "3mo": "3M", "3month": "3M", "3months": "3M", "63d": "3M", "90d": "3M", "91d": "3M",
}

_STRATEGY_FOCUS_ALIASES: Dict[str, str] = {
    "long_spot_carry": "long spot+carry",
    "long_carry": "long spot+carry",
    "long spot carry": "long spot+carry",
    "carry": "long spot+carry",
    "fx_carry": "long spot+carry",
    "short_spot_carry": "short spot+carry",
    "short_carry": "short spot+carry",
    "short spot carry": "short spot+carry",
    "carry_direction": "carry direction",
    "dynamic_carry": "carry direction",
    "tsmom": "tsmom",
    "momentum": "tsmom",
    "mean_reversion": "mean reversion",
}


class CopilotPageCommand(BaseModel):
    """Typed cross-page UI instruction written to dcc.Store('copilot-page-command')."""

    version: int = Field(default=PAGE_COMMAND_VERSION)
    command_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    target_route: str = Field(..., description="Target dashboard route, e.g. '/backtest'")
    subtab: Optional[str] = Field(default=None, description="Optional target subtab id")
    action: str = Field(default="configure", description="Typed command action name")
    params: Dict[str, Any] = Field(default_factory=dict)
    auto_run: bool = Field(default=True)
    cache_key: Optional[str] = Field(default=None)
    issued_at: float = Field(default_factory=time.time)


def normalize_backtest_horizon(raw: Optional[str], default: str = "3M") -> str:
    """Normalize tenor labels like '3 month', '90d', '1w' into Matrix horizons ('1W'|'2W'|'1M'|'3M')."""
    if not raw:
        return default
    cleaned = re.sub(r"[^a-z0-9]+", "", str(raw).strip().lower())
    if cleaned in _HORIZON_ALIASES:
        return _HORIZON_ALIASES[cleaned]
    upper = str(raw).strip().upper()
    return upper if upper in {"1W", "2W", "1M", "3M"} else default


def normalize_fx_pair_code(raw: Optional[str], default: str = "USDJPY") -> str:
    """Normalize FX symbol variants ('USD/JPY', 'USDJPY Curncy') to 6-letter code ('USDJPY')."""
    if not raw:
        return default
    cleaned = re.sub(r"\bCURNCY\b", "", str(raw).upper())
    cleaned = re.sub(r"[^A-Z0-9]+", "", cleaned).strip()
    if len(cleaned) >= 6 and cleaned[:6].isalpha():
        return cleaned[:6]
    return cleaned or default


def normalize_bloomberg_symbol(raw: Optional[str], default: str = "USDJPY Curncy") -> str:
    """Normalize a bare 6-letter FX pair to '<PAIR> Curncy' while preserving qualified tickers."""
    text = str(raw or "").strip()
    if not text:
        return default
    if " " in text:
        return text
    compact = re.sub(r"[/\-_]", "", text).upper()
    if len(compact) == 6 and compact.isalpha():
        return f"{compact} Curncy"
    return text.upper()


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, tuple):
        return list(obj)
    return str(obj)


def build_matrix_cache_key(config: Any) -> str:
    """Build a deterministic snapshot cache key from a MatrixConfig dataclass or dict."""
    payload = asdict(config) if is_dataclass(config) else dict(config or {})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=_json_default)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return f"copilot_mtx_{digest}"


def _canonical_strategy_focus(raw: Optional[str]) -> str:
    if not raw:
        return ""
    key = str(raw).strip().lower()
    return _STRATEGY_FOCUS_ALIASES.get(key, key.replace("_", " "))


def match_matrix_row_index(
    rows: Sequence[Mapping[str, Any]],
    pair: Optional[str] = None,
    window: Optional[str] = None,
    strategy_focus: Optional[str] = None,
) -> int:
    """Return index of best-matching row in Strategy Matrix table, defaulting to 0."""
    if not rows:
        return 0
    target_pair = normalize_fx_pair_code(pair, default="") if pair else ""
    target_win = normalize_backtest_horizon(window, default="") if window else ""
    target_strat = _canonical_strategy_focus(strategy_focus)

    best_idx, best_score = 0, -1
    for idx, row in enumerate(rows):
        score = 0
        r_inst = normalize_fx_pair_code(str(row.get("instrument", "")), default="")
        r_win = str(row.get("window", "")).strip().upper()
        r_strat = str(row.get("strategy", "")).strip().lower()
        if target_pair and r_inst == target_pair:
            score += 4
        if target_win and r_win == target_win:
            score += 2
        if target_strat:
            if r_strat == target_strat:
                score += 8
            elif target_strat in r_strat:
                score += 3
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def extract_page_command(action_bus_data: Any) -> Optional[Dict[str, Any]]:
    """Return the latest typed page_command payload from an action bus list/dict, or None."""
    if not action_bus_data:
        return None
    actions = action_bus_data if isinstance(action_bus_data, list) else [action_bus_data]
    latest: Optional[Dict[str, Any]] = None
    for act in actions:
        if isinstance(act, dict) and act.get("action_type") == "page_command":
            payload = act.get("payload")
            if isinstance(payload, dict) and payload.get("target_route"):
                latest = payload
    return latest


def build_synced_valid_routes(base_labels: Mapping[str, str]) -> Dict[str, str]:
    """Derive Copilot valid routes from router.TAB_MAP while preserving curated labels."""
    try:
        from src.dash_app.router import TAB_MAP
    except Exception:
        return dict(base_labels)

    routes: Dict[str, str] = {"/": base_labels.get("/", "Home")}
    for route, mod_name in TAB_MAP.items():
        if route in base_labels:
            routes[route] = base_labels[route]
        else:
            slug = route.strip("/").replace("-", " ").replace("_", " ").strip()
            routes[route] = slug.title() if slug else str(mod_name).replace("_tab", "").title()
    return routes
