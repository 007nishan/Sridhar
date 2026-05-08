"""
Tests for the before_request trace ID hook in app/__init__.py.

Covers:
  - Task 2.1: Unit tests for trace ID hook
  - Requirements: 3.6
"""

import pytest
from flask import g


@pytest.fixture
def app():
    """Create a minimal Flask app instance for testing."""
    from app import create_app
    from config import Config

    class TestConfig(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
        WTF_CSRF_ENABLED = False
        SECRET_KEY = 'test-secret-key'

    application = create_app(TestConfig)
    return application


@pytest.fixture
def client(app):
    """Return a Flask test client."""
    return app.test_client()


class TestTraceIdHook:
    """Test that g.trace_id is set on each request via the before_request hook."""

    def test_trace_id_is_set_on_request(self, app, client):
        """g.trace_id is set to a non-empty string on each request."""
        trace_ids = []

        @app.route('/test-trace-id')
        def _test_route():
            trace_ids.append(g.trace_id)
            return 'ok'

        client.get('/test-trace-id')
        assert len(trace_ids) == 1
        assert trace_ids[0] is not None
        assert isinstance(trace_ids[0], str)

    def test_trace_id_is_exactly_8_characters(self, app, client):
        """g.trace_id is exactly 8 characters long."""
        trace_ids = []

        @app.route('/test-trace-id-length')
        def _test_route_length():
            trace_ids.append(g.trace_id)
            return 'ok'

        client.get('/test-trace-id-length')
        assert len(trace_ids) == 1
        assert len(trace_ids[0]) == 8, (
            f"Expected g.trace_id to be 8 characters, got {len(trace_ids[0])!r}: {trace_ids[0]!r}"
        )

    def test_trace_id_is_different_per_request(self, app, client):
        """g.trace_id is a fresh UUID prefix on each request (not reused)."""
        trace_ids = []

        @app.route('/test-trace-id-unique')
        def _test_route_unique():
            trace_ids.append(g.trace_id)
            return 'ok'

        client.get('/test-trace-id-unique')
        client.get('/test-trace-id-unique')
        client.get('/test-trace-id-unique')

        assert len(trace_ids) == 3
        # All should be 8 characters
        for tid in trace_ids:
            assert len(tid) == 8, f"Expected 8 chars, got {len(tid)}: {tid!r}"

        # With high probability, UUIDs should differ across requests
        # (collision probability is astronomically low for 3 requests)
        assert len(set(trace_ids)) > 1, (
            "Expected different trace IDs across requests, but all were identical: "
            f"{trace_ids}"
        )

    def test_trace_id_is_hexadecimal(self, app, client):
        """g.trace_id consists of hexadecimal characters (first 8 chars of a UUID4)."""
        trace_ids = []

        @app.route('/test-trace-id-hex')
        def _test_route_hex():
            trace_ids.append(g.trace_id)
            return 'ok'

        client.get('/test-trace-id-hex')
        assert len(trace_ids) == 1
        tid = trace_ids[0]
        # UUID4 hex chars are 0-9 and a-f
        assert all(c in '0123456789abcdef' for c in tid), (
            f"Expected g.trace_id to be hexadecimal, got {tid!r}"
        )
