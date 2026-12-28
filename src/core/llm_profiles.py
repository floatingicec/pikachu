# -*- coding: utf-8 -*-
"""
llm_profiles.py — LLM Model Profile Registry and Manager

Provides persistent storage, preset templates, discovery, active/backup profile
assignment, and diagnostic ping probes for multi-provider LLM configurations across
the Pikachu platform.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.core.llm_providers import (
    PROVIDER_BASE_URLS,
    PROVIDER_MODELS,
    ProviderConfig,
    get_provider,
    list_provider_models,
    load_provider_config,
)

CONFIG_PATH = Path("config/llm_profiles.json")
SILICONFLOW_BASE_URL = "https://api.siliconflow.cn/v1"
SILICONFLOW_DEFAULT_MODELS: List[str] = [
    "deepseek-ai/DeepSeek-V3.2",
    "deepseek-ai/DeepSeek-R1",
    "Qwen/Qwen3.8-27B",
    "Qwen/Qwen3.6-35B-A3B",
    "moonshotai/Kimi-K2.7-Code",
]


def _resolve_env_value(key: str, default: str = "") -> str:
    """Resolve an env var from os.environ first, falling back to repo-root .env."""
    val = os.getenv(key, "").strip()
    if val:
        return val
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if env_path.is_file():
        try:
            for line in env_path.read_text(encoding="utf-8").splitlines():
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                if k.strip() == key:
                    return v.strip().strip('"').strip("'")
        except Exception:
            pass
    return default


@dataclass
class LLMProfile:
    name: str
    provider: str
    model: str
    base_url: str = ""
    api_key: str = ""
    temperature: float = 0.3
    max_tokens: int = 2048
    agent_mode: bool = True
    streaming: bool = True
    fallbacks: List[str] = field(default_factory=list)
    description: str = ""
    tags: List[str] = field(default_factory=list)
    is_default: bool = False
    is_backup: bool = False
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> LLMProfile:
        valid_keys = {
            "name",
            "provider",
            "model",
            "base_url",
            "api_key",
            "temperature",
            "max_tokens",
            "agent_mode",
            "streaming",
            "fallbacks",
            "description",
            "tags",
            "is_default",
            "is_backup",
            "created_at",
            "updated_at",
        }
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        if "fallbacks" in filtered and isinstance(filtered["fallbacks"], str):
            filtered["fallbacks"] = [
                f.strip() for f in filtered["fallbacks"].split(",") if f.strip()
            ]
        if "tags" in filtered and isinstance(filtered["tags"], str):
            filtered["tags"] = [
                t.strip() for t in filtered["tags"].split(",") if t.strip()
            ]
        return cls(**filtered)


DEFAULT_PRESET_PROFILES: List[Dict[str, Any]] = [
    {
        "name": "SiliconFlow China (DeepSeek-V3.2)",
        "provider": "siliconflow",
        "model": "deepseek-ai/DeepSeek-V3.2",
        "base_url": SILICONFLOW_BASE_URL,
        "api_key": "",
        "temperature": 0.3,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-R1"],
        "description": "China SiliconFlow primary engine running DeepSeek-V3.2 with native tool calling.",
        "tags": ["SiliconFlow", "China", "DeepSeek", "Tool-Calling"],
        "is_default": True,
        "is_backup": False,
    },
    {
        "name": "SiliconFlow China (DeepSeek-R1)",
        "provider": "siliconflow",
        "model": "deepseek-ai/DeepSeek-R1",
        "base_url": SILICONFLOW_BASE_URL,
        "api_key": "",
        "temperature": 0.3,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["deepseek-ai/DeepSeek-V3.2"],
        "description": "China SiliconFlow deep-reasoning failover profile running DeepSeek-R1.",
        "tags": ["SiliconFlow", "China", "Reasoning", "Backup"],
        "is_default": False,
        "is_backup": True,
    },
    {
        "name": "SiliconFlow China (Qwen3.8-27B)",
        "provider": "siliconflow",
        "model": "Qwen/Qwen3.8-27B",
        "base_url": SILICONFLOW_BASE_URL,
        "api_key": "",
        "temperature": 0.3,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["deepseek-ai/DeepSeek-V3.2"],
        "description": "China SiliconFlow fast multilingual & quantitative assistant running Qwen3.8-27B.",
        "tags": ["SiliconFlow", "China", "Qwen", "Fast"],
        "is_default": False,
        "is_backup": False,
    },
]


def load_profiles() -> List[Dict[str, Any]]:
    """Load saved China SiliconFlow profiles from disk or initialize defaults."""
    saved: List[Dict[str, Any]] = []
    if CONFIG_PATH.is_file():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and len(data) > 0:
                    saved = [p for p in data if isinstance(p, dict) and str(p.get("provider", "")).lower().strip() == "siliconflow"]
        except Exception:
            pass

    if saved:
        return saved

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    save_profiles(DEFAULT_PRESET_PROFILES)
    return list(DEFAULT_PRESET_PROFILES)


def save_profiles(profiles: List[Dict[str, Any]]) -> bool:
    """Save profiles list to config/llm_profiles.json."""
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(profiles, f, indent=2, ensure_ascii=False)
        return True
    except Exception as exc:
        print(f"Error saving LLM profiles: {exc}")
        return False


def get_profile(name: str) -> Optional[Dict[str, Any]]:
    """Get profile dictionary by name."""
    for p in load_profiles():
        if p.get("name") == name:
            return p
    for p in DEFAULT_PRESET_PROFILES:
        if p.get("name") == name:
            return p
    return None


def get_active_profile() -> Dict[str, Any]:
    """Get the currently active/default profile."""
    profiles = load_profiles()
    for p in profiles:
        if p.get("is_default"):
            return p
    if profiles:
        return profiles[0]
    return DEFAULT_PRESET_PROFILES[0]


def set_active_profile(name: str) -> bool:
    """Set the specified profile as default active engine."""
    profiles = load_profiles()
    found = False
    active_profile = None
    for p in profiles:
        if p.get("name") == name:
            p["is_default"] = True
            p["is_backup"] = False  # cannot be both active and backup
            found = True
            active_profile = p
        else:
            p["is_default"] = False
    if found:
        # Persist to shared config for external agents
        import json
        from pathlib import Path
        config_path = Path("config/.active_llm_profile.json")
        try:
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(active_profile, f, indent=4)
        except Exception as e:
            pass # Fail gracefully if permissions/paths block the sync
        return save_profiles(profiles)
    return False


def get_backup_profile() -> Optional[Dict[str, Any]]:
    """Get the currently designated backup/failover profile."""
    profiles = load_profiles()
    for p in profiles:
        if p.get("is_backup") and not p.get("is_default"):
            return p
    # Fallback to second available operational profile if not explicitly marked
    active = get_active_profile()
    for p in profiles:
        if p.get("name") != active.get("name") and is_profile_operational(p):
            return p
    return None


def set_backup_profile(name: str) -> bool:
    """Set the specified profile as designated backup/failover engine."""
    profiles = load_profiles()
    found = False
    for p in profiles:
        if p.get("name") == name:
            p["is_backup"] = True
            p["is_default"] = False  # cannot be both active and backup
            found = True
        else:
            p["is_backup"] = False
    if found:
        return save_profiles(profiles)
    return False


def get_active_and_backup_profiles() -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Return both active and backup profile dicts."""
    return get_active_profile(), get_backup_profile()


def profile_to_provider_config(profile: Dict[str, Any]) -> ProviderConfig:
    """Convert profile dictionary to runtime ProviderConfig (defaulting to China SiliconFlow)."""
    provider = str(profile.get("provider") or "siliconflow").lower().strip()
    model = str(profile.get("model") or "").strip()
    temp = float(profile.get("temperature", 0.3))
    max_tokens = int(profile.get("max_tokens", 2048))
    base_url = str(profile.get("base_url") or "").strip()
    api_key = str(profile.get("api_key") or "").strip()
    agent_mode = bool(profile.get("agent_mode", True))
    streaming = bool(profile.get("streaming", True))
    fallbacks = profile.get("fallbacks", [])
    if isinstance(fallbacks, str):
        fallbacks = [f.strip() for f in fallbacks.split(",") if f.strip()]

    if provider == "siliconflow":
        api_key = api_key or _resolve_env_value("SILICONFLOW_API_KEY")
        base_url = base_url or _resolve_env_value("SILICONFLOW_BASE_URL", SILICONFLOW_BASE_URL)
        model = model or SILICONFLOW_DEFAULT_MODELS[0]

    config = load_provider_config(
        provider=provider,
        model=model,
        temperature=temp,
        max_tokens=max_tokens,
        custom_base_url=base_url,
        custom_api_key=api_key,
        agent_mode=agent_mode,
        streaming=streaming,
        fallbacks=fallbacks,
    )
    if api_key:
        config.api_key = api_key
    if base_url:
        config.base_url = base_url
    if model:
        config.model = model
    return config


def ping_profile_connectivity(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Run a live ping diagnostic to test API key, endpoint reachability, and latency."""
    t0 = time.time()
    try:
        config = profile_to_provider_config(profile)

        # Check key requirement
        if not config.api_key and config.provider not in ("ollama", "custom"):
            return {
                "success": False,
                "latency_ms": int((time.time() - t0) * 1000),
                "error": f"Missing API key for provider '{config.provider}'. Paste your API key in profile or set in .env.",
                "model_used": config.model,
                "provider": config.provider,
                "supports_tools": False,
            }

        provider = get_provider(config)
        test_messages = [
            {"role": "system", "content": "You are a quant trading system diagnostics probe."},
            {"role": "user", "content": "System ping. Reply with 'OPERATIONAL' and your model identifier in one sentence."},
        ]

        response = provider.chat_completion(test_messages, stream=False)
        latency_ms = int((time.time() - t0) * 1000)

        # Extract text response
        text = provider.extract_text(response) if hasattr(provider, "extract_text") else ""
        if not text and hasattr(response, "choices") and response.choices:
            text = response.choices[0].message.content or ""
        elif not text and hasattr(response, "content"):
            text = response.content[0].text if isinstance(response.content, list) else str(response.content)

        return {
            "success": True,
            "latency_ms": latency_ms,
            "response": text.strip() if text else "OK (Response received)",
            "model_used": config.model,
            "provider": config.provider,
            "supports_tools": provider.supports_native_tools(),
        }
    except Exception as exc:
        latency_ms = int((time.time() - t0) * 1000)
        return {
            "success": False,
            "latency_ms": latency_ms,
            "error": str(exc),
            "model_used": profile.get("model", ""),
            "provider": profile.get("provider", ""),
            "supports_tools": False,
        }


def discover_models_for_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Query the provider /models endpoint to discover live available model identifiers."""
    t0 = time.time()
    try:
        config = profile_to_provider_config(profile)
        models = list_provider_models(config, timeout=6.0)
        latency_ms = int((time.time() - t0) * 1000)
        return {
            "success": True,
            "latency_ms": latency_ms,
            "count": len(models),
            "models": models,
            "base_url": config.base_url,
        }
    except Exception as exc:
        latency_ms = int((time.time() - t0) * 1000)
        provider = str(profile.get("provider") or "siliconflow").lower().strip()
        fallback_models = SILICONFLOW_DEFAULT_MODELS if provider == "siliconflow" else PROVIDER_MODELS.get(provider, [])
        return {
            "success": False,
            "latency_ms": latency_ms,
            "error": str(exc),
            "count": len(fallback_models),
            "models": fallback_models,
            "is_fallback": True,
        }


def get_env_keys_status() -> List[Dict[str, Any]]:
    """Return status of the configured China SiliconFlow API key in the environment."""
    val = _resolve_env_value("SILICONFLOW_API_KEY")
    configured = bool(val)
    masked = f"{val[:4]}...{val[-4:]}" if len(val) > 8 else ("Configured (Active)" if val else "Not set")
    return [
        {
            "provider_name": "SiliconFlow (China)",
            "env_variable": "SILICONFLOW_API_KEY",
            "status": "Configured" if configured else "Missing",
            "preview": masked,
            "doc_link": "https://cloud.siliconflow.cn/account/ak",
        }
    ]


def is_profile_operational(profile: Dict[str, Any]) -> bool:
    """Check whether a China SiliconFlow profile has valid credentials configured."""
    provider = str(profile.get("provider", "siliconflow")).lower().strip()
    if str(profile.get("api_key", "")).strip():
        return True
    if provider == "siliconflow":
        return bool(_resolve_env_value("SILICONFLOW_API_KEY"))
    return False


def sort_profiles_by_catalog_order(profiles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Sort profiles by catalog ranking:
    1. Active profile first (Priority 0).
    2. Backup profile next (Priority 1).
    3. Operational profiles with credentials (Priority 2).
    4. Unconfigured profiles (Priority 3).
    """
    def _rank(p: Dict[str, Any]) -> int:
        if p.get("is_default"):
            return 0
        if p.get("is_backup"):
            return 1
        if is_profile_operational(p):
            return 2
        return 3

    return sorted(profiles, key=_rank)
