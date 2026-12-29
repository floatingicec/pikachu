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


DESK_COMMAND_SPECS: Dict[str, Dict[str, Any]] = {
    "/backtest": {
        "label": "Strategy Backtester",
        "subtabs": ("bt-tab-matrix", "bt-tab-single", "bt-tab-robustness"),
        "default_subtab": "bt-tab-matrix",
        "subtab_aliases": {
            "matrix": "bt-tab-matrix",
            "single": "bt-tab-single",
            "robustness": "bt-tab-robustness",
        },
        "param_keys": (
            "start_date", "end_date", "asset_classes", "fx_pairs", "rates_curves",
            "windows", "strategy_focus", "entry_mode", "signal_name", "sampling_mode",
            "strike_mode", "floating_roll_days", "moneyness_mode", "hedge_mode",
            "fly_weight_mode", "spot_tc_bps", "em_spot_tc_bps", "target_vol",
            "symbol", "strategy", "mode", "initial_capital", "commission_bps",
            "roll_mode", "roll_value_bps", "strategy_params",
        ),
    },
    "/rates": {
        "label": "Rates Analytics",
        "subtabs": (
            "tab-irs", "tab-swaptions", "tab-inflation", "tab-bond", "tab-cb",
            "tab-cycle", "tab-taylor", "tab-rolldown", "tab-pca-rv",
            "tab-em-factor", "tab-butterflies", "tab-fixing-predictor",
        ),
        "default_subtab": "tab-rolldown",
        "subtab_aliases": {
            "irs": "tab-irs", "swaptions": "tab-swaptions", "inflation": "tab-inflation",
            "bond": "tab-bond", "cb": "tab-cb", "cycle": "tab-cycle",
            "taylor": "tab-taylor", "rolldown": "tab-rolldown", "pca_rv": "tab-pca-rv",
            "em_factor": "tab-em-factor", "butterflies": "tab-butterflies",
            "fixing": "tab-fixing-predictor",
        },
        "param_keys": ("currency",),
    },
    "/rates-rv": {
        "label": "RiskV Pre-Trade Analytics",
        "subtabs": (),
        "default_subtab": None,
        "subtab_aliases": {},
        "param_keys": ("currency", "model", "xccy_pair"),
    },
    "/curve-hub": {
        "label": "Curve Hub",
        "subtabs": (
            "curve-hub-tab-explorer",
            "curve-hub-tab-spreads",
            "curve-hub-tab-ops",
        ),
        "default_subtab": "curve-hub-tab-explorer",
        "subtab_aliases": {
            "ch-tab-explorer": "curve-hub-tab-explorer",
            "ch-tab-spreads": "curve-hub-tab-spreads",
            "ch-tab-ops": "curve-hub-tab-ops",
            "explorer": "curve-hub-tab-explorer",
            "spreads": "curve-hub-tab-spreads",
            "ops": "curve-hub-tab-ops",
        },
        "param_keys": ("curve_key", "view_mode"),
    },
    "/cb-policy": {
        "label": "CB Policy Tracker",
        "subtabs": ("cb-tab-market", "cb-tab-hawk-dove", "cb-tab-taylor"),
        "default_subtab": "cb-tab-market",
        "subtab_aliases": {
            "market": "cb-tab-market",
            "hawk_dove": "cb-tab-hawk-dove",
            "hawk-dove": "cb-tab-hawk-dove",
            "taylor": "cb-tab-taylor",
        },
        "param_keys": ("country",),
    },
    "/fxvol": {
        "label": "FX Volatility",
        "subtabs": (
            "tab-vol-mon", "tab-rv-mon", "tab-vol-carry", "tab-vol-cone",
            "tab-correlation", "tab-options-scanners", "tab-visual-structuring",
            "tab-vol-backtest", "tab-macro-carry", "tab-microstructure",
            "tab-crowded-trades", "tab-bimodal-event",
        ),
        "default_subtab": None,
        "subtab_aliases": {
            "vol_mon": "tab-vol-mon", "rv_mon": "tab-rv-mon",
            "vol_carry": "tab-vol-carry", "vol_cone": "tab-vol-cone",
            "correlation": "tab-correlation", "options_scanners": "tab-options-scanners",
            "visual_structuring": "tab-visual-structuring",
            "vol_backtest": "tab-vol-backtest", "macro_carry": "tab-macro-carry",
            "microstructure": "tab-microstructure", "crowded_trades": "tab-crowded-trades",
            "bimodal_event": "tab-bimodal-event",
        },
        "param_keys": ("pair", "tenor"),
    },
    "/fx-carry": {
        "label": "FX Carry Model",
        "subtabs": ("fx-carry-overview-tab", "fx-carry-lab-tab"),
        "default_subtab": None,
        "subtab_aliases": {
            "overview": "fx-carry-overview-tab",
            "lab": "fx-carry-lab-tab",
        },
        "param_keys": ("pair", "lookback_days"),
    },
    "/portfolio": {
        "label": "Portfolio Manager",
        "subtabs": (
            "tab-blotter", "tab-pnl", "tab-risk",
            "tab-journal", "tab-opt", "tab-ai",
        ),
        "default_subtab": None,
        "subtab_aliases": {
            "blotter": "tab-blotter", "pnl": "tab-pnl", "risk": "tab-risk",
            "journal": "tab-journal", "opt": "tab-opt", "optimizer": "tab-opt",
            "ai": "tab-ai",
        },
        "param_keys": ("portfolio_name", "optimizer"),
    },
}


def _normalize_subtab(spec: Mapping[str, Any], subtab: Optional[str]) -> Optional[str]:
    """Resolve subtab aliases case-insensitively and validate against desk spec."""
    valid_subtabs = tuple(spec.get("subtabs") or ())
    if subtab is None or not str(subtab).strip():
        return spec.get("default_subtab")
    raw = str(subtab).strip()
    lower = raw.lower()
    aliases = {str(k).lower(): v for k, v in (spec.get("subtab_aliases") or {}).items()}
    if lower in aliases:
        return aliases[lower]
    valid_map = {s.lower(): s for s in valid_subtabs}
    if lower in valid_map:
        return valid_map[lower]
    if not valid_subtabs:
        return None
    raise ValueError(f"Unsupported subtab '{raw}' for {spec.get('label')}; allowed: {valid_subtabs}")


def _normalize_desk_params(
    raw_params: Optional[Mapping[str, Any]],
    allowed_keys: Sequence[str],
) -> Dict[str, Any]:
    """Filter to allowed desk param keys and normalize FX, currency, curve, and mode values."""
    if not raw_params:
        return {}
    allowed = set(allowed_keys)
    norm: Dict[str, Any] = {}
    for key, val in raw_params.items():
        if key not in allowed or val is None:
            continue
        if key in ("pair", "xccy_pair"):
            norm[key] = normalize_fx_pair_code(str(val))
        elif key == "fx_pairs":
            norm[key] = [normalize_fx_pair_code(str(p)) for p in val]
        elif key in ("currency", "country", "tenor"):
            norm[key] = str(val).strip().upper()
        elif key == "curve_key":
            norm[key] = re.sub(r"[\s\-]+", "_", str(val).strip().upper())
        elif key in ("view_mode", "optimizer", "model"):
            norm[key] = str(val).strip().lower()
        elif key == "lookback_days":
            norm[key] = max(1, int(val))
        elif key == "portfolio_name":
            norm[key] = str(val).strip()
        elif key == "symbol":
            norm[key] = normalize_bloomberg_symbol(str(val))
        elif key == "windows":
            norm[key] = [normalize_backtest_horizon(str(w)) for w in val]
        else:
            norm[key] = val
    return norm


def build_desk_page_command(
    target_route: str,
    params: Optional[Mapping[str, Any]] = None,
    subtab: Optional[str] = None,
    action: str = "configure",
    auto_run: bool = True,
) -> CopilotPageCommand:
    """Build a validated, normalized CopilotPageCommand for a registered desk route."""
    clean_route = str(target_route or "").strip().lower()
    if clean_route and not clean_route.startswith("/"):
        clean_route = "/" + clean_route
    spec = DESK_COMMAND_SPECS.get(clean_route)
    if spec is None:
        supported = ", ".join(sorted(DESK_COMMAND_SPECS))
        raise ValueError(f"Unsupported desk route '{target_route}'. Supported: {supported}")
    norm_subtab = _normalize_subtab(spec, subtab)
    norm_params = _normalize_desk_params(params, spec["param_keys"])
    return CopilotPageCommand(
        target_route=clean_route,
        subtab=norm_subtab,
        action=str(action or "configure").strip(),
        params=norm_params,
        auto_run=bool(auto_run),
    )


def consume_copilot_page_command(
    cmd_data: Any,
    expected_route: str,
) -> Optional[Dict[str, Any]]:
    """Return structured command dict when target_route matches expected_route, else None."""
    if not isinstance(cmd_data, Mapping):
        return None
    target = str(cmd_data.get("target_route") or "").strip().lower()
    expected = str(expected_route or "").strip().lower()
    if expected and not expected.startswith("/"):
        expected = "/" + expected
    if not target or target != expected:
        return None
    raw_params = cmd_data.get("params")
    return {
        "command_id": cmd_data.get("command_id"),
        "subtab": cmd_data.get("subtab"),
        "action": cmd_data.get("action", "configure"),
        "params": dict(raw_params) if isinstance(raw_params, Mapping) else {},
        "auto_run": bool(cmd_data.get("auto_run", True)),
    }
