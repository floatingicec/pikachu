# -*- coding: utf-8 -*-
"""TDD tests for DAO-first read-only pikachu-quant-mcp server and Waitress-safe MCP client loader."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace

from langchain_core.utils.function_calling import convert_to_openai_tool
import pytest


def test_mcp_modules_have_no_direct_bloomberg_or_dash_app_imports():
    """MCP server/client/launcher must never import Bloomberg directly or Dash app (stdout print side effect)."""
    forbidden = (
        "api_bloomberg",
        "import blpapi",
        "from blpapi",
        "import xbbg",
        "from xbbg",
        "src.dash_app.app",
        "import pikachu_dash",
    )
    for rel in ("src/gateway/mcp_server.py", "src/core/mcp_client.py", "run_mcp_server.py"):
        text = Path(rel).read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"Forbidden import {token!r} found in {rel}"


def test_mcp_server_jsonrpc_protocol_and_read_only_allowlist():
    """PikachuMCPServer speaks JSON-RPC 2.0 MCP, enforces read-only allowlist, and exposes 3 resources."""
    from src.gateway.mcp_server import (
        MCP_SERVER_NAME,
        READ_ONLY_MCP_TOOLS,
        PikachuMCPServer,
    )

    srv = PikachuMCPServer()

    # Initialize handshake
    init_resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp["id"] == 1
    result = init_resp["result"]
    assert result["serverInfo"]["name"] == MCP_SERVER_NAME
    assert "tools" in result["capabilities"]
    assert "resources" in result["capabilities"]
    assert "protocolVersion" in result

    # Notification returns None (no response)
    assert srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    # Ping
    assert srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}

    # Tools list matches read-only allowlist and excludes mutating/UI tools
    tools_resp = srv.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    tools = tools_resp["result"]["tools"]
    names = {t["name"] for t in tools}
    expected = {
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
    }
    assert expected.issubset(names)
    assert names == set(READ_ONLY_MCP_TOOLS)
    for banned in ("initiate_paper_trade", "navigate_to_tab", "list_tools"):
        assert banned not in names
    for t in tools:
        assert isinstance(t.get("inputSchema"), dict)

    # tools/call succeeds on price_option
    call_resp = srv.handle_request({
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {
            "name": "price_option",
            "arguments": {"spot": 1.1, "strike": 1.1, "expiry_days": 30, "vol": 0.08},
        },
    })
    assert call_resp["result"]["isError"] is False
    text_out = call_resp["result"]["content"][0]["text"]
    assert "Delta" in text_out

    # Mutating/unknown tool rejected with JSON-RPC -32602
    bad_tool = srv.handle_request({
        "jsonrpc": "2.0",
        "id": 5,
        "method": "tools/call",
        "params": {"name": "initiate_paper_trade", "arguments": {"pair": "USDJPY"}},
    })
    assert bad_tool["error"]["code"] == -32602

    # Handler exception caught cleanly with isError=True
    from src.core.llm_tools import ToolDefinition, ToolRegistry

    boom_reg = ToolRegistry()
    boom_reg.register(ToolDefinition(
        name="price_option",
        description="boom",
        parameters={"type": "object", "properties": {}},
        handler=lambda _a: (_ for _ in ()).throw(RuntimeError("engine exploded")),
    ))
    boom_srv = PikachuMCPServer(registry=boom_reg)
    boom_resp = boom_srv.handle_request({
        "jsonrpc": "2.0",
        "id": 6,
        "method": "tools/call",
        "params": {"name": "price_option", "arguments": {}},
    })
    assert boom_resp["result"]["isError"] is True
    assert "engine exploded" in boom_resp["result"]["content"][0]["text"]

    # Resources list & read
    res_list = srv.handle_request({"jsonrpc": "2.0", "id": 7, "method": "resources/list"})["result"]["resources"]
    uris = {r["uri"] for r in res_list}
    assert uris == {
        "pikachu://dao/tools",
        "pikachu://dao/databases",
        "pikachu://research/macro-themes",
        "pikachu://capabilities/catalog",
    }

    tools_res = srv.handle_request({
        "jsonrpc": "2.0",
        "id": 8,
        "method": "resources/read",
        "params": {"uri": "pikachu://dao/tools"},
    })
    parsed = json.loads(tools_res["result"]["contents"][0]["text"])
    assert isinstance(parsed, list) and len(parsed) == len(READ_ONLY_MCP_TOOLS)

    bad_uri = srv.handle_request({
        "jsonrpc": "2.0",
        "id": 9,
        "method": "resources/read",
        "params": {"uri": "pikachu://unknown/resource"},
    })
    assert bad_uri["error"]["code"] == -32602

    # Parse error & method not found
    parse_err = json.loads(srv.handle_raw_line("{not-json"))
    assert parse_err["error"]["code"] == -32700
    method_err = srv.handle_request({"jsonrpc": "2.0", "id": 10, "method": "nope/missing"})
    assert method_err["error"]["code"] == -32601


def test_mcp_http_flask_app_endpoints():
    """Loopback Flask HTTP endpoint exposes /health and POST /mcp while rejecting mutating HTTP verbs."""
    from src.gateway.mcp_server import MCP_SERVER_NAME, create_mcp_http_app

    app = create_mcp_http_app()
    client = app.test_client()

    health = client.get("/health")
    assert health.status_code == 200
    h_json = health.get_json()
    assert h_json["read_only"] is True
    assert h_json["server"] == MCP_SERVER_NAME

    init = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init.status_code == 200
    assert init.get_json()["result"]["serverInfo"]["name"] == MCP_SERVER_NAME

    lst = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert lst.status_code == 200
    assert len(lst.get_json()["result"]["tools"]) >= 14

    notif = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert notif.status_code == 202

    assert client.put("/mcp", json={}).status_code == 405
    assert client.delete("/mcp").status_code == 405


def test_http_mcp_client_circuit_breaker_and_manager(tmp_path, monkeypatch):
    """HTTPMCPClient roundtrips against Flask app, expands env vars, trips cooldown, and filters/prefixes tools."""
    from src.core.mcp_client import HTTPMCPClient, MCPClientManager, MCPServerConfig
    from src.gateway.mcp_server import create_mcp_http_app

    flask_client = create_mcp_http_app().test_client()

    def _test_post(url, *, headers, json, timeout):
        resp = flask_client.post("/mcp", json=json, headers=headers)
        return SimpleNamespace(status_code=resp.status_code, json=resp.get_json, text=resp.get_data(as_text=True))

    monkeypatch.setenv("TEST_MCP_TOKEN", "secret-xyz")
    cfg = MCPServerConfig(
        name="local_test",
        enabled=True,
        transport="http",
        url="http://127.0.0.1:8055/mcp",
        headers={"Authorization": "Bearer ${TEST_MCP_TOKEN}"},
        prefix="mcp_",
        allow_tools=["price_option", "get_latest_quotes"],
        deny_tools=["get_latest_quotes"],
    )
    client = HTTPMCPClient(cfg, http_post=_test_post)
    assert client._headers["Authorization"] == "Bearer secret-xyz"
    tools = client.list_tools()
    assert any(t["name"] == "price_option" for t in tools)
    out = client.call_tool("price_option", {"spot": 1.1, "strike": 1.1, "expiry_days": 30, "vol": 0.08})
    assert "Delta" in out

    # Circuit breaker opens on connection failure without spamming downstream
    fail_attempts = []

    def _fail_post(url, *, headers, json, timeout):
        fail_attempts.append(url)
        raise ConnectionError("refused")

    broken = HTTPMCPClient(MCPServerConfig(name="broken", enabled=True, url="http://127.0.0.1:9/mcp"), http_post=_fail_post, cooldown_seconds=60.0)
    with pytest.raises(RuntimeError):
        broken.list_tools()
    assert len(fail_attempts) == 1
    with pytest.raises(RuntimeError):
        broken.list_tools()
    assert len(fail_attempts) == 1  # Cooldown short-circuited

    # Manager loads JSON config, respects enabled/allow/deny/prefix, skips collisions, preserves real schemas
    cfg_file = tmp_path / "mcp_servers.json"
    cfg_file.write_text(
        json.dumps([
            {
                "name": "local_test",
                "enabled": True,
                "transport": "http",
                "url": "http://127.0.0.1:8055/mcp",
                "prefix": "ext_",
                "allow_tools": ["price_option", "get_latest_quotes"],
                "deny_tools": ["get_latest_quotes"],
            },
            {
                "name": "disabled_srv",
                "enabled": False,
                "transport": "http",
                "url": "http://127.0.0.1:9/mcp",
            },
        ]),
        encoding="utf-8",
    )
    mgr = MCPClientManager(config_path=cfg_file, client_factory=lambda c: HTTPMCPClient(c, http_post=_test_post))
    lc_tools = mgr.load_langchain_tools(existing_names=set())
    assert [t.name for t in lc_tools] == ["ext_price_option"]
    oa_schema = convert_to_openai_tool(lc_tools[0])["function"]["parameters"]
    assert "spot" in oa_schema["properties"]
    assert "kwargs" not in oa_schema["properties"]
    assert "Delta" in lc_tools[0].invoke({"spot": 1.1, "strike": 1.1, "expiry_days": 30, "vol": 0.08})

    # Collision skipping
    assert mgr.load_langchain_tools(existing_names={"ext_price_option"}) == []
    mgr.close_all()


def test_stdio_mcp_roundtrip_with_run_mcp_server():
    """Real Windows stdio subprocess handshake + list_tools + call_tool + clean termination."""
    from src.core.mcp_client import MCPServerConfig, StdioMCPClient

    script = str(Path("run_mcp_server.py").resolve())
    cfg = MCPServerConfig(
        name="stdio_smoke",
        enabled=True,
        transport="stdio",
        command=[sys.executable, script],
        timeout_seconds=25.0,
    )
    client = StdioMCPClient(cfg)
    try:
        tools = client.list_tools()
        names = {t["name"] for t in tools}
        assert {"search_research_rag", "get_latest_quotes", "price_option"}.issubset(names)
        assert "initiate_paper_trade" not in names

        text = client.call_tool("price_option", {"spot": 1.1, "strike": 1.1, "expiry_days": 30, "vol": 0.08})
        assert "Delta" in text
    finally:
        proc = client._proc
        client.close()
        if proc is not None:
            assert proc.poll() is not None


def test_copilot_graph_merges_external_mcp_tools(tmp_path, monkeypatch):
    """build_copilot_tools() cleanly merges external MCP tools without breaking built-in tools."""
    from src.core import copilot_graph, mcp_client
    from src.core.mcp_client import MCPClientManager, MCPToolSpec

    class _FakeMgr:
        def load_langchain_tools(self, existing_names=None):
            from langchain_core.tools import StructuredTool
            from src.core.tool_schema import json_schema_to_pydantic

            schema = json_schema_to_pydantic("ext_ask_peer", {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]})
            return [StructuredTool.from_function(func=lambda q: f"peer:{q}", name="ext_ask_peer", description="peer tool", args_schema=schema)]

    monkeypatch.setattr(mcp_client, "get_mcp_client_manager", lambda: _FakeMgr())
    tools = {t.name: t for t in copilot_graph.build_copilot_tools()}
    assert "configure_backtest_page" in tools
    assert "search_research_rag" in tools
    assert "ext_ask_peer" in tools
    assert tools["ext_ask_peer"].invoke({"q": "hi"}) == "peer:hi"

    # include_mcp=False skips external loader
    no_mcp = {t.name for t in copilot_graph.build_copilot_tools(include_mcp=False)}
    assert "ext_ask_peer" not in no_mcp
    assert isinstance(MCPToolSpec("s", "r", "l", "d", {}), MCPToolSpec)
    assert isinstance(MCPClientManager(config_path=tmp_path / "missing.json").load_configs(), list)
