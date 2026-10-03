"""Compatibility shim for pikachu_dash.py.

DEPRECATION NOTICE:
pikachu_dash.py is the canonical single entry point for the Pikachu Quantitative Platform.
Direct execution of run_dash.py is deprecated and forwards directly to pikachu_dash.py.
"""
import sys
import warnings
from pathlib import Path

warnings.warn(
    "run_dash.py is deprecated and will be removed in a future release. "
    "Please use pikachu_dash.py (or 'pika') as the single entry point.",
    DeprecationWarning,
    stacklevel=2
)

# Forward directly to pikachu_dash
import pikachu_dash

if __name__ == "__main__":
    import os
    port = int(os.environ.get('PORT', 8050))
    print(f'Serving Dash app via pikachu_dash on http://0.0.0.0:{port}...', flush=True)
    try:
        from waitress import serve
        serve(pikachu_dash.app.server, host="0.0.0.0", port=port, threads=8)
    except ImportError:
        from werkzeug.serving import make_server
        http_server = make_server("0.0.0.0", port, pikachu_dash.app.server, threaded=True)
        http_server.serve_forever()
