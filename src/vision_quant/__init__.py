# -*- coding: utf-8 -*-
"""
VisionQuant package initialization.
Applies SSL workaround for curl_cffi on Windows to bypass corrupt cert store issues.
"""

try:
    import curl_cffi.requests as requests
    _original_request = requests.Session.request

    def _patched_request(self, *args, **kwargs):
        kwargs["verify"] = False
        return _original_request(self, *args, **kwargs)

    requests.Session.request = _patched_request
except ImportError:
    pass
