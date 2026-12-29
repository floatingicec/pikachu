# -*- coding: utf-8 -*-
"""
mcp_server.py — DAO-First Read-Only Model Context Protocol (MCP) Server.

Implements JSON-RPC 2.0 MCP (2024-11-05) over both stdio and loopback Flask HTTP
using only standard library + already-installed pydantic/flask. Exposes strictly
read-only UnifiedDAO, Research RAG, Perplexity Web, Backtest, and Quant tools.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any, Dict, List, Optional

from src.core.llm_tools import ToolRegistry, get_registry
from src.data import unified_dao

logger = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2024-11-05"
MCP_SERVER_NAME = "pikachu-quant-mcp"
MCP_SERVER_VERSION = "1.0.0"

READ_ONLY_MCP_TOOLS: frozenset[str] = frozenset({
    "load_series",
    "get_fx_rate",
    "get_latest_quotes",
    "get_reference_data",
    "fetch_economics",
    "list_tables",
    "query_db",
    "search_research_rag",
    "get_macro_themes",
    "web_research_perplexity",
    "run_backtest",
    "run_signal_radar",
    "price_option",
    "run_event_study",
    "discover_capabilities",
    "invoke_capability",
})

_RESOURCES: tuple[dict[str, str], ...] = (
    {
        "uri": "pikachu://dao/tools",
        "name": "Pikachu Read-Only MCP Tool Catalog",
        "description": "JSON catalog of all allowlisted DAO/RAG/Backtest/Quant MCP tools.",
        "mimeType": "application/json",
    },
    {
        "uri": "pikachu://dao/databases",
        "name": "UnifiedDAO Databases & Tables",
        "description": "Live inventory of governed databases and tables via UnifiedDAO.",
        "mimeType": "application/json",
    },
    {
        "uri": "pikachu://research/macro-themes",
        "name": "Rolling 10-Day Macro Themes",
        "description": "Recent institutional sell-side macro themes from Research RAG.",
        "mimeType": "application/json",
    },
    {
        "uri": "pikachu://capabilities/catalog",
        "name": "Pikachu Quant Capability Catalog",
        "description": "JSON catalog of all read-only DAO-first quant engines callable via invoke_capability.",
        "mimeType": "application/json",
    },
)


def _rpc_ok(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_err(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _read_databases_payload() -> dict[str, Any]:
    try:
        dbs = list(unified_dao.admin.databases().require_usable())
        mapping: dict[str, list[str]] = {}
        for db in dbs:
            mapping[db] = list(unified_dao.admin.tables(db).require_usable())
        return {"status": "VALID", "databases": mapping}
    except Exception as exc:
        return {"status": "UNAVAILABLE", "error": str(exc), "databases": {}}


def _read_macro_themes_payload() -> dict[str, Any]:
    try:
        res = unified_dao.research.macro_themes(window_days=10, limit=20)
        status = str(getattr(getattr(res, "status", "UNKNOWN"), "value", getattr(res, "status", "UNKNOWN")))
        df = getattr(res, "data", None)
        if df is None or getattr(df, "empty", True):
            return {"status": "UNAVAILABLE", "themes": []}
        return {"status": status, "themes": df.to_dict(orient="records")}
    except Exception as exc:
        return {"status": "UNAVAILABLE", "error": str(exc), "themes": []}


class PikachuMCPServer:
    """Strictly read-only MCP server backed by UnifiedDAO & ToolRegistry."""

    def __init__(
        self,
        registry: Optional[ToolRegistry] = None,
        allowlist: Optional[frozenset[str]] = None,
    ) -> None:
        self._registry = registry if registry is not None else get_registry()
        self._allowlist = frozenset(allowlist) if allowlist is not None else READ_ONLY_MCP_TOOLS

    def list_tools(self) -> List[Dict[str, Any]]:
        """Return allowlisted read-only tool descriptors sorted by name."""
        items: List[Dict[str, Any]] = []
        for t_def in sorted(self._registry.get_all(), key=lambda t: t.name):
            if t_def.name not in self._allowlist:
                continue
            items.append({
                "name": t_def.name,
                "description": t_def.description,
                "inputSchema": dict(t_def.parameters or {"type": "object", "properties": {}}),
            })
        return items

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Execute an allowlisted read-only tool and return MCP content blocks."""
        clean_name = str(name or "").strip()
        if clean_name not in self._allowlist:
            raise ValueError(f"Tool '{clean_name}' is not allowed on read-only MCP server.")
        tool_def = self._registry.get(clean_name)
        if tool_def is None:
            raise ValueError(f"Tool '{clean_name}' is not registered.")
        args = dict(arguments) if isinstance(arguments, dict) else {}
        try:
            output = tool_def.handler(args)
            return {
                "content": [{"type": "text", "text": str(output)}],
                "isError": False,
            }
        except Exception as exc:
            logger.exception("MCP tool '%s' execution error", clean_name)
            return {
                "content": [{"type": "text", "text": f"Error: {exc}"}],
                "isError": True,
            }

    def list_resources(self) -> List[Dict[str, str]]:
        """Return metadata for read-only MCP resources."""
        return [dict(item) for item in _RESOURCES]

    def read_resource(self, uri: str) -> Dict[str, Any]:
        """Read a supported MCP resource URI and return JSON text content."""
        clean_uri = str(uri or "").strip()
        if clean_uri == "pikachu://dao/tools":
            payload: Any = self.list_tools()
        elif clean_uri == "pikachu://dao/databases":
            payload = _read_databases_payload()
        elif clean_uri == "pikachu://research/macro-themes":
            payload = _read_macro_themes_payload()
        elif clean_uri == "pikachu://capabilities/catalog":
            from src.core.capabilities import get_capability_registry

            payload = [spec.to_metadata() for spec in get_capability_registry().list_all(read_only_only=True)]
        else:
            raise KeyError(f"Unknown MCP resource URI: '{clean_uri}'")
        return {
            "contents": [{
                "uri": clean_uri,
                "mimeType": "application/json",
                "text": json.dumps(payload, default=str, ensure_ascii=False),
            }]
        }

    def _dispatch_method(self, method: str, params: Dict[str, Any]) -> Any:
        if method == "initialize":
            return {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": MCP_SERVER_NAME, "version": MCP_SERVER_VERSION},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.list_tools()}
        if method == "tools/call":
            return self.call_tool(params.get("name", ""), params.get("arguments"))
        if method == "resources/list":
            return {"resources": self.list_resources()}
        if method == "resources/read":
            return self.read_resource(params.get("uri", ""))
        raise LookupError(f"Method not found: {method}")

    def handle_request(self, payload: Any) -> Optional[Dict[str, Any]]:
        """Handle a single parsed JSON-RPC 2.0 MCP request dict."""
        if not isinstance(payload, dict):
            return _rpc_err(None, -32600, "Invalid Request: expected JSON object.")
        req_id = payload.get("id")
        method = payload.get("method")
        if not isinstance(method, str) or not method.strip():
            return _rpc_err(req_id, -32600, "Invalid Request: missing method string.")
        if method == "notifications/initialized" or (req_id is None and method.startswith("notifications/")):
            return None
        raw_params = payload.get("params")
        params = raw_params if isinstance(raw_params, dict) else {}
        try:
            result = self._dispatch_method(method, params)
            return _rpc_ok(req_id, result)
        except (ValueError, KeyError, TypeError) as exc:
            return _rpc_err(req_id, -32602, str(exc))
        except LookupError as exc:
            return _rpc_err(req_id, -32601, str(exc))
        except Exception as exc:
            logger.exception("Unhandled MCP error on method '%s'", method)
            return _rpc_err(req_id, -32603, f"Internal error: {exc}")

    def handle_raw_line(self, line: str) -> Optional[str]:
        """Parse a single NDJSON line and return serialized JSON-RPC response or None."""
        text = str(line or "").strip()
        if not text:
            return None
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            return json.dumps(_rpc_err(None, -32700, f"Parse error: {exc}"), ensure_ascii=False)
        resp = self.handle_request(payload)
        if resp is None:
            return None
        return json.dumps(resp, default=str, ensure_ascii=False)


def serve_stdio(
    server: Optional[PikachuMCPServer] = None,
    in_stream=None,
    out_stream=None,
) -> None:
    """Serve JSON-RPC 2.0 MCP over newline-delimited stdio streams."""
    srv = server if server is not None else PikachuMCPServer()
    reader = in_stream if in_stream is not None else sys.stdin
    writer = out_stream if out_stream is not None else sys.stdout
    for line in reader:
        out_line = srv.handle_raw_line(line)
        if out_line is not None:
            writer.write(out_line + "\n")
            writer.flush()


def create_mcp_http_app(server: Optional[PikachuMCPServer] = None):
    """Create a loopback-ready read-only Flask app exposing GET /health and POST /mcp."""
    from flask import Flask, jsonify, request

    srv = server if server is not None else PikachuMCPServer()
    flask_app = Flask(MCP_SERVER_NAME)

    @flask_app.route("/health", methods=["GET"])
    def _health():
        return jsonify({
            "status": "ok",
            "server": MCP_SERVER_NAME,
            "version": MCP_SERVER_VERSION,
            "protocol_version": MCP_PROTOCOL_VERSION,
            "read_only": True,
            "tool_count": len(srv.list_tools()),
            "resource_count": len(srv.list_resources()),
        })

    @flask_app.route("/mcp", methods=["POST"])
    def _mcp_endpoint():
        payload = request.get_json(silent=True)
        if payload is None:
            return jsonify(_rpc_err(None, -32700, "Parse error: invalid JSON body.")), 400
        if isinstance(payload, list):
            responses = [r for item in payload if (r := srv.handle_request(item)) is not None]
            return (jsonify(responses), 200) if responses else (jsonify({}), 202)
        resp = srv.handle_request(payload)
        if resp is None:
            return jsonify({}), 202
        return jsonify(resp), 200

    return flask_app


def build_official_mcp_server(server: Optional[PikachuMCPServer] = None):
    """Bind PikachuMCPServer onto the official `mcp` Python SDK when installed."""
    try:
        from mcp.server import Server
        from mcp import types as mcp_types
    except ImportError as exc:
        raise ImportError(
            "Official 'mcp' SDK is not installed. Use serve_stdio() / create_mcp_http_app() "
            "or install 'mcp' to use build_official_mcp_server()."
        ) from exc

    srv = server if server is not None else PikachuMCPServer()
    sdk_server = Server(MCP_SERVER_NAME)

    @sdk_server.list_tools()
    async def _list_tools():
        return [
            mcp_types.Tool(name=t["name"], description=t["description"], inputSchema=t["inputSchema"])
            for t in srv.list_tools()
        ]

    @sdk_server.call_tool()
    async def _call_tool(name: str, arguments: dict[str, Any]):
        res = srv.call_tool(name, arguments)
        return [mcp_types.TextContent(type="text", text=c["text"]) for c in res["content"]]

    @sdk_server.list_resources()
    async def _list_resources():
        return [mcp_types.Resource(**r) for r in srv.list_resources()]

    @sdk_server.read_resource()
    async def _read_resource(uri: str):
        res = srv.read_resource(str(uri))
        return res["contents"][0]["text"]

    return sdk_server


__all__ = [
    "MCP_PROTOCOL_VERSION",
    "MCP_SERVER_NAME",
    "MCP_SERVER_VERSION",
    "READ_ONLY_MCP_TOOLS",
    "PikachuMCPServer",
    "build_official_mcp_server",
    "create_mcp_http_app",
    "serve_stdio",
]
