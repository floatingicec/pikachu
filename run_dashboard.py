"""Workaround for Windows cert store corruption causing SSL error."""
import ssl
original_load = ssl.SSLContext.load_default_certs

def patched_load(self, purpose=ssl.Purpose.SERVER_AUTH):
    try:
        original_load(self, purpose)
    except ssl.SSLError:
        pass  # Skip corrupted certs in Windows store

ssl.SSLContext.load_default_certs = patched_load

# Also fix the module-level defaults
try:
    ssl._create_default_https_context = ssl._create_unverified_context
except AttributeError:
    pass

import sys
from streamlit.web import cli as stcli

if __name__ == "__main__":
    sys.argv = ["streamlit", "run", "src/dashboard/pikachu.py", "--server.port", "8523", "--server.headless", "true"]
    sys.exit(stcli.main())
