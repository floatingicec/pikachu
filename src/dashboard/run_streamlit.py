"""SSL-safe Streamlit launcher - patches SSL before importing streamlit/tornado."""
import os
import sys
import ssl
import certifi

# Patch ssl.create_default_context to use certifi bundle, avoiding
# the broken Windows cert store that causes ASN1_NOT_ENOUGH_DATA errors.
_original_create_default_context = ssl.create_default_context

def _patched_create_default_context(purpose=ssl.Purpose.SERVER_AUTH, *, cafile=None,
                                     capath=None, cadata=None):
    if cafile is None and capath is None and cadata is None:
        cafile = certifi.where()
    return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)

ssl.create_default_context = _patched_create_default_context

# Also patch _create_default_https_context
ssl._create_default_https_context = _patched_create_default_context

# Now it's safe to import and run streamlit
from streamlit.web import cli

if __name__ == "__main__":
    sys.argv = ["streamlit", "run", "pikachu.py", "--server.port", "8523",
                "--server.headless", "true", "--server.enableCORS=false"]
    cli.main()
