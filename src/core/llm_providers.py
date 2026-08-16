# -*- coding: utf-8 -*-
"""
llm_providers.py — Pikachu Multi-Provider LLM Abstraction

Unified interface for 8 LLM providers, inspired by Fincept's LlmService.cpp.
Each provider handles:
  - chat_completion() with optional tool definitions
  - supports_native_tools() flag
  - parse_tool_calls() from response
  - format_tool_result() for the next message turn

Providers: OpenAI, Anthropic, Gemini, Groq, DeepSeek, Ollama, MiniMax, Custom
"""

from __future__ import annotations

import json
import os
import ssl
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, Generator, List, Optional, Tuple

import httpx

from src.core.llm_tools import ToolCall, ToolResult


# ---------------------------------------------------------------------------
# Provider config
# ---------------------------------------------------------------------------

@dataclass
class ProviderConfig:
    provider: str
    api_key: str
    base_url: str
    model: str
    temperature: float = 0.3
    max_tokens: int = 2048
    agent_mode: bool = True
    streaming: bool = True
    fallbacks: List[str] = field(default_factory=list)


# Default model lists per provider
PROVIDER_MODELS: Dict[str, List[str]] = {
    "litellm":   ["anthropic/claude-3-5-sonnet-20241022", "openai/gpt-4o", "openai/gpt-4o-mini", "deepseek/deepseek-chat", "deepseek/deepseek-reasoner", "gemini/gemini-2.0-flash", "gemini/gemini-1.5-pro", "groq/llama-3.3-70b-versatile", "minimax/MiniMax-M2.7", "ollama/llama3.2", "ollama/qwen2.5"],
    "openai":    ["claude-sonnet-4-6", "claude-opus-4-6", "gpt-oss-120b-medium", "gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "gpt-3.5-turbo"],
    "anthropic": ["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022", "claude-3-opus-20240229"],
    "gemini":    ["gemini-2.0-flash", "gemini-1.5-pro", "gemini-1.5-flash"],
    "groq":      ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "mixtral-8x7b-32768"],
    "deepseek":  ["deepseek-chat", "deepseek-reasoner"],
    "ollama":    ["llama3.2", "qwen2.5", "mistral", "phi4"],
    "minimax":   ["MiniMax-M2.7", "MiniMax-M2.7-highspeed", "MiniMax-M2.5", "MiniMax-M2.5-highspeed", "M2-her"],
    "custom":    [],
}

PROVIDER_BASE_URLS: Dict[str, str] = {
    "litellm":   "",
    "openai":    "https://api.openai.com/v1",
    "anthropic": "",   # uses anthropic SDK directly
    "gemini":    "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq":      "https://api.groq.com/openai/v1",
    "deepseek":  "https://api.deepseek.com/v1",
    "ollama":    "http://localhost:11434/v1",
    "minimax":   "https://api.minimax.io/v1",
    "custom":    "",
}


def load_provider_config(provider: str, model: str = "",
                         temperature: float = 0.3, max_tokens: int = 2048,
                         custom_base_url: str = "", custom_api_key: str = "",
                         agent_mode: bool = True, streaming: bool = True,
                         fallbacks: Optional[List[str]] = None) -> ProviderConfig:
    """Build a ProviderConfig from environment variables.

    For 'custom' provider, use custom_base_url and custom_api_key overrides.
    """
    env_keys = {
        "litellm":   "LITELLM_API_KEY",
        "openai":    "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "gemini":    "GEMINI_API_KEY",
        "groq":      "GROQ_API_KEY",
        "deepseek":  "DEEPSEEK_API_KEY",
        "ollama":    "",   # no key needed
        "minimax":   "MINIMAX_API_KEY",
        "custom":    "",
    }
    env_urls = {
        "ollama":  "OLLAMA_BASE_URL",
        "minimax": "MINIMAX_BASE_URL",
    }

    if provider == "custom":
        return ProviderConfig(
            provider="custom",
            api_key=custom_api_key,
            base_url=custom_base_url,
            model=model or "custom-model",
            temperature=temperature,
            max_tokens=max_tokens,
            agent_mode=agent_mode,
            streaming=streaming,
            fallbacks=fallbacks or [],
        )

    key_env = env_keys.get(provider, "")
    api_key = os.getenv(key_env, "") if key_env else ("ollama" if provider == "ollama" else "")

    url_env = env_urls.get(provider, "")
    base_url = os.getenv(url_env, PROVIDER_BASE_URLS.get(provider, "")) if url_env else PROVIDER_BASE_URLS.get(provider, "")

    default_model = PROVIDER_MODELS.get(provider, [""])[0]
    return ProviderConfig(
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        model=model or default_model,
        temperature=temperature,
        max_tokens=max_tokens,
        agent_mode=agent_mode,
        streaming=streaming,
        fallbacks=fallbacks or [],
    )


def parse_model_list_response(payload: Any) -> List[str]:
    """Extract model ids from OpenAI-compatible model-list payloads."""
    if payload is None:
        return []
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump()
    elif hasattr(payload, "dict"):
        payload = payload.dict()

    if isinstance(payload, dict):
        data = payload.get("data", payload)
    else:
        data = getattr(payload, "data", payload)
    models: List[str] = []
    if not isinstance(data, list):
        return models

    for item in data:
        model_id = ""
        if isinstance(item, dict):
            model_id = str(item.get("id") or item.get("name") or "").strip()
        else:
            model_id = str(getattr(item, "id", "") or getattr(item, "name", "") or "").strip()
        if model_id:
            models.append(model_id)
    return models


def explain_provider_error_body(body: str) -> str:
    if not body:
        return ""
    if "密码错误" in body:
        return "Remote gateway says password/API key is incorrect (密码错误)."
    return ""


def normalize_openai_compatible_base_url(base_url: str) -> str:
    clean = (base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if clean.endswith(suffix):
            return clean[:-len(suffix)]
    return clean


def build_models_endpoint_url(base_url: str) -> str:
    clean = normalize_openai_compatible_base_url(base_url)
    if not clean:
        return ""
    if clean.endswith("/v1"):
        return f"{clean}/models"
    return f"{clean}/v1/models"


def _load_windows_cert_store(context: ssl.SSLContext) -> None:
    enum_certificates = getattr(ssl, "enum_certificates", None)
    if enum_certificates is None:
        return
    for store in ("ROOT", "CA"):
        try:
            certificates = enum_certificates(store)
        except Exception:
            continue
        for cert, encoding, _trust in certificates:
            try:
                if encoding == "x509_asn":
                    context.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(cert))
                elif encoding == "x509_pem":
                    pem = cert.decode("ascii") if isinstance(cert, bytes) else cert
                    context.load_verify_locations(cadata=pem)
            except Exception:
                continue


def _build_openai_compatible_ssl_context(base_url: str) -> ssl.SSLContext | bool:
    if not (base_url or "").lower().startswith("https://"):
        return True
    context = ssl.create_default_context()
    _load_windows_cert_store(context)
    # Some Cloudflare-fronted OpenAI-compatible gateways fail with ASN1 errors
    # on this conda/OpenSSL TLS 1.3 path; TLS 1.2 reaches the same endpoint cleanly.
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    return context


def build_openai_compatible_http_client(base_url: str, timeout: float = 20.0, **kwargs: Any) -> httpx.Client:
    return httpx.Client(
        verify=_build_openai_compatible_ssl_context(base_url),
        timeout=timeout,
        **kwargs,
    )


def list_provider_models(config: ProviderConfig, timeout: float = 5.0) -> List[str]:
    """Fetch available model ids from OpenAI-compatible /models endpoints."""
    endpoint = build_models_endpoint_url(config.base_url)
    base_url = normalize_openai_compatible_base_url(config.base_url)
    if endpoint:
        headers = {"Accept": "application/json"}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key}"
        try:
            with build_openai_compatible_http_client(base_url, timeout=timeout, headers=headers) as client:
                response = client.get(endpoint)
                response.raise_for_status()
                payload = response.json()
            return parse_model_list_response(payload)
        except Exception as exc:
            raise RuntimeError(f"Could not fetch models from {endpoint}: {exc}") from exc

    provider = get_provider(config)
    if not hasattr(provider, "_client"):
        return []
    client = provider._client()
    if not hasattr(client, "models"):
        return []
    response = client.models.list()
    return parse_model_list_response(response)


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------

class BaseProvider(ABC):
    def __init__(self, config: ProviderConfig):
        self.config = config

    @abstractmethod
    def supports_native_tools(self) -> bool: ...

    @abstractmethod
    def chat_completion(
        self,
        messages: List[Dict],
        tools: Optional[List[Dict]] = None,
        stream: bool = True,
    ) -> Any:
        """Return a streaming or non-streaming response object."""
        ...

    @abstractmethod
    def parse_tool_calls(self, response: Any) -> List[ToolCall]:
        """Extract tool calls from a completed (non-streaming) response."""
        ...

    @abstractmethod
    def format_tool_result(self, result: ToolResult) -> Dict:
        """Format a ToolResult as a message dict for the next turn."""
        ...

    @abstractmethod
    def extract_text(self, response: Any) -> str:
        """Extract the assistant text from a non-streaming response."""
        ...


# ---------------------------------------------------------------------------
# OpenAI-compatible base (OpenAI, Groq, DeepSeek, Ollama, MiniMax, Gemini)
# ---------------------------------------------------------------------------

class OpenAICompatProvider(BaseProvider):
    """Covers OpenAI, Groq, DeepSeek, Ollama, MiniMax, Gemini (OpenAI-compat endpoint)."""

    def _client(self):
        from openai import OpenAI
        base_url = normalize_openai_compatible_base_url(self.config.base_url)
        # Route requests to the local proxy if pointing to official endpoints
        if not base_url or "api.openai.com" in base_url or "api.deepseek.com" in base_url or "api.groq.com" in base_url:
            base_url = "http://nas-cy:8045/v1"
            
        default_headers = {}
        if "nas-cy" in base_url or "rosematcha" in base_url:
            default_headers["cf-aig-authorization"] = "Bearer d3ce599543e49635db67eb5a5359a60e"

        api_key = self.config.api_key
        if not api_key:
            if self.config.provider == "ollama":
                api_key = "ollama"
            elif self.config.provider == "custom":
                raise RuntimeError("Custom provider API key is required.")
            else:
                raise RuntimeError(f"{self.config.provider} API key is required.")
            
        return OpenAI(
            api_key=api_key,
            base_url=base_url,
            default_headers=default_headers,
            http_client=build_openai_compatible_http_client(base_url, timeout=20.0),
            timeout=20.0,
            max_retries=0,
        )

    def supports_native_tools(self) -> bool:
        no_native = {"minimax", "ollama", "custom"}
        return self.config.provider not in no_native

    def _direct_chat_completion(self, messages: List[Dict], stream: bool) -> Any:
        base_url = normalize_openai_compatible_base_url(self.config.base_url)
        endpoint = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "stream": stream,
        }
        with build_openai_compatible_http_client(base_url, timeout=20.0, headers=headers) as client:
            response = client.post(endpoint, json=payload)
            response.raise_for_status()
            data = response.json()
        choices = []
        for choice in data.get("choices", []):
            message = choice.get("message", {}) or {}
            choices.append(
                SimpleNamespace(
                    message=SimpleNamespace(
                        role=message.get("role", "assistant"),
                        content=message.get("content") or "",
                        tool_calls=message.get("tool_calls"),
                    ),
                    finish_reason=choice.get("finish_reason"),
                )
            )
        return SimpleNamespace(choices=choices, raw=data)

    def chat_completion(self, messages, tools=None, stream=True):
        cleaned_messages = []
        for msg in messages:
            cleaned = {}
            for k in ["role", "content", "name", "tool_calls", "tool_call_id"]:
                if k in msg:
                    val = msg[k]
                    if val is not None:
                        if k == "tool_calls" and isinstance(val, list) and len(val) == 0:
                            continue
                        cleaned[k] = val
            # For assistant role, content must be string if tool_calls is not present
            if cleaned.get("role") == "assistant":
                if "content" not in cleaned or cleaned["content"] is None:
                    if "tool_calls" not in cleaned:
                        cleaned["content"] = ""
            elif cleaned.get("role") in ["user", "system", "tool"]:
                if "content" not in cleaned or cleaned["content"] is None:
                    cleaned["content"] = ""
            cleaned_messages.append(cleaned)

        if self.config.provider == "custom" and not stream:
            try:
                return self._direct_chat_completion(cleaned_messages, stream=False)
            except Exception as exc:
                body = ""
                if hasattr(exc, "response") and hasattr(exc.response, "text"):
                    body = exc.response.text[:500]
                explanation = explain_provider_error_body(body)
                if explanation:
                    body = f"{body} | {explanation}"
                raise RuntimeError(
                    f"LLM call to {self.config.provider}/{self.config.model} failed: {exc}  body={body}"
                ) from exc

        client = self._client()

        kwargs: Dict[str, Any] = dict(
            model=self.config.model,
            messages=cleaned_messages,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            stream=stream,
        )
        if tools and self.supports_native_tools():
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        try:
            return client.chat.completions.create(**kwargs)
        except Exception as exc:
            body = ""
            if hasattr(exc, "response") and hasattr(exc.response, "text"):
                body = exc.response.text[:500]
            elif hasattr(exc, "body"):
                body = str(exc.body)[:500]
            if "__cloudCodeMeta" in body:
                raise RuntimeError(
                    f"Gemini proxy (Docker/Cloudflare) returned metadata instead of response "
                    f"for model '{self.config.model}'. Try a different model or check the proxy."
                ) from exc
            explanation = explain_provider_error_body(body)
            if explanation:
                body = f"{body} | {explanation}"
            raise RuntimeError(
                f"LLM call to {self.config.provider}/{self.config.model} failed: {exc}  body={body}"
            ) from exc

    def parse_tool_calls(self, response) -> List[ToolCall]:
        calls = []
        msg = response.choices[0].message
        if not getattr(msg, "tool_calls", None):
            return calls
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments)
            except Exception:
                args = {}
            calls.append(ToolCall(name=tc.function.name, args=args, call_id=tc.id))
        return calls

    def format_tool_result(self, result: ToolResult) -> Dict:
        return {
            "role": "tool",
            "tool_call_id": result.call_id,
            "content": result.content,
        }

    def extract_text(self, response) -> str:
        return response.choices[0].message.content or ""


# ---------------------------------------------------------------------------
# Anthropic provider
# ---------------------------------------------------------------------------

class AnthropicProvider(BaseProvider):

    def _client(self):
        import anthropic
        return anthropic.Anthropic(api_key=self.config.api_key)

    def supports_native_tools(self) -> bool:
        return True

    def chat_completion(self, messages, tools=None, stream=True):
        client = self._client()
        # Anthropic separates system from messages
        system_msg = ""
        filtered = []
        for m in messages:
            if m["role"] == "system":
                system_msg = m["content"]
            else:
                filtered.append(m)

        kwargs: Dict[str, Any] = dict(
            model=self.config.model,
            max_tokens=self.config.max_tokens,
            messages=filtered,
        )
        if system_msg:
            kwargs["system"] = system_msg
        if tools:
            kwargs["tools"] = tools
        if stream:
            return client.messages.stream(**kwargs)
        return client.messages.create(**kwargs)

    def parse_tool_calls(self, response) -> List[ToolCall]:
        calls = []
        for block in response.content:
            if block.type == "tool_use":
                calls.append(ToolCall(name=block.name, args=block.input, call_id=block.id))
        return calls

    def format_tool_result(self, result: ToolResult) -> Dict:
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": result.call_id,
                    "content": result.content,
                }
            ],
        }

    def extract_text(self, response) -> str:
        for block in response.content:
            if hasattr(block, "text"):
                return block.text
        return ""



# ---------------------------------------------------------------------------
# LiteLLM Universal Gateway Provider
# ---------------------------------------------------------------------------

class LiteLLMProvider(BaseProvider):
    """
    LiteLLM Universal Gateway Provider.
    Routes requests across 100+ LLMs with unified tool calling and automatic fallback support.
    """

    def __init__(self, config: ProviderConfig):
        super().__init__(config)
        self.fallbacks = config.fallbacks or []

    def supports_native_tools(self) -> bool:
        return True

    def _prepare_messages(self, messages: List[Dict]) -> List[Dict]:
        cleaned = []
        for msg in messages:
            item = {}
            for k in ["role", "content", "name", "tool_calls", "tool_call_id"]:
                if k in msg:
                    val = msg[k]
                    if val is not None:
                        if k == "tool_calls" and isinstance(val, list) and len(val) == 0:
                            continue
                        item[k] = val
            if item.get("role") == "assistant":
                if ("content" not in item or item["content"] is None or item["content"] == "") and "tool_calls" not in item:
                    continue
            elif item.get("role") in ["user", "system", "tool"]:
                if "content" not in item or item["content"] is None:
                    item["content"] = ""
            if item:
                cleaned.append(item)
        return cleaned

    def chat_completion(
        self,
        messages: List[Dict],
        tools: Optional[List[Dict]] = None,
        stream: bool = False,
    ) -> Any:
        try:
            import litellm
            litellm.telemetry = False
            litellm.drop_params = True
        except ImportError:
            raise RuntimeError(
                "litellm package is not installed. Run `pip install litellm` to use LiteLLMProvider."
            )

        kwargs: Dict[str, Any] = {
            "model": self.config.model,
            "messages": self._prepare_messages(messages),
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "stream": stream,
        }
        if self.config.api_key:
            kwargs["api_key"] = self.config.api_key
        if self.config.base_url:
            kwargs["api_base"] = self.config.base_url
        if tools:
            kwargs["tools"] = tools
        if self.fallbacks:
            kwargs["fallbacks"] = self.fallbacks

        return litellm.completion(**kwargs)

    def stream_chat_completion(
        self,
        messages: List[Dict],
        tools: Optional[List[Dict]] = None,
    ) -> Generator[str, None, None]:
        response = self.chat_completion(messages, tools=tools, stream=True)
        for chunk in response:
            if hasattr(chunk, "choices") and chunk.choices:
                delta = chunk.choices[0].delta
                if hasattr(delta, "content") and delta.content:
                    yield delta.content

    def parse_tool_calls(self, response: Any) -> List[ToolCall]:
        tool_calls: List[ToolCall] = []
        if not response or not hasattr(response, "choices") or not response.choices:
            return tool_calls

        message = response.choices[0].message
        raw_tool_calls = getattr(message, "tool_calls", None)
        if not raw_tool_calls:
            return tool_calls

        for tc in raw_tool_calls:
            try:
                tc_id = getattr(tc, "id", "") or (tc.get("id") if isinstance(tc, dict) else "")
                func = getattr(tc, "function", None) or (tc.get("function") if isinstance(tc, dict) else None)
                if func is None:
                    continue
                name = getattr(func, "name", "") or (func.get("name") if isinstance(func, dict) else "")
                args_raw = getattr(func, "arguments", "{}") or (func.get("arguments") if isinstance(func, dict) else "{}")
                args = json.loads(args_raw) if isinstance(args_raw, str) else (args_raw or {})
                tool_calls.append(ToolCall(name=name, args=args, call_id=tc_id))
            except Exception:
                pass

        return tool_calls

    def format_tool_result(self, result: ToolResult) -> Dict[str, Any]:
        return {
            "role": "tool",
            "tool_call_id": result.call_id or "call_0",
            "content": result.content,
        }

    def extract_text(self, response: Any) -> str:
        if not response or not hasattr(response, "choices") or not response.choices:
            return ""
        message = response.choices[0].message
        content = getattr(message, "content", "")
        return content or ""


# ---------------------------------------------------------------------------
# Provider factory
# ---------------------------------------------------------------------------

def get_provider(config: ProviderConfig) -> BaseProvider:
    if config.provider == "anthropic":
        return AnthropicProvider(config)
    if config.provider == "litellm":
        return LiteLLMProvider(config)
    # All others use OpenAI-compatible endpoint
    return OpenAICompatProvider(config)


# ---------------------------------------------------------------------------
# Text-based tool call extraction (fallback for MiniMax / Ollama)
# Mirrors Fincept's try_extract_and_execute_text_tool_calls() — 3 patterns
# ---------------------------------------------------------------------------

import re as _re

_PATTERNS = [
    # Pattern 1: ```tool_call\n{...}\n```
    _re.compile(r"```tool_call\s*\n(\{.*?\})\s*\n```", _re.DOTALL),
    # Pattern 2: <tool_call>...</tool_call>
    _re.compile(r"<tool_call>(.*?)</tool_call>", _re.DOTALL),
    # Pattern 3: [TOOL: name] {args}
    _re.compile(r"\[TOOL:\s*(\w+)\]\s*(\{.*?\})", _re.DOTALL),
]


def extract_text_tool_calls(text: str) -> List[ToolCall]:
    """
    Parse text response for embedded tool call patterns.
    Returns list of ToolCall objects found.
    """
    calls: List[ToolCall] = []

    # Patterns 1 & 2: JSON blob with "name" and "args" keys
    for pat in _PATTERNS[:2]:
        for m in pat.finditer(text):
            try:
                blob = json.loads(m.group(1).strip())
                name = blob.get("name") or blob.get("tool") or blob.get("function")
                args = blob.get("args") or blob.get("arguments") or blob.get("parameters") or {}
                if name:
                    calls.append(ToolCall(name=name, args=args))
            except Exception:
                pass

    # Pattern 3: [TOOL: name] {args}
    for m in _PATTERNS[2].finditer(text):
        try:
            name = m.group(1).strip()
            args = json.loads(m.group(2).strip())
            calls.append(ToolCall(name=name, args=args))
        except Exception:
            pass

    return calls
