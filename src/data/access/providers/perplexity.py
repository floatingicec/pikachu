# -*- coding: utf-8 -*-
"""Governed Perplexity Sonar web-intelligence provider for UnifiedDAO."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import logging
import os
import threading
import time
from typing import Any, Callable, Optional, Sequence

import httpx

from .base import (
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

logger = logging.getLogger(__name__)

PERPLEXITY_DEFAULT_BASE_URL = "https://api.perplexity.ai"
PERPLEXITY_ALLOWED_MODELS: tuple[str, ...] = (
    "sonar",
    "sonar-pro",
    "sonar-reasoning-pro",
    "sonar-deep-research",
)
PERPLEXITY_RECENCY_FILTERS: tuple[str, ...] = ("hour", "day", "week", "month", "year")
_MAX_QUERY_CHARS = 2000


@dataclass(frozen=True)
class PerplexitySearchResult:
    """Structured live web-search synthesis returned by Perplexity Sonar."""

    query: str
    model: str
    answer: str
    citations: tuple[str, ...]
    retrieved_at: datetime
    cached: bool = False


def _extract_citations(payload: dict[str, Any]) -> tuple[str, ...]:
    """Extract deduplicated citation URLs from Perplexity JSON payloads."""
    raw = payload.get("citations")
    urls: list[str] = []
    if isinstance(raw, list):
        urls.extend(str(item).strip() for item in raw if str(item).strip())
    if not urls and isinstance(payload.get("search_results"), list):
        for item in payload["search_results"]:
            if isinstance(item, dict) and item.get("url"):
                urls.append(str(item["url"]).strip())
    return tuple(dict.fromkeys(urls))


def _build_request_payload(
    query: str,
    model: str,
    recency: Optional[str],
    domains: Sequence[str],
) -> dict[str, Any]:
    """Construct the OpenAI-compatible Perplexity Sonar request body."""
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a concise macro & financial research assistant. "
                    "Provide factual, dated, well-cited findings."
                ),
            },
            {"role": "user", "content": query},
        ],
        "temperature": 0.1,
    }
    if recency:
        body["search_recency_filter"] = recency
    if domains:
        body["search_domain_filter"] = list(domains)
    return body


def _parse_response_payload(
    payload: Any,
    *,
    query: str,
    model: str,
) -> PerplexitySearchResult:
    """Validate and convert a raw Perplexity JSON response into PerplexitySearchResult."""
    if not isinstance(payload, dict):
        raise ProviderResponseError("Perplexity returned a non-object JSON payload.")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderResponseError("Perplexity response missing choices.")
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    content = str(message.get("content") or "").strip()
    if not content:
        raise ProviderResponseError("Perplexity returned an empty answer.")
    return PerplexitySearchResult(
        query=query,
        model=model,
        answer=content,
        citations=_extract_citations(payload),
        retrieved_at=datetime.now(timezone.utc),
        cached=False,
    )


class PerplexityWebProvider:
    """Bounded, cached, zero-mock client for Perplexity's Sonar REST API."""

    name = "perplexity"

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 25.0,
        max_cache_entries: int = 256,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = (base_url or "").strip() or PERPLEXITY_DEFAULT_BASE_URL
        self._timeout = max(1.0, float(timeout))
        self._max_cache_entries = max(1, int(max_cache_entries))
        self._http_post = http_post or httpx.post
        self._lock = threading.Lock()
        self._cache: dict[tuple[Any, ...], tuple[float, PerplexitySearchResult]] = {}

    def _resolve_api_key(self) -> str:
        if self._api_key is not None:
            return self._api_key.strip()
        return (os.getenv("PERPLEXITY_API_KEY") or "").strip()

    def _resolve_base_url(self) -> str:
        env_url = (os.getenv("PERPLEXITY_BASE_URL") or "").strip()
        base = env_url if (env_url and self._base_url == PERPLEXITY_DEFAULT_BASE_URL) else self._base_url
        return base.rstrip("/")

    def _cache_get(self, key: tuple[Any, ...], ttl: int) -> Optional[PerplexitySearchResult]:
        if ttl <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            stored_at, result = entry
            if (now - stored_at) > ttl:
                self._cache.pop(key, None)
                return None
            return replace(result, cached=True)

    def _cache_put(self, key: tuple[Any, ...], result: PerplexitySearchResult) -> None:
        now = time.monotonic()
        with self._lock:
            if key in self._cache:
                self._cache.pop(key, None)
            self._cache[key] = (now, result)
            while len(self._cache) > self._max_cache_entries:
                oldest_key = next(iter(self._cache))
                self._cache.pop(oldest_key, None)

    def search(
        self,
        query: str,
        *,
        model: str = "sonar-pro",
        recency: Optional[str] = "week",
        domains: Optional[Sequence[str]] = None,
        allow_live: bool = True,
        cache_ttl: int = 900,
    ) -> PerplexitySearchResult:
        """Execute a cached, bounded Perplexity Sonar query (fails closed if unconfigured)."""
        clean_query = str(query or "").strip()
        if not clean_query:
            raise ValueError("Perplexity search query must not be empty.")
        clean_query = clean_query[:_MAX_QUERY_CHARS]

        eff_model = str(model or "sonar-pro").strip()
        if eff_model not in PERPLEXITY_ALLOWED_MODELS:
            eff_model = "sonar-pro"
        rec_raw = str(recency).strip().lower() if recency else ""
        eff_recency = rec_raw if rec_raw in PERPLEXITY_RECENCY_FILTERS else None
        eff_domains = tuple(
            str(d).strip().lower() for d in (domains or ()) if str(d).strip()
        )

        cache_key = (clean_query, eff_model, eff_recency, eff_domains)
        cached = self._cache_get(cache_key, cache_ttl)
        if cached is not None:
            return cached

        if not allow_live:
            raise ProviderUnavailableError(
                "Live Perplexity web search disabled and no fresh cache hit."
            )

        api_key = self._resolve_api_key()
        if not api_key:
            raise ProviderUnavailableError(
                "PERPLEXITY_API_KEY is not configured in .env."
            )

        url = f"{self._resolve_base_url()}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "Pikachu-Quant/1.0",
        }
        body = _build_request_payload(clean_query, eff_model, eff_recency, eff_domains)
        try:
            resp = self._http_post(url, headers=headers, json=body, timeout=self._timeout)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"Perplexity request timed out: {exc}") from exc
        except (OSError, httpx.HTTPError) as exc:
            raise ProviderUnavailableError(f"Perplexity network error: {exc}") from exc

        status_code = int(getattr(resp, "status_code", 0) or 0)
        if status_code < 200 or status_code >= 300:
            snippet = str(getattr(resp, "text", "") or "")[:200]
            raise ProviderResponseError(
                f"Perplexity API returned HTTP {status_code}: {snippet}"
            )
        try:
            payload = resp.json()
        except Exception as exc:
            raise ProviderResponseError(f"Perplexity returned invalid JSON: {exc}") from exc

        result = _parse_response_payload(payload, query=clean_query, model=eff_model)
        self._cache_put(cache_key, result)
        return result


_PROVIDER_LOCK = threading.Lock()
_DEFAULT_PROVIDER: Optional[PerplexityWebProvider] = None


def get_perplexity_provider() -> PerplexityWebProvider:
    """Return the process-wide singleton PerplexityWebProvider."""
    global _DEFAULT_PROVIDER
    with _PROVIDER_LOCK:
        if _DEFAULT_PROVIDER is None:
            _DEFAULT_PROVIDER = PerplexityWebProvider()
        return _DEFAULT_PROVIDER


__all__ = [
    "PERPLEXITY_ALLOWED_MODELS",
    "PERPLEXITY_DEFAULT_BASE_URL",
    "PERPLEXITY_RECENCY_FILTERS",
    "PerplexitySearchResult",
    "PerplexityWebProvider",
    "get_perplexity_provider",
]
