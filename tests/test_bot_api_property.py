# Feature: rdr-replan, Property 1
"""
Property 1: Invalid secrets are always rejected

For any string value as X-Bot-Api-Secret that is not equal to the configured
BOT_API_SECRET, both endpoints SHALL return HTTP 401 and SHALL NOT process
the request body.

Validates: Requirements 1.3, 8.3, 14.3
"""
import sys
import os

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

# Ensure project root is on sys.path
project_root = os.path.join(os.path.dirname(__file__), '..')
if project_root not in sys.path:
    sys.path.insert(0, project_root)


# ---------------------------------------------------------------------------
# Module-level app setup (created once, reused across all hypothesis examples)
# ---------------------------------------------------------------------------

import app as app_module

_original_start = app_module._start_scheduler


def _noop_scheduler(a):
    pass


app_module._start_scheduler = _noop_scheduler

_CORRECT_SECRET = 'correct-secret'

try:
    from app import create_app, db as _db
    from config import Config

    class _TestConfig(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
        WTF_CSRF_ENABLED = False
        LOGIN_DISABLED = True
        SERVER_NAME = None
        BOT_API_SECRET = _CORRECT_SECRET

    _app = create_app(_TestConfig)
finally:
    app_module._start_scheduler = _original_start


# ---------------------------------------------------------------------------
# Property 1: Invalid secrets are always rejected
# ---------------------------------------------------------------------------

# HTTP header values must not contain newline or carriage-return characters
# (Werkzeug enforces this as a security measure against header injection).
# We constrain the strategy to printable ASCII characters (0x20–0x7E) which
# covers the full space of realistic secret values while staying within valid
# HTTP header value territory.
_VALID_HEADER_CHARS = st.characters(min_codepoint=0x20, max_codepoint=0x7E)
_VALID_HEADER_TEXT = st.text(alphabet=_VALID_HEADER_CHARS)


@given(
    _VALID_HEADER_TEXT.filter(lambda s: s != _CORRECT_SECRET)
)
@settings(
    max_examples=50,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_invalid_secret_rejected_on_ingest(invalid_secret):
    """
    **Validates: Requirements 1.3, 8.3, 14.3**

    For any string value as X-Bot-Api-Secret that is not equal to the
    configured BOT_API_SECRET, POST /api/bot/ingest SHALL return HTTP 401
    and SHALL NOT process the request body.
    """
    client = _app.test_client()
    response = client.post(
        '/api/bot/ingest',
        json={'file_path': '/some/nonexistent/file.xlsx'},
        headers={'X-Bot-Api-Secret': invalid_secret},
    )

    assert response.status_code == 401, (
        f"Expected HTTP 401 for invalid secret {invalid_secret!r}, "
        f"got {response.status_code}"
    )


@given(
    _VALID_HEADER_TEXT.filter(lambda s: s != _CORRECT_SECRET)
)
@settings(
    max_examples=50,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_invalid_secret_rejected_on_ingest_final_judgement(invalid_secret):
    """
    **Validates: Requirements 1.3, 8.3, 14.3**

    For any string value as X-Bot-Api-Secret that is not equal to the
    configured BOT_API_SECRET, POST /api/bot/ingest-final-judgement SHALL
    return HTTP 401 and SHALL NOT process the request body.
    """
    client = _app.test_client()
    response = client.post(
        '/api/bot/ingest-final-judgement',
        json={'file_path': '/some/nonexistent/file.xlsx'},
        headers={'X-Bot-Api-Secret': invalid_secret},
    )

    assert response.status_code == 401, (
        f"Expected HTTP 401 for invalid secret {invalid_secret!r}, "
        f"got {response.status_code}"
    )


# ---------------------------------------------------------------------------
# Property 8: Active upload invariant after bot-triggered ingestion
# ---------------------------------------------------------------------------
# Feature: rdr-replan, Property 8
"""
Property 8: Active upload invariant after bot-triggered ingestion

For any sequence of bot-triggered ingest calls, after each call completes
successfully, exactly one Upload row SHALL have is_active = True (the most
recently ingested one), and all other Upload rows SHALL have is_active = False.

Validates: Requirements 2.1
"""
from unittest.mock import patch


@given(st.integers(min_value=1, max_value=10))
@settings(
    max_examples=50,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_active_upload_invariant_after_bot_ingest(n):
    """
    **Validates: Requirements 2.1**

    For any N sequential bot-triggered ingest calls, after each call completes
    successfully, exactly one Upload row SHALL have is_active = True (the most
    recently ingested one), and all other Upload rows SHALL have is_active = False.
    """
    # Feature: rdr-replan, Property 8

    # Use a fresh in-memory database for each test run to ensure isolation
    import app as app_module

    _orig_start = app_module._start_scheduler
    app_module._start_scheduler = _noop_scheduler

    try:
        from app import create_app, db as _test_db
        from config import Config

        class _FreshTestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
            WTF_CSRF_ENABLED = False
            LOGIN_DISABLED = True
            SERVER_NAME = None
            BOT_API_SECRET = _CORRECT_SECRET

        fresh_app = create_app(_FreshTestConfig)
    finally:
        app_module._start_scheduler = _orig_start

    with fresh_app.app_context():
        _test_db.create_all()

    client = fresh_app.test_client()

    # Mock _stream_parse_and_insert and send_upload_notifications so we don't
    # need real Excel files. The mock returns a minimal valid result tuple:
    # (row_count, auditor_count, date_range, columns_present, dup_count, missing_count, closed_count)
    mock_parse_result = (5, 2, '2024-01-01 to 2024-01-07', {'col_a', 'col_b'}, 0, 0, 0)

    # The ingest() function imports _stream_parse_and_insert at call time via:
    #   from app.blueprints.upload import _stream_parse_and_insert
    # and send_upload_notifications via:
    #   from app.slack_notify import send_upload_notifications
    # So we patch at those module paths.
    with patch(
        'app.blueprints.upload._stream_parse_and_insert',
        return_value=mock_parse_result,
    ), patch(
        'app.slack_notify.send_upload_notifications',
        return_value=None,
    ), patch('os.path.exists', return_value=True):
        for i in range(n):
            # Use a fake file path; os.path.exists is patched to return True
            fake_path = f'/fake/path/upload_{i}.xlsx'

            response = client.post(
                '/api/bot/ingest',
                json={'file_path': fake_path, 'file_type': 'daily_revert'},
                headers={'X-Bot-Api-Secret': _CORRECT_SECRET},
            )

            assert response.status_code == 200, (
                f"Ingest call {i + 1}/{n} failed with status {response.status_code}: "
                f"{response.get_json()}"
            )

            # After each successful ingest, verify the active upload invariant
            with fresh_app.app_context():
                from app.models import Upload as UploadModel

                all_uploads = UploadModel.query.all()
                active_uploads = [u for u in all_uploads if u.is_active]
                inactive_uploads = [u for u in all_uploads if not u.is_active]

                total = len(all_uploads)
                active_count = len(active_uploads)

                assert active_count == 1, (
                    f"After ingest call {i + 1}/{n}: expected exactly 1 active Upload, "
                    f"found {active_count} active out of {total} total. "
                    f"Active IDs: {[u.id for u in active_uploads]}"
                )

                assert len(inactive_uploads) == total - 1, (
                    f"After ingest call {i + 1}/{n}: expected {total - 1} inactive Uploads, "
                    f"found {len(inactive_uploads)}."
                )

                # The most recently created upload (highest id) should be the active one
                latest_upload = max(all_uploads, key=lambda u: u.id)
                assert latest_upload.is_active, (
                    f"After ingest call {i + 1}/{n}: the most recently created Upload "
                    f"(id={latest_upload.id}) should be active, but is_active={latest_upload.is_active}."
                )
