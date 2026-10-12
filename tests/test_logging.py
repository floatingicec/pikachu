"""Tests for the centralized logging infrastructure.

Verifies:
1. InterceptHandler bridges stdlib logging → loguru → audit log file.
2. get_recent_logs() returns log content.
3. warnings.warn() is captured (after logging.captureWarnings(True)).
"""

import logging
import os
import tempfile
import warnings
from pathlib import Path
from unittest.mock import patch

import pytest
from loguru import logger


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _setup_temp_logging(tmp_path: Path):
    """Configure loguru to write to a temp file so tests don't pollute the
    real audit log.  Returns the temp log file path."""
    log_file = tmp_path / "test_audit.log"

    # Patch LOG_FILE in the module so get_recent_logs reads the temp file.
    import src.core.logging_setup as ls

    original_log_file = ls.LOG_FILE
    ls.LOG_FILE = log_file

    # Add a temp sink (we don't remove existing sinks to keep stderr debug).
    sink_id = logger.add(str(log_file), level="DEBUG", format="{time} | {level} | {name}:{function}:{line} - {message}")

    return log_file, sink_id, original_log_file


def _teardown_temp_logging(sink_id, original_log_file):
    import src.core.logging_setup as ls
    logger.remove(sink_id)
    ls.LOG_FILE = original_log_file


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestInterceptHandler:
    """The InterceptHandler should route stdlib logging calls through loguru."""

    def test_stdlib_logger_reaches_loguru_sink(self, tmp_path):
        log_file, sink_id, orig = _setup_temp_logging(tmp_path)
        try:
            stdlib_logger = logging.getLogger("test.intercept")
            stdlib_logger.warning("intercept_handler_test_message")
            logger.complete()

            content = log_file.read_text(encoding="utf-8")
            assert "intercept_handler_test_message" in content
        finally:
            _teardown_temp_logging(sink_id, orig)

    def test_exception_includes_traceback(self, tmp_path):
        log_file, sink_id, orig = _setup_temp_logging(tmp_path)
        try:
            stdlib_logger = logging.getLogger("test.exception")
            try:
                raise ValueError("deliberate_error_for_test")
            except ValueError:
                stdlib_logger.exception("caught_exception_test")
            logger.complete()

            content = log_file.read_text(encoding="utf-8")
            assert "caught_exception_test" in content
            assert "deliberate_error_for_test" in content
        finally:
            _teardown_temp_logging(sink_id, orig)


class TestGetRecentLogs:
    """get_recent_logs() should return the last N lines from the log file."""

    def test_returns_last_n_lines(self, tmp_path):
        log_file, sink_id, orig = _setup_temp_logging(tmp_path)
        try:
            from src.core.logging_setup import get_recent_logs

            for i in range(10):
                logger.info(f"log_line_{i}")
            logger.complete()

            recent = get_recent_logs(n=3)
            # Should contain the last 3 log lines
            assert "log_line_9" in recent
            assert "log_line_8" in recent
            assert "log_line_7" in recent
            # Should NOT contain early lines
            assert "log_line_0" not in recent
        finally:
            _teardown_temp_logging(sink_id, orig)

    def test_returns_message_when_no_file(self, tmp_path):
        import src.core.logging_setup as ls
        original = ls.LOG_FILE
        try:
            ls.LOG_FILE = tmp_path / "nonexistent.log"
            from src.core.logging_setup import get_recent_logs
            result = get_recent_logs()
            assert result == "No logs yet."
        finally:
            ls.LOG_FILE = original


class TestWarningCapture:
    """After logging.captureWarnings(True), warnings.warn() should appear in logs."""

    def test_warnings_warn_reaches_loguru(self, tmp_path):
        log_file, sink_id, orig = _setup_temp_logging(tmp_path)
        try:
            # Ensure capture is active (done in logging_setup.py)
            logging.captureWarnings(True)
            warnings.warn("test_captured_warning", UserWarning, stacklevel=1)
            logger.complete()

            content = log_file.read_text(encoding="utf-8")
            assert "test_captured_warning" in content
        finally:
            _teardown_temp_logging(sink_id, orig)
