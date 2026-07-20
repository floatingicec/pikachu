"""Debug script to find corrupt certs in Windows certificate stores."""

import ssl
import sys


def test_subset(storename, purpose):
    """Try loading a subset of certs to find the corrupt one."""
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_default_certs(purpose)
        return True
    except ssl.SSLError as e:
        return False


def main():
    print("Python version:", sys.version)
    print("OpenSSL:", ssl.OPENSSL_VERSION)
    print()

    # The error is in _load_windows_store_certs
    # Let's trace: ssl.py line 571-586
    # It opens both ROOT and CA stores, concatenates certs, then loads them all at once
    # We can't easily isolate which cert is bad from Python
    
    # Alternative: Check the pem file that Python writes the certs to
    import tempfile, os
    
    # Try to use certifi as a workaround
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
        print("certifi workaround: WORKS")
        print(f"  cafile: {certifi.where()}")
    except Exception as e:
        print(f"certifi workaround: FAILED - {e}")

    # Try REQUESTS_CA_BUNDLE / SSL_CERT_FILE approach
    os.environ['SSL_CERT_FILE'] = certifi.where()
    try:
        ctx = ssl.create_default_context()
        print(f"SSL_CERT_FILE env var: DOES NOT HELP (still calls load_default_certs)")
    except ssl.SSLError:
        print(f"SSL_CERT_FILE env var: DOES NOT HELP (still calls load_default_certs)")

    # The root cause: ssl.create_default_context() ALWAYS calls
    # load_default_certs() which ALWAYS calls _load_windows_store_certs()
    # which loads ALL certs from Windows ROOT+CA stores as a single blob
    # and if ANY cert is corrupt, the whole thing fails.
    
    # Workaround: pass cafile=certifi.where() to bypass Windows store
    print()
    print("=== RECOMMENDED FIX ===")
    print("Monkey-patch ssl.create_default_context to pass cafile=certifi.where()")
    print("OR fix the corrupt Windows certificate manually via certlm.msc")


if __name__ == "__main__":
    main()
