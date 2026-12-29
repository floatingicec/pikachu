# -*- coding: utf-8 -*-
"""
mcp_client.py — Waitress-Safe Synchronous MCP Client Loader for Pikachu Copilot.

Supports both HTTP JSON-RPC (httpx) and stdio (subprocess + daemon reader queue)
MCP servers configured in config/mcp_servers.json. No async event loops per request,
no direct Bloomberg imports, and strict per-server failure cooldowns.
"""

from __future__ import annotations

import atexit
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Set

import httpx
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from src.core.config import PROJECT_ROOT
from src.core.tool_schema import json_schema_to_pydantic

logger = logging.getLogger(__name__)

DEFAULT_MCP_CONFIG_PATH = PROJECT_ROOT / "config" / "mcp_servers.json"
MCP_PROTOCOL_VERSION = "2024-11-05"
_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_env_value(value: str) -> str:
    """Expand ${VAR_NAME} placeholders using process environment variables."""
    return _ENV_PATTERN.sub(lambda match: os.getenv(match.group(1), ""), str(value))


def _extract_mcp_text(result: Any) -> str:
    """Join MCP content[*].text blocks into a plain string."""
    if not isinstance(result, dict):
        return str(result)
    blocks = result.get("content")
    if not isinstance(blocks, list):
        return json.dumps(result, ensure_ascii=False)
    parts: List[str] = []
    for block in blocks:
        if isinstance(block, dict):
            if block.get("text") is not None:
                parts.append(str(block["text"]))
            else:
                parts.append(json.dumps(block, ensure_ascii=False))
        else:
            parts.append(str(block))
    text = "\n".join(parts)
    if result.get("isError"):
        return f"MCP Tool Error: {text}"
    return text


class MCPServerConfig(BaseModel):
    """Configuration schema for an external MCP server entry."""

    name: str
    enabled: bool = False
    transport: Literal["http", "stdio"] = "http"
    url: str = ""
    command: List[str] = Field(default_factory=list)
    cwd: Optional[str] = None
    env: Dict[str, str] = Field(default_factory=dict)
    headers: Dict[str, str] = Field(default_factory=dict)
    prefix: str = ""
    timeout_seconds: float = 20.0
    allow_tools: List[str] = Field(default_factory=list)
    deny_tools: List[str] = Field(default_factory=list)


@dataclass(frozen=True)
class MCPToolSpec:
    """Normalized metadata for a discovered remote MCP tool."""

    server_name: str
    remote_name: str
    local_name: str
    description: str
    input_schema: Dict[str, Any]


class HTTPMCPClient:
    """Synchronous JSON-RPC 2.0 MCP client over HTTP with cooldown circuit breaker."""

    def __init__(
        self,
        config: MCPServerConfig,
        *,
        http_post: Optional[Callable[..., Any]] = None,
        cooldown_seconds: float = 60.0,
    ) -> None:
        self.config = config
        self._http_post = http_post or httpx.post
        self._cooldown_seconds = max(1.0, float(cooldown_seconds))
        self._headers: Dict[str, str] = {
            "Content-Type": "application/json",
            **{k: _expand_env_value(v) for k, v in config.headers.items()},
        }
        self._lock = threading.Lock()
        self._next_id = 0
        self._initialized = False
        self._cooldown_until = 0.0

    def _next_req_id(self) -> int:
        with self._lock:
            self._next_id += 1
            return self._next_id

    def _check_cooldown(self) -> None:
        remaining = self._cooldown_until - time.monotonic()
        if remaining > 0:
            raise RuntimeError(
                f"MCP server '{self.config.name}' in cooldown ({remaining:.1f}s remaining)."
            )

    def _trip_cooldown(self, exc: Exception) -> None:
        self._cooldown_until = time.monotonic() + self._cooldown_seconds
        self._initialized = False
        logger.warning("MCP HTTP server '%s' failed (%s); cooling down %.0fs", self.config.name, exc, self._cooldown_seconds)

    def _rpc(self, method: str, params: Optional[Dict[str, Any]] = None, *, is_notification: bool = False) -> Any:
        self._check_cooldown()
        if not self.config.url:
            raise RuntimeError(f"MCP HTTP server '{self.config.name}' has no url configured.")
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if not is_notification:
            payload["id"] = self._next_req_id()
        if params is not None:
            payload["params"] = params
        try:
            resp = self._http_post(
                self.config.url,
                headers=self._headers,
                json=payload,
                timeout=max(1.0, float(self.config.timeout_seconds)),
            )
        except Exception as exc:
            self._trip_cooldown(exc)
            raise RuntimeError(f"MCP HTTP request failed for '{self.config.name}': {exc}") from exc
        if is_notification:
            return None
        status = int(getattr(resp, "status_code", 0) or 0)
        if status < 200 or status >= 300:
            err = RuntimeError(f"MCP HTTP {status} from '{self.config.name}': {str(getattr(resp, 'text', ''))[:200]}")
            self._trip_cooldown(err)
            raise err
        data = resp.json()
        if isinstance(data, dict) and data.get("error"):
            msg = data["error"].get("message", str(data["error"]))
            raise RuntimeError(f"MCP error from '{self.config.name}': {msg}")
        return data.get("result") if isinstance(data, dict) else data

    def ensure_initialized(self) -> None:
        if self._initialized:
            return
        self._rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pikachu-copilot", "version": "1.0.0"},
            },
        )
        self._rpc("notifications/initialized", is_notification=True)
        self._initialized = True

    def list_tools(self) -> List[Dict[str, Any]]:
        self.ensure_initialized()
        result = self._rpc("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else []
        return [t for t in (tools or []) if isinstance(t, dict) and t.get("name")]

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        self.ensure_initialized()
        result = self._rpc("tools/call", {"name": name, "arguments": dict(arguments or {})})
        return _extract_mcp_text(result)

    def close(self) -> None:
        self._initialized = False


class StdioMCPClient:
    """Windows-safe synchronous JSON-RPC 2.0 MCP client over subprocess stdio."""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._stdout_queue: queue.Queue[Optional[str]] = queue.Queue()
        self._next_id = 0
        self._initialized = False
        atexit.register(self.close)

    def _start_process(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        if not self.config.command:
            raise RuntimeError(f"MCP stdio server '{self.config.name}' has empty command.")
        merged_env = dict(os.environ)
        for key, val in self.config.env.items():
            merged_env[key] = _expand_env_value(val)
        cwd_path = str((PROJECT_ROOT / self.config.cwd).resolve()) if self.config.cwd else str(PROJECT_ROOT)
        self._stdout_queue = queue.Queue()
        self._proc = subprocess.Popen(
            list(self.config.command),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=cwd_path,
            env=merged_env,
            bufsize=1,
        )
        threading.Thread(target=self._pump_stdout, args=(self._proc,), daemon=True).start()
        threading.Thread(target=self._drain_stderr, args=(self._proc,), daemon=True).start()

    def _pump_stdout(self, proc: subprocess.Popen[str]) -> None:
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    self._stdout_queue.put(line)
        finally:
            self._stdout_queue.put(None)

    def _drain_stderr(self, proc: subprocess.Popen[str]) -> None:
        if proc.stderr is None:
            return
        for line in proc.stderr:
            stripped = line.strip()
            if stripped:
                logger.debug("MCP[%s] stderr: %s", self.config.name, stripped)

    def _read_response_for_id(self, req_id: int) -> Any:
        deadline = time.monotonic() + max(1.0, float(self.config.timeout_seconds))
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"MCP stdio server '{self.config.name}' timed out waiting for id={req_id}.")
            try:
                raw_line = self._stdout_queue.get(timeout=remaining)
            except queue.Empty as exc:
                raise TimeoutError(f"MCP stdio server '{self.config.name}' timed out.") from exc
            if raw_line is None:
                raise RuntimeError(f"MCP stdio server '{self.config.name}' closed stdout unexpectedly.")
            text = raw_line.strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except json.JSONDecodeError:
                logger.debug("MCP[%s] ignored non-JSON stdout line: %s", self.config.name, text[:120])
                continue
            if isinstance(msg, dict) and msg.get("id") == req_id:
                if msg.get("error"):
                    err_msg = msg["error"].get("message", str(msg["error"]))
                    raise RuntimeError(f"MCP error from '{self.config.name}': {err_msg}")
                return msg.get("result")

    def _rpc_locked(self, method: str, params: Optional[Dict[str, Any]] = None, *, is_notification: bool = False) -> Any:
        self._start_process()
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise RuntimeError(f"MCP stdio process unavailable for '{self.config.name}'.")
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        req_id: Optional[int] = None
        if not is_notification:
            self._next_id += 1
            req_id = self._next_id
            payload["id"] = req_id
        if params is not None:
            payload["params"] = params
        proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        if is_notification or req_id is None:
            return None
        return self._read_response_for_id(req_id)

    def ensure_initialized(self) -> None:
        if self._initialized and self._proc is not None and self._proc.poll() is None:
            return
        self._rpc_locked(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pikachu-copilot", "version": "1.0.0"},
            },
        )
        self._rpc_locked("notifications/initialized", is_notification=True)
        self._initialized = True

    def list_tools(self) -> List[Dict[str, Any]]:
        with self._lock:
            self.ensure_initialized()
            result = self._rpc_locked("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else []
        return [t for t in (tools or []) if isinstance(t, dict) and t.get("name")]

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        with self._lock:
            self.ensure_initialized()
            result = self._rpc_locked("tools/call", {"name": name, "arguments": dict(arguments or {})})
        return _extract_mcp_text(result)

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._initialized = False
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass


def _default_client_factory(config: MCPServerConfig):
    if config.transport == "stdio":
        return StdioMCPClient(config)
    return HTTPMCPClient(config)


class MCPClientManager:
    """Loads MCP server configs, caches discovered tools, and exposes LangChain StructuredTools."""

    def __init__(
        self,
        config_path: Optional[Path] = None,
        *,
        cache_ttl: float = 300.0,
        client_factory: Optional[Callable[[MCPServerConfig], Any]] = None,
    ) -> None:
        self.config_path = Path(config_path) if config_path is not None else DEFAULT_MCP_CONFIG_PATH
        self._cache_ttl = max(0.0, float(cache_ttl))
        self._client_factory = client_factory or _default_client_factory
        self._lock = threading.Lock()
        self._clients: Dict[str, Any] = {}
        self._tool_cache: Dict[str, tuple[float, List[MCPToolSpec]]] = {}

    def load_configs(self) -> List[MCPServerConfig]:
        if not self.config_path.is_file():
            return []
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to parse MCP config at %s: %s", self.config_path, exc)
            return []
        entries = raw.get("servers", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        configs: List[MCPServerConfig] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                configs.append(MCPServerConfig.model_validate(entry))
            except Exception as exc:
                logger.warning("Skipping invalid MCP server config %r: %s", entry.get("name"), exc)
        return configs

    def _get_or_create_client(self, cfg: MCPServerConfig):
        with self._lock:
            client = self._clients.get(cfg.name)
            if client is None:
                client = self._client_factory(cfg)
                self._clients[cfg.name] = client
            return client

    @staticmethod
    def _filter_and_prefix(cfg: MCPServerConfig, raw_tools: Sequence[Dict[str, Any]]) -> List[MCPToolSpec]:
        allow = set(cfg.allow_tools)
        deny = set(cfg.deny_tools)
        specs: List[MCPToolSpec] = []
        for item in raw_tools:
            remote_name = str(item.get("name") or "").strip()
            if not remote_name:
                continue
            if allow and remote_name not in allow:
                continue
            if remote_name in deny:
                continue
            local_name = f"{cfg.prefix}{remote_name}"
            schema = item.get("inputSchema") if isinstance(item.get("inputSchema"), dict) else {"type": "object", "properties": {}}
            specs.append(
                MCPToolSpec(
                    server_name=cfg.name,
                    remote_name=remote_name,
                    local_name=local_name,
                    description=str(item.get("description") or f"MCP tool {remote_name} on {cfg.name}"),
                    input_schema=schema,
                )
            )
        return specs

    def discover_tools(self, *, force_refresh: bool = False) -> List[MCPToolSpec]:
        now = time.monotonic()
        discovered: List[MCPToolSpec] = []
        for cfg in self.load_configs():
            if not cfg.enabled:
                continue
            with self._lock:
                cached = self._tool_cache.get(cfg.name)
            if cached is not None and not force_refresh and (now - cached[0]) <= self._cache_ttl:
                discovered.extend(cached[1])
                continue
            try:
                raw_tools = self._get_or_create_client(cfg).list_tools()
                specs = self._filter_and_prefix(cfg, raw_tools)
                with self._lock:
                    self._tool_cache[cfg.name] = (now, specs)
                discovered.extend(specs)
            except Exception as exc:
                logger.warning("Skipping unreachable MCP server '%s': %s", cfg.name, exc)
        return discovered

    def call_tool(self, server_name: str, remote_name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        with self._lock:
            client = self._clients.get(server_name)
        if client is None:
            cfg = next((c for c in self.load_configs() if c.name == server_name and c.enabled), None)
            if cfg is None:
                return f"DataStatus.UNAVAILABLE: MCP server '{server_name}' is not enabled."
            client = self._get_or_create_client(cfg)
        try:
            return client.call_tool(remote_name, arguments or {})
        except Exception as exc:
            return f"DataStatus.UNAVAILABLE: MCP tool '{server_name}.{remote_name}' failed: {exc}"

    def load_langchain_tools(self, existing_names: Optional[Set[str]] = None) -> List[StructuredTool]:
        seen: Set[str] = set(existing_names or ())
        lc_tools: List[StructuredTool] = []
        for spec in self.discover_tools():
            if spec.local_name in seen:
                logger.debug("Skipping colliding MCP tool '%s' from '%s'", spec.local_name, spec.server_name)
                continue
            seen.add(spec.local_name)
            args_schema = json_schema_to_pydantic(spec.local_name, spec.input_schema)

            def _make_handler(srv: str, rname: str):
                def _invoke(**kwargs: Any) -> str:
                    cleaned = {k: v for k, v in kwargs.items() if v is not None}
                    return self.call_tool(srv, rname, cleaned)
                return _invoke

            lc_tools.append(
                StructuredTool.from_function(
                    func=_make_handler(spec.server_name, spec.remote_name),
                    name=spec.local_name,
                    description=spec.description,
                    args_schema=args_schema,
                )
            )
        return lc_tools

    def close_all(self) -> None:
        with self._lock:
            clients = list(self._clients.values())
            self._clients.clear()
            self._tool_cache.clear()
        for client in clients:
            try:
                client.close()
            except Exception:
                pass


_MANAGER_LOCK = threading.Lock()
_DEFAULT_MANAGER: Optional[MCPClientManager] = None


def get_mcp_client_manager() -> MCPClientManager:
    """Return the process-wide singleton MCPClientManager."""
    global _DEFAULT_MANAGER
    with _MANAGER_LOCK:
        if _DEFAULT_MANAGER is None:
            _DEFAULT_MANAGER = MCPClientManager()
            atexit.register(_DEFAULT_MANAGER.close_all)
        return _DEFAULT_MANAGER


__all__ = [
    "DEFAULT_MCP_CONFIG_PATH",
    "HTTPMCPClient",
    "MCPClientManager",
    "MCPServerConfig",
    "MCPToolSpec",
    "StdioMCPClient",
    "get_mcp_client_manager",
]
