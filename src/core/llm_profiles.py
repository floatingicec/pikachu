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
        "name": "Antigravity Gateway (Rosematcha)",
        "provider": "custom",
        "model": "gemini-3.7-flash-high",
        "base_url": "https://model2.rosematcha.cc/antigravity/v1",
        "api_key": "password1",
        "temperature": 1.5,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["gemini-3.5-flash-low"],
        "description": "Antigravity high-speed multi-model gateway hosted at model2.rosematcha.cc",
        "tags": ["Antigravity", "Gemini", "Fast", "Tool-Calling"],
        "is_default": True,
        "is_backup": False,
    },
    {
        "name": "gcli",
        "provider": "custom",
        "model": "gemini-3.5-flash-low",
        "base_url": "https://model2.rosematcha.cc/antigravity/v1",
        "api_key": "password1",
        "temperature": 1.4,
        "max_tokens": 2048,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": [],
        "description": "Configurable endpoint for self-hosted enterprise model clusters, vLLM servers, or LM Studio instances.",
        "tags": ["Custom", "Self-Hosted", "vLLM", "LM-Studio"],
        "is_default": False,
        "is_backup": True,
    },
    {
        "name": "OpenAI GPT-4o (Production)",
        "provider": "openai",
        "model": "gpt-4o",
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "temperature": 0.2,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["gpt-4o-mini", "claude-3-5-sonnet-20241022"],
        "description": "High-accuracy multi-modal engine for complex macro synthesis, math modeling, and PM briefs.",
        "tags": ["Production", "Tool-Calling", "High-Reasoning"],
        "is_default": False,
        "is_backup": False,
    },
    {
        "name": "OpenAI GPT-4o-mini (Fast / Lightweight)",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "temperature": 0.3,
        "max_tokens": 2048,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["gpt-3.5-turbo"],
        "description": "Low-latency, cost-efficient model for quick news summaries, ticker extraction, and sentiment parsing.",
        "tags": ["Fast", "Cost-Efficient", "Extraction"],
        "is_default": False,
        "is_backup": False,
    },
    {
        "name": "Anthropic Claude 3.5 Sonnet",
        "provider": "anthropic",
        "model": "claude-3-5-sonnet-20241022",
        "base_url": "",
        "api_key": "",
        "temperature": 0.2,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["claude-3-5-haiku-20241022"],
        "description": "State-of-the-art reasoning and quantitative code generation for algorithmic expressions and quantamental analysis.",
        "tags": ["Reasoning", "Code-Gen", "Quant"],
        "is_default": False,
        "is_backup": False,
    },
    {
        "name": "DeepSeek Chat (V3 / R1)",
        "provider": "deepseek",
        "model": "deepseek-chat",
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "temperature": 0.3,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["deepseek-reasoner"],
        "description": "Powerful open-weights reasoning architecture with high token throughput and native tool invocation.",
        "tags": ["Open-Weights", "High-Throughput", "Reasoning"],
        "is_default": False,
        "is_backup": False,
    },
    {
        "name": "Google Gemini 2.0 Flash",
        "provider": "gemini",
        "model": "gemini-2.0-flash",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key": "",
        "temperature": 0.3,
        "max_tokens": 4096,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["gemini-1.5-pro"],
        "description": "Ultra high-speed multimodal processing and massive 1M+ context window for macro PDF deep scans.",
        "tags": ["Long-Context", "Fast", "Multimodal"],
        "is_default": False,
        "is_backup": False,
    },
    {
        "name": "Groq Llama 3.3 70B",
        "provider": "groq",
        "model": "llama-3.3-70b-versatile",
        "base_url": "https://api.groq.com/openai/v1",
        "api_key": "",
        "temperature": 0.2,
        "max_tokens": 2048,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["llama-3.1-8b-instant"],
        "description": "Sub-second LPU inference speeds for high-frequency sentiment filtering and real-time execution.",
        "tags": ["LPU", "Ultra-Fast", "Low-Latency"],
        "is_default": False,
        "is_backup": False,
    },
    {
        "name": "Ollama Local Llama 3.2 (Offline)",
        "provider": "ollama",
        "model": "llama3.2",
        "base_url": "http://localhost:11434/v1",
        "api_key": "ollama",
        "temperature": 0.3,
        "max_tokens": 2048,
        "agent_mode": True,
        "streaming": True,
        "fallbacks": ["qwen2.5"],
        "description": "Zero-data-leakage local execution engine running on on-premise hardware with no cloud egress.",
        "tags": ["Offline", "Privacy", "Local", "Air-Gapped"],
        "is_default": False,
        "is_backup": False,
    },
]


def load_profiles() -> List[Dict[str, Any]]:
    """Load profiles from disk or initialize with presets."""
    saved = []
    if CONFIG_PATH.is_file():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and len(data) > 0:
                    saved = data
        except Exception:
            pass

    if saved:
        saved_names = {p["name"] for p in saved if isinstance(p, dict) and "name" in p}
        merged = list(saved)
        for preset in DEFAULT_PRESET_PROFILES:
            if preset["name"] not in saved_names:
                merged.append(preset)
        return merged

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
    """Convert profile dictionary to runtime ProviderConfig."""
    provider = profile.get("provider", "openai")
    model = profile.get("model", "")
    temp = float(profile.get("temperature", 0.3))
    max_tokens = int(profile.get("max_tokens", 2048))
    base_url = profile.get("base_url", "")
    api_key = profile.get("api_key", "")
    agent_mode = bool(profile.get("agent_mode", True))
    streaming = bool(profile.get("streaming", True))
    fallbacks = profile.get("fallbacks", [])
    if isinstance(fallbacks, str):
        fallbacks = [f.strip() for f in fallbacks.split(",") if f.strip()]

    # Load base config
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

    # Apply overrides from profile if explicitly provided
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
        provider = profile.get("provider", "")
        fallback_models = PROVIDER_MODELS.get(provider, [])
        return {
            "success": False,
            "latency_ms": latency_ms,
            "error": str(exc),
            "count": len(fallback_models),
            "models": fallback_models,
            "is_fallback": True,
        }


def get_env_keys_status() -> List[Dict[str, Any]]:
    """Return status of all standard provider API keys in the environment."""
    key_definitions = [
        ("OpenAI", "OPENAI_API_KEY", "openai", "https://platform.openai.com/api-keys"),
        ("Anthropic", "ANTHROPIC_API_KEY", "anthropic", "https://console.anthropic.com/settings/keys"),
        ("DeepSeek", "DEEPSEEK_API_KEY", "deepseek", "https://platform.deepseek.com/api_keys"),
        ("Google Gemini", "GEMINI_API_KEY", "gemini", "https://aistudio.google.com/app/apikey"),
        ("Groq", "GROQ_API_KEY", "groq", "https://console.groq.com/keys"),
        ("MiniMax", "MINIMAX_API_KEY", "minimax", "https://api.minimax.chat/"),
        ("LiteLLM Proxy", "LITELLM_API_KEY", "litellm", "Self-hosted or proxy gateway key"),
        ("Ollama (Local)", "OLLAMA_BASE_URL", "ollama", "http://localhost:11434/v1 (No key needed)"),
    ]

    status_rows = []
    for name, env_var, provider_code, doc_link in key_definitions:
        val = os.getenv(env_var, "")
        configured = bool(val.strip()) if env_var != "OLLAMA_BASE_URL" else True
        masked = (
            f"{val[:4]}...{val[-4:]}"
            if len(val) > 8
            else ("Configured (Active)" if val else "Not set")
        )
        if provider_code == "ollama":
            masked = val or "http://localhost:11434/v1 (Default)"
            configured = True

        status_rows.append(
            {
                "provider_name": name,
                "env_variable": env_var,
                "status": "Configured" if configured else "Missing",
                "preview": masked,
                "doc_link": doc_link,
            }
        )
    return status_rows


def is_profile_operational(profile: Dict[str, Any]) -> bool:
    """Check whether a profile has valid operational credentials or local endpoint configured."""
    provider = str(profile.get("provider", "openai")).lower().strip()
    if provider in ("ollama", "custom"):
        return True
    if str(profile.get("api_key", "")).strip():
        return True
    env_map = {
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "deepseek": "DEEPSEEK_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "groq": "GROQ_API_KEY",
        "minimax": "MINIMAX_API_KEY",
        "litellm": "LITELLM_API_KEY",
    }
    env_var = env_map.get(provider)
    if env_var and os.getenv(env_var, "").strip():
        return True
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
