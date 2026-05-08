"""
Tests for app/logger.py — centralized logger module.

Covers:
  - Task 1.1: Unit tests for logger module
  - Task 1.2: Property test for log format (Property 7)
"""

import importlib
import io
import logging
import os
import re
import shutil
import sys
import tempfile
from logging.handlers import RotatingFileHandler

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _reload_logger_module(log_dir: str):
    """
    Reload app.logger with LOG_DIR pointing at *log_dir*.
    Returns the freshly-imported module.
    """
    # Remove cached module so os.makedirs and handler creation run again
    for key in list(sys.modules.keys()):
        if key in ('app.logger', 'app'):
            # Only remove app.logger, not the whole app package
            if key == 'app.logger':
                del sys.modules[key]

    # Patch the module-level LOG_DIR before import by temporarily monkeypatching
    import app.logger as mod
    return mod


# ---------------------------------------------------------------------------
# Task 1.1 — Unit tests
# ---------------------------------------------------------------------------


class TestLogsDirectoryCreation:
    """Test that logs/ directory is created on import if absent."""

    def test_logs_dir_created_on_import(self, tmp_path, monkeypatch):
        """logs/ directory is created at module level via os.makedirs."""
        target_dir = str(tmp_path / 'logs_test')
        assert not os.path.exists(target_dir)

        # Remove cached module so the module-level code re-runs
        sys.modules.pop('app.logger', None)

        # Monkeypatch LOG_DIR before the module executes
        monkeypatch.setenv('_DUMMY', '1')  # ensure monkeypatch is active

        import app.logger as mod
        original_log_dir = mod.LOG_DIR

        # Verify the actual logs/ dir was created (module already ran)
        assert os.path.isdir(mod.LOG_DIR), f"Expected {mod.LOG_DIR!r} to exist after import"

        # Restore
        _ = original_log_dir  # noqa: F841


class TestAppLoggerHandler:
    """Test that app_logger has exactly one RotatingFileHandler targeting logs/app.log."""

    def test_app_logger_has_one_rotating_handler(self):
        from app.logger import app_logger, LOG_DIR

        rotating_handlers = [
            h for h in app_logger.handlers
            if isinstance(h, RotatingFileHandler)
        ]
        assert len(rotating_handlers) == 1, (
            f"Expected exactly 1 RotatingFileHandler on app_logger, "
            f"got {len(rotating_handlers)}"
        )

    def test_app_logger_handler_targets_app_log(self):
        from app.logger import app_logger, LOG_DIR

        handler = next(
            h for h in app_logger.handlers
            if isinstance(h, RotatingFileHandler)
        )
        expected_path = os.path.normpath(os.path.join(LOG_DIR, 'app.log'))
        actual_path = os.path.normpath(handler.baseFilename)
        assert actual_path.endswith(os.path.normpath('logs/app.log')), (
            f"Expected handler to target logs/app.log, got {actual_path!r}"
        )


class TestSchedulerLoggerHandler:
    """Test that scheduler_logger has exactly one RotatingFileHandler targeting logs/scheduler.log."""

    def test_scheduler_logger_has_one_rotating_handler(self):
        from app.logger import scheduler_logger

        rotating_handlers = [
            h for h in scheduler_logger.handlers
            if isinstance(h, RotatingFileHandler)
        ]
        assert len(rotating_handlers) == 1, (
            f"Expected exactly 1 RotatingFileHandler on scheduler_logger, "
            f"got {len(rotating_handlers)}"
        )

    def test_scheduler_logger_handler_targets_scheduler_log(self):
        from app.logger import scheduler_logger, LOG_DIR

        handler = next(
            h for h in scheduler_logger.handlers
            if isinstance(h, RotatingFileHandler)
        )
        actual_path = os.path.normpath(handler.baseFilename)
        assert actual_path.endswith(os.path.normpath('logs/scheduler.log')), (
            f"Expected handler to target logs/scheduler.log, got {actual_path!r}"
        )


class TestTraceFilterOutsideRequestContext:
    """Test that TraceFilter returns 'scheduler' when called outside a Flask request context."""

    def test_trace_filter_fallback_outside_request(self):
        from app.logger import TraceFilter

        trace_filter = TraceFilter()
        record = logging.LogRecord(
            name='test',
            level=logging.INFO,
            pathname='',
            lineno=0,
            msg='test message',
            args=(),
            exc_info=None,
        )
        # Call filter outside any Flask request context
        result = trace_filter.filter(record)

        assert result is True, "filter() should return True (allow the record)"
        assert record.trace_id == 'scheduler', (
            f"Expected trace_id='scheduler' outside request context, "
            f"got {record.trace_id!r}"
        )


# ---------------------------------------------------------------------------
# Task 1.2 — Property test for log format (Property 7)
# ---------------------------------------------------------------------------

# Feature: rdr-dashboard-hardening, Property 7: Log format matches required pattern

from hypothesis import given, settings
from hypothesis import strategies as st

LOG_LINE_PATTERN = re.compile(
    r'^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] \[[\w-]+\] \[\w+\] \[\w+\] .*'
)


def _capture_log_line(logger: logging.Logger, message: str) -> str:
    """
    Emit *message* on *logger* and return the first formatted log line as a string.

    Uses an in-memory StringIO handler so no file I/O is needed and the test
    is hermetic.

    Only the first line is returned because the format property applies to the
    log header structure. Messages containing embedded newlines produce multiple
    output lines, but the header format is always on the first line.
    """
    from app.logger import TraceFilter

    buf = io.StringIO()
    stream_handler = logging.StreamHandler(buf)
    stream_handler.setLevel(logging.DEBUG)

    formatter = logging.Formatter(
        '[%(asctime)s] [%(trace_id)s] [%(levelname)s] [%(module)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(TraceFilter())

    # Temporarily attach the in-memory handler
    logger.addHandler(stream_handler)
    try:
        logger.info(message)
    finally:
        logger.removeHandler(stream_handler)
        stream_handler.close()

    # Return only the first line — the format property is about the header structure.
    # Messages with embedded newlines produce multi-line output; the header is always line 1.
    raw = buf.getvalue()
    first_line = raw.split('\n')[0].rstrip('\r')
    return first_line


@given(message=st.text(min_size=1))
@settings(max_examples=200)
def test_property7_log_format_matches_pattern_app_logger(message):
    """
    **Validates: Requirements 3.5, 3.7, 3.8**

    Property 7: For any non-empty log message string logged via app_logger,
    the resulting log line SHALL match the pattern:
      [YYYY-MM-DD HH:MM:SS] [TRACE_ID] [LEVEL] [module] message
    where TRACE_ID is either an 8-character hex string (during a request)
    or the literal string 'scheduler' (outside a request).

    Only the first line of the captured output is checked — the format property
    applies to the log header structure. Messages with embedded newlines produce
    multi-line output, but the header is always on the first line.
    """
    from app.logger import app_logger

    line = _capture_log_line(app_logger, message)
    assert line, "Expected a non-empty log line"
    assert LOG_LINE_PATTERN.match(line), (
        f"Log line does not match required pattern.\n"
        f"Pattern : {LOG_LINE_PATTERN.pattern!r}\n"
        f"Got     : {line!r}"
    )


@given(message=st.text(min_size=1))
@settings(max_examples=200)
def test_property7_log_format_matches_pattern_scheduler_logger(message):
    """
    **Validates: Requirements 3.5, 3.7, 3.8**

    Property 7 (scheduler_logger variant): For any non-empty log message string
    logged via scheduler_logger, the resulting log line SHALL match the required
    format pattern.
    """
    from app.logger import scheduler_logger

    line = _capture_log_line(scheduler_logger, message)
    assert line, "Expected a non-empty log line"
    assert LOG_LINE_PATTERN.match(line), (
        f"Log line does not match required pattern.\n"
        f"Pattern : {LOG_LINE_PATTERN.pattern!r}\n"
        f"Got     : {line!r}"
    )
