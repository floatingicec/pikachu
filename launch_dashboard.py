import ssl
import sys

_original_create_default_context = ssl.create_default_context

def _patched_create_default_context(purpose=ssl.Purpose.SERVER_AUTH, *, cafile=None, capath=None, cadata=None):
    try:
        if purpose is None:
            purpose = ssl.Purpose.SERVER_AUTH
        return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)
    except ssl.SSLError:
        # Fall back to certifi CA bundle to maintain verification if Windows cert store is corrupt
        try:
            import certifi
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_verify_locations(cafile=certifi.where())
            ctx.verify_mode = ssl.CERT_REQUIRED
            ctx.check_hostname = True
            return ctx
        except Exception:
            return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)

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
