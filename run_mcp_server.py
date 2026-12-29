# -*- coding: utf-8 -*-
"""
run_mcp_server.py — Standalone launcher for Pikachu's DAO-first read-only MCP server.

Modes:
  python run_mcp_server.py                        # stdio MCP (Antigravity / Claude Code / Desktop)
  python run_mcp_server.py --http --port 8055     # loopback HTTP JSON-RPC MCP
  python run_mcp_server.py --print-client-config  # print MCP client config JSON snippet
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys

_REPO_ROOT = Path(__file__).resolve().parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _bootstrap_quiet_env_and_stderr_logging() -> None:
    """Keep stdout strictly clean for JSON-RPC stdio framing."""
    logging.basicConfig(
        level=logging.WARNING,
        stream=sys.stderr,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    try:
        from dotenv import load_dotenv

        env_path = _REPO_ROOT / ".env"
        if env_path.is_file():
            load_dotenv(env_path, override=False)
    except ImportError:
        pass


def _build_client_config_snippet() -> dict:
    return {
        "mcpServers": {
            "pikachu-quant-mcp": {
                "command": sys.executable,
                "args": [str((_REPO_ROOT / "run_mcp_server.py").resolve())],
                "env": {},
            }
        }
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pikachu DAO-first read-only MCP server")
    parser.add_argument("--http", action="store_true", help="Serve JSON-RPC MCP over loopback HTTP")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8055, help="HTTP bind port (default: 8055)")
    parser.add_argument(
        "--print-client-config",
        action="store_true",
        help="Print ready-to-paste MCP client JSON configuration and exit",
    )
    args = parser.parse_args(argv)

    if args.print_client_config:
        print(json.dumps(_build_client_config_snippet(), indent=2))
        return 0

    _bootstrap_quiet_env_and_stderr_logging()
    from src.gateway.mcp_server import PikachuMCPServer, create_mcp_http_app, serve_stdio

    server = PikachuMCPServer()
    if args.http:
        app = create_mcp_http_app(server)
        logging.getLogger(__name__).warning(
            "Starting pikachu-quant-mcp HTTP on http://%s:%d/mcp", args.host, args.port
        )
        app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)
        return 0

    serve_stdio(server)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
