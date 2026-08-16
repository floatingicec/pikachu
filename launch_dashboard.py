import ssl
import sys

_original_create_default_context = ssl.create_default_context

def _patched_create_default_context(purpose=None, *, cafile=None, capath=None, cadata=None):
    try:
        return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)
    except ssl.SSLError:
        ctx = ssl._create_unverified_context(cafile=cafile, capath=capath, cadata=cadata)
        return ctx

ssl.create_default_context = _patched_create_default_context

from streamlit.web import cli

if __name__ == "__main__":
    port = sys.argv[1] if len(sys.argv) > 1 else "8501"
    sys.argv = [
        "streamlit",
        "run",
        "src/dashboard/pikachu.py",
        "--server.port",
        port,
        "--server.headless",
        "true",
        "--server.address",
        "127.0.0.1",
    ]
    sys.exit(cli.main())
