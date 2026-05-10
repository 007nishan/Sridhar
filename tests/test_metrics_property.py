# Feature: rdr-replan, Property 2: Pre-Appeal Quality denominator guard
# Feature: rdr-replan, Property 3: QC Override Rate denominator guard
"""
Property 2: Pre-Appeal Quality denominator guard

For any list of RevertCase objects (including the empty list),
_calc_pre_appeal_quality(cases) SHALL return a float in [0.0, 100.0]
and SHALL NOT raise a ZeroDivisionError. When the list is empty,
the result SHALL be 0.0.

Validates: Requirements 2.3, 2.5

---

Property 3: QC Override Rate denominator guard

For any list of RevertCase objects (including lists where no case has
manager_action_type in {'approve', 'approve_edit'}),
_calc_qc_override_rate(cases) SHALL return a float in [0.0, 100.0]
and SHALL NOT raise a ZeroDivisionError. When no manager-approved
cases exist, the result SHALL be 0.0.

Validates: Requirements 9.3, 9.4
"""
import sys
import os
from unittest.mock import patch, MagicMock

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

# Ensure project root is on sys.path
project_root = os.path.join(os.path.dirname(__file__), '..')
if project_root not in sys.path:
    sys.path.insert(0, project_root)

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
        LOGIN_DISABLED = True
        SERVER_NAME = None

    _app = create_app(_TestConfig)
finally:
    app_module._start_scheduler = _original_start


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

QC2_JUDGEMENTS = [
    'AUDITOR_INCORRECT',
    'BOTH_INCORRECT',
    'CORRECT',
    'QC_INCORRECT',
    None,
]

MANAGER_ACTION_TYPES = [
    'approve',
    'approve_edit',
    'reject',
    None,
]


def _make_case(qc2_judgement=None, manager_action_type=None,
               address_id=None, audit_date=None, auditor_login=None):
    """Build a minimal mock RevertCase object."""
    case = MagicMock()
    case.qc2_judgement = qc2_judgement
    case.manager_action_type = manager_action_type
    case.address_id = address_id or 'addr_001'
    case.audit_date = audit_date or '2024-01-01'
    case.auditor_login = auditor_login or 'auditor_a'
    return case


@st.composite
def case_strategy(draw):
    """Generate a mock RevertCase with qc2_judgement and manager_action_type."""
    qc2 = draw(st.sampled_from(QC2_JUDGEMENTS))
    mat = draw(st.sampled_from(MANAGER_ACTION_TYPES))
    addr = draw(st.text(min_size=1, max_size=20, alphabet='abcdefghijklmnopqrstuvwxyz0123456789_'))
    date = draw(st.just('2024-01-01'))
    login = draw(st.text(min_size=1, max_size=20, alphabet='abcdefghijklmnopqrstuvwxyz_'))
    return _make_case(
        qc2_judgement=qc2,
        manager_action_type=mat,
        address_id=addr,
        audit_date=date,
        auditor_login=login,
    )


# ---------------------------------------------------------------------------
# Property 2: Pre-Appeal Quality denominator guard
# ---------------------------------------------------------------------------

@given(st.lists(case_strategy()))
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_pre_appeal_quality_denominator_guard(cases):
    """
    **Validates: Requirements 2.3, 2.5**

    For any list of RevertCase objects (including the empty list),
    _calc_pre_appeal_quality(cases) SHALL:
    - Return a float in [0.0, 100.0]
    - NOT raise ZeroDivisionError
    - Return 0.0 when the list is empty
    """
    from app.blueprints.dashboard import _calc_pre_appeal_quality

    result = _calc_pre_appeal_quality(cases)

    assert isinstance(result, float), (
        f"Expected float, got {type(result).__name__}: {result!r}"
    )
    assert 0.0 <= result <= 100.0, (
        f"Result {result} is outside [0.0, 100.0]"
    )
    if len(cases) == 0:
        assert result == 0.0, (
            f"Expected 0.0 for empty list, got {result}"
        )


# ---------------------------------------------------------------------------
# Property 3: QC Override Rate denominator guard
# ---------------------------------------------------------------------------

@given(st.lists(case_strategy()))
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_qc_override_rate_denominator_guard(cases):
    """
    **Validates: Requirements 9.3, 9.4**

    For any list of RevertCase objects (including lists where no case has
    manager_action_type in {'approve', 'approve_edit'}),
    _calc_qc_override_rate(cases) SHALL:
    - Return a float in [0.0, 100.0]
    - NOT raise ZeroDivisionError
    - Return 0.0 when no manager-approved cases exist
    """
    from app.blueprints.dashboard import _calc_qc_override_rate
    from app.models import CaseLifecycle

    # Mock the CaseLifecycle.query to avoid needing a real DB for this property
    # (the function queries CaseLifecycle for final_judgement = 'Rejected')
    with _app.app_context():
        # Use an empty DB — no CaseLifecycle rows means numerator = 0
        _db.drop_all()
        _db.create_all()

        result = _calc_qc_override_rate(cases)

    assert isinstance(result, float), (
        f"Expected float, got {type(result).__name__}: {result!r}"
    )
    assert 0.0 <= result <= 100.0, (
        f"Result {result} is outside [0.0, 100.0]"
    )

    # When no manager-approved cases exist, result must be 0.0
    has_approved = any(
        c.manager_action_type in ('approve', 'approve_edit') for c in cases
    )
    if not has_approved:
        assert result == 0.0, (
            f"Expected 0.0 when no approved cases, got {result}"
        )
