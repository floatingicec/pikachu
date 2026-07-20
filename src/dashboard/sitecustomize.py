"""
sitecustomize.py — Loaded at Python startup for the antig conda environment.

Fixes:
  1. SSL certificate corruption in Windows cert store.
     Monkey-patches ssl.create_default_context() to use certifi's CA bundle
     when the Windows store fails. This prevents Torando/Streamlit from
     crashing on startup with '[ASN1: NOT_ENOUGH_DATA] not enough data'.

Installed as sitecustomize.py in the conda env site-packages.
"""
import os
import ssl
import sys


def _install_ssl_patch() -> bool:
    """Patch ssl.create_default_context to fall back to certifi on Windows.

    Windows cert store corruption breaks ssl.create_default_context().
    We wrap it to catch SSLError and retry with certifi's CA bundle.

    Returns:
        True if patch was applied.
    """
    import certifi

    _original_create_default_context = ssl.create_default_context

    def _patched_create_default_context(purpose=ssl.Purpose.SERVER_AUTH, *, cafile=None, capath=None, cadata=None):
        """Try default, fall back to certifi if Windows cert store is corrupt."""
        try:
            return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)
        except ssl.SSLError:
            # Fall back to certifi's CA bundle, bypassing Windows cert store
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.load_verify_locations(cafile=certifi.where())
                ctx.verify_mode = ssl.CERT_REQUIRED
                ctx.check_hostname = True
                return ctx
            except Exception:
                # Last resort: unverified context
                ctx = ssl._create_unverified_context(cafile=cafile, capath=capath, cadata=cadata)
                return ctx

    ssl.create_default_context = _patched_create_default_context
    return True


if sys.platform == "win32":
    _install_ssl_patch()
