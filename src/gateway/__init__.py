# -*- coding: utf-8 -*-
"""DAO-first read-only MCP gateway package for Pikachu."""

from .mcp_server import (
    MCP_PROTOCOL_VERSION,
    MCP_SERVER_NAME,
    MCP_SERVER_VERSION,
    READ_ONLY_MCP_TOOLS,
    PikachuMCPServer,
    build_official_mcp_server,
    create_mcp_http_app,
    serve_stdio,
)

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
