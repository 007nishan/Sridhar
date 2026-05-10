# Feature: rdr-replan, Property 7
"""
Property 7: Re-appeal action returns 400

For any RevertCase in any state, submitting action = "reappeal" to
POST /sla/action/<case_id> SHALL return HTTP 400 with {"error": "invalid action"}.

Validates: Requirements 4.2, 7.4
"""
import sys
import os
import json
from unittest.mock import patch, MagicMock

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

try:
    from app import create_app, db as _db
    from config import Config

    class _TestConfig(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
        WTF_CSRF_ENABLED = False
        LOGIN_DISABLED = True   # Flask-Login: bypass @login_required
        SERVER_NAME = None

    _app = create_app(_TestConfig)
finally:
    app_module._start_scheduler = _original_start


# ---------------------------------------------------------------------------
# Helper: mock current_user as an auditor
# ---------------------------------------------------------------------------

def _make_mock_user(username='test_auditor', role='auditor'):
    """Return a mock user object that satisfies the sla.py role checks."""
    user = MagicMock()
    user.username = username
    user.role = role
    user.is_authenticated = True
    user.is_active = True
    user.is_anonymous = False
    return user


_MOCK_AUDITOR = _make_mock_user(username='test_auditor', role='auditor')


# ---------------------------------------------------------------------------
# Property 7: Re-appeal action always returns 400
# ---------------------------------------------------------------------------

@given(
    # SQLite INTEGER is 64-bit signed; cap at 2^31-1 to stay safe
    st.integers(min_value=1, max_value=2 ** 31 - 1)
)
@settings(
    max_examples=50,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_reappeal_action_returns_400(case_id):
    """
    **Validates: Requirements 4.2, 7.4**

    For any RevertCase in any state, submitting action = "reappeal" to
    POST /sla/action/<case_id> SHALL return HTTP 400 with
    {"error": "invalid action"}.

    Uses a seeded test case created in the in-memory DB.
    """
    from app import db
    from app.models import RevertCase, Upload, User

    with _app.app_context():
        # Reset DB state for each example
        db.drop_all()
        db.create_all()

        # Create supporting rows
        user = User(username='test_auditor', role='auditor')
        db.session.add(user)
        db.session.flush()

        upload = Upload(
            filename='test.xlsx',
            uploaded_by=user.id,
            row_count=1,
            auditor_count=1,
            is_active=True,
        )
        db.session.add(upload)
        db.session.flush()

        case = RevertCase(
            id=case_id,
            upload_id=upload.id,
            auditor_login='test_auditor',
            sla_status='pending',
            cycle_stage='appeal_pending',
        )
        db.session.add(case)
        db.session.commit()

    # Patch current_user so role checks pass, then make the request
    with patch('app.blueprints.sla.current_user', _MOCK_AUDITOR):
        client = _app.test_client()
        response = client.post(
            f'/sla/action/{case_id}',
            data=json.dumps({'action': 'reappeal'}),
            content_type='application/json',
        )

    assert response.status_code == 400, (
        f"Expected HTTP 400 for action='reappeal' on case_id={case_id}, "
        f"got {response.status_code}"
    )
    body = response.get_json()
    assert body == {'error': 'invalid action'}, (
        f"Expected {{'error': 'invalid action'}}, got {body!r}"
    )
