"""Tests for WSGISanitizerMiddleware.

Verifies that WSGISanitizerMiddleware handles bytes, str, tuples, lists, and mixed types
without raising exceptions and always yields bytes chunks to prevent WSGI server buffering crashes
(e.g., Waitress `TypeError: can't concat tuple to bytes`).
"""

import sys
from pathlib import Path

root_dir = str(Path(__file__).resolve().parents[2])
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

import json
import pytest
from src.dash_app.wsgi_middleware import WSGISanitizerMiddleware, sanitize_chunk


def test_sanitize_chunk_direct():
    """Unit tests for sanitize_chunk conversion behavior."""
    # Bytes should pass through untouched
    assert sanitize_chunk(b"hello") == b"hello"
    assert isinstance(sanitize_chunk(b"hello"), bytes)

    # String should be UTF-8 encoded bytes
    assert sanitize_chunk("hello world") == b"hello world"
    assert sanitize_chunk("⚡ pikachu") == "⚡ pikachu".encode("utf-8")
    assert isinstance(sanitize_chunk("test"), bytes)

    # Tuples should be converted to JSON/string bytes
    res_tuple = sanitize_chunk(("status", 200))
    assert isinstance(res_tuple, bytes)
    assert json.loads(res_tuple.decode("utf-8")) == ["status", 200]

    # Lists should be converted to JSON/string bytes
    res_list = sanitize_chunk(["a", "b", 3])
    assert isinstance(res_list, bytes)
    assert json.loads(res_list.decode("utf-8")) == ["a", "b", 3]

    # Other primitives/types
    assert sanitize_chunk(12345) == b"12345"
    assert isinstance(sanitize_chunk(None), bytes)
    assert isinstance(sanitize_chunk({"key": "val"}), bytes)


def test_wsgi_middleware_bytes():
    """Verify application yielding bytes is passed through as bytes."""
    def fake_app(environ, start_response):
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"chunk_one", b"chunk_two"]

    middleware = WSGISanitizerMiddleware(fake_app)
    recorded_status = []
    recorded_headers = []

    def start_response(status, headers):
        recorded_status.append(status)
        recorded_headers.append(headers)

    response = middleware({}, start_response)
    chunks = list(response)

    assert recorded_status == ["200 OK"]
    assert len(chunks) == 2
    for chunk in chunks:
        assert isinstance(chunk, bytes)
    assert chunks == [b"chunk_one", b"chunk_two"]


def test_wsgi_middleware_str():
    """Verify application yielding strings is converted to bytes."""
    def fake_app(environ, start_response):
        start_response("200 OK", [("Content-Type", "text/plain; charset=utf-8")])
        return ["hello", " ", "world", "⚡"]

    middleware = WSGISanitizerMiddleware(fake_app)
    response = middleware({}, lambda s, h: None)
    chunks = list(response)

    assert len(chunks) == 4
    for chunk in chunks:
        assert isinstance(chunk, bytes)
    assert b"".join(chunks) == "hello world⚡".encode("utf-8")


def test_wsgi_middleware_tuples():
    """Verify application yielding tuples is safely converted to bytes without crashing."""
    def fake_app(environ, start_response):
        start_response("200 OK", [("Content-Type", "application/json")])
        return [("error", "invalid_state"), (1, 2, 3), ("key",)]

    middleware = WSGISanitizerMiddleware(fake_app)
    response = middleware({}, lambda s, h: None)
    chunks = list(response)

    assert len(chunks) == 3
    for chunk in chunks:
        assert isinstance(chunk, bytes)

    # Verify waitress buffer simulation (would crash with TypeError: can't concat tuple to bytes)
    waitress_buffer = b""
    for chunk in chunks:
        waitress_buffer += chunk
    assert len(waitress_buffer) > 0


def test_wsgi_middleware_lists():
    """Verify application yielding lists is safely converted to bytes."""
    def fake_app(environ, start_response):
        start_response("200 OK", [("Content-Type", "application/json")])
        return [["row1_col1", "row1_col2"], [100, 200, 300]]

    middleware = WSGISanitizerMiddleware(fake_app)
    response = middleware({}, lambda s, h: None)
    chunks = list(response)

    assert len(chunks) == 2
    for chunk in chunks:
        assert isinstance(chunk, bytes)

    waitress_buffer = b""
    for chunk in chunks:
        waitress_buffer += chunk
    assert len(waitress_buffer) > 0


def test_wsgi_middleware_generator_stream_mixed_types():
    """Verify streaming generator yielding mixed types (bytes, str, tuple, list, int)."""
    def fake_app(environ, start_response):
        start_response("200 OK", [("Content-Type", "text/event-stream")])
        def stream():
            yield b"data: event 1\n\n"
            yield "data: event 2\n\n"
            yield ("event", 3)
            yield ["event", 4]
            yield 500
        return stream()

    middleware = WSGISanitizerMiddleware(fake_app)
    response = middleware({}, lambda s, h: None)

    waitress_buffer = b""
    for chunk in response:
        assert isinstance(chunk, bytes), f"Expected bytes but got {type(chunk)}"
        waitress_buffer += chunk

    assert b"data: event 1" in waitress_buffer
    assert b"data: event 2" in waitress_buffer


def test_wsgi_middleware_preserves_close():
    """Verify close() on the underlying iterable is called when response is closed."""
    closed = []

    class ClosableIterable:
        def __init__(self):
            self.items = [b"a", "b", (1, 2)]

        def __iter__(self):
            return iter(self.items)

        def close(self):
            closed.append(True)

    def fake_app(environ, start_response):
        start_response("200 OK", [])
        return ClosableIterable()

    middleware = WSGISanitizerMiddleware(fake_app)
    response = middleware({}, lambda s, h: None)

    # Iteration completion should trigger close
    chunks = list(response)
    assert len(chunks) == 3
    assert len(closed) == 1

    # Explicit close should be idempotent
    response.close()
    assert len(closed) == 1


def test_flask_app_server_wsgi_app_integration():
    """Verify that a Flask server's wsgi_app wrapped with WSGISanitizerMiddleware
    correctly handles streaming responses containing mixed types without error.
    """
    from flask import Flask, Response

    flask_app = Flask(__name__)

    @flask_app.route("/stream")
    def stream():
        def gen():
            yield b"start:"
            yield ("status", 200)
            yield ["item1", "item2"]
            yield "end"
        return Response(gen(), mimetype="application/octet-stream")

    flask_app.wsgi_app = WSGISanitizerMiddleware(flask_app.wsgi_app)
    assert isinstance(flask_app.wsgi_app, WSGISanitizerMiddleware)

    client = flask_app.test_client()
    resp = client.get("/stream")
    assert resp.status_code == 200
    assert isinstance(resp.data, bytes)
    assert b"start:" in resp.data
    assert b"end" in resp.data


def test_app_py_configures_wsgi_sanitizer():
    """Verify that src/dash_app/app.py registers WSGISanitizerMiddleware on server.wsgi_app."""
    app_py_path = Path(root_dir) / "src" / "dash_app" / "app.py"
    content = app_py_path.read_text(encoding="utf-8")
    assert "from src.dash_app.wsgi_middleware import WSGISanitizerMiddleware" in content
    assert "server.wsgi_app = WSGISanitizerMiddleware(server.wsgi_app)" in content
