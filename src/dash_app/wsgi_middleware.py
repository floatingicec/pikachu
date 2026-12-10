"""WSGI Sanitizer Middleware.

Guarantees that all chunks yielded by the WSGI application iterable are bytes,
preventing WSGI servers (such as Waitress) from crashing with:
`TypeError: can't concat tuple to bytes` or similar type errors when buffering.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Iterable, Iterator

logger = logging.getLogger(__name__)


def sanitize_chunk(chunk: Any) -> bytes:
    """Sanitize an individual response chunk to ensure it is bytes.

    Conversion rules:
    - If `chunk` is bytes, return as-is.
    - If `chunk` is str, encode to utf-8 bytes.
    - If `chunk` is a list or tuple, serialize to JSON (fallback to str) and encode to utf-8 bytes.
    - Otherwise, convert via str(chunk) and encode to utf-8 bytes.
    """
    if isinstance(chunk, bytes):
        return chunk
    if isinstance(chunk, str):
        return chunk.encode("utf-8")
    if isinstance(chunk, (list, tuple)):
        try:
            return json.dumps(
                chunk,
                default=lambda x: x.decode("utf-8", errors="replace") if isinstance(x, (bytes, bytearray)) else str(x),
            ).encode("utf-8")
        except Exception:
            return str(chunk).encode("utf-8")
    return str(chunk).encode("utf-8")


class SanitizedIterable:
    """Wraps an underlying WSGI response iterable to ensure all yielded chunks are bytes."""

    def __init__(self, app_iter: Iterable[Any]) -> None:
        self.app_iter = app_iter
        self._closed = False
        self._iterator: Iterator[bytes] | None = None

    def __iter__(self) -> Iterator[bytes]:
        try:
            for chunk in self.app_iter:
                yield sanitize_chunk(chunk)
        finally:
            self.close()

    def __next__(self) -> bytes:
        if self._iterator is None:
            self._iterator = self.__iter__()
        return next(self._iterator)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            if hasattr(self.app_iter, "close"):
                self.app_iter.close()


class WSGISanitizerMiddleware:
    """WSGI middleware wrapping a WSGI application to sanitize all yielded chunks to bytes.

    Usage:
        app.server.wsgi_app = WSGISanitizerMiddleware(app.server.wsgi_app)
    """

    def __init__(self, app: Callable) -> None:
        self.app = app

    @staticmethod
    def sanitize_chunk(chunk: Any) -> bytes:
        return sanitize_chunk(chunk)

    def __call__(self, environ: dict, start_response: Callable) -> SanitizedIterable:
        app_iter = self.app(environ, start_response)
        return SanitizedIterable(app_iter)
