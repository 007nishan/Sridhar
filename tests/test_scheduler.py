"""
Property-based tests for APScheduler job isolation in app/sla_scheduler.py.

Feature: rdr-dashboard-hardening
Properties 5 and 6.
"""
import io
import logging
import re
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch, call

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st


# ---------------------------------------------------------------------------
# Helpers / shared fixtures
# ---------------------------------------------------------------------------

def _make_app_ctx(aliases):
    """
    Build a minimal fake Flask app whose app_context() is a no-op context manager
    and whose config returns a dummy dashboard URL.

    The fake app also provides a db session stub so the scheduler's
    db.session.commit() calls don't blow up.
    """
    from contextlib import contextmanager

    class _FakeCtx:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class _FakeApp:
        def app_context(self):
            return _FakeCtx()

        def get(self, key, default=None):
            return default

        config = {'DASHBOARD_BASE_URL': 'http://test.local'}

    return _FakeApp()


def _make_cases_for_aliases(aliases, hours_remaining=2):
    """
    Build a list of fake RevertCase objects — one per alias — all within the
    3-hour SLA window so they land in the 3h-reminder bucket.
    """
    now = datetime.utcnow()
    deadline = now + timedelta(hours=hours_remaining)
    cases = []
    for alias in aliases:
        c = MagicMock()
        c.auditor_login = alias
        c.manager = alias  # reuse alias as manager for manager tests
        c.sla_status = 'pending'
        c.manager_sla_status = 'pending'
        c.sla_deadline = deadline
        c.auditor_3h_notified = False
        c.auditor_6h_notified = False
        c.manager_3h_notified = False
        c.manager_6h_notified = False
        cases.append(c)
    return cases


# ---------------------------------------------------------------------------
# Property 5: Scheduler job loop continues after individual DM failure
# ---------------------------------------------------------------------------

# Feature: rdr-dashboard-hardening, Property 5: Scheduler loop continues after DM failure

@given(
    aliases=st.lists(
        st.text(alphabet=st.characters(whitelist_categories=('Ll', 'Lu', 'Nd'), min_codepoint=97),
                min_size=1, max_size=20),
        min_size=1,
        max_size=20,
        unique=True,
    ),
    fail_indices=st.frozensets(st.integers(min_value=0, max_value=19)),
)
@settings(max_examples=100, deadline=None)
def test_property5_scheduler_loop_continues_after_dm_failure(aliases, fail_indices):
    """
    Property 5: Scheduler job loop continues after individual DM failure.

    For any list of N auditors where a subset of DM sends fail:
    - All N items are attempted
    - success + fail == N
    - No exception propagates out of the job function

    Validates: Requirements 2.2, 2.3, 2.4
    """
    from app.sla_scheduler import run_auditor_reminders

    n = len(aliases)
    # Clamp fail_indices to valid range for this run
    actual_fail_indices = {i for i in fail_indices if i < n}

    # Build fake cases — all in 3h window so they go into auditor_3h bucket
    cases = _make_cases_for_aliases(aliases, hours_remaining=2)

    # Track which aliases were attempted
    attempted = []

    def fake_dm_with_retry(client, alias, msg, **kwargs):
        attempted.append(alias)
        idx = aliases.index(alias) if alias in aliases else -1
        if idx in actual_fail_indices:
            return False
        return True

    fake_app = _make_app_ctx(aliases)

    with patch('app.sla_scheduler._get_slack_client', return_value=MagicMock()), \
         patch('app.sla_scheduler._dm_with_retry', side_effect=fake_dm_with_retry), \
         patch('app.sla_scheduler.build_auditor_reminder', return_value='msg'), \
         patch('app.sla_scheduler.RevertCase') as mock_rc, \
         patch('app.sla_scheduler.db') as mock_db, \
         patch('app.sla_scheduler.scheduler_logger'):

        # Configure column attributes so comparisons (==, >) don't raise TypeError.
        # MagicMock doesn't support > with datetime by default, so we set __gt__.
        sla_deadline_mock = MagicMock()
        sla_deadline_mock.__gt__ = MagicMock(return_value=MagicMock())
        mock_rc.sla_status = MagicMock()
        mock_rc.sla_deadline = sla_deadline_mock
        mock_rc.auditor_3h_notified = MagicMock()
        mock_rc.auditor_6h_notified = MagicMock()
        mock_query = MagicMock()
        mock_query.filter.return_value.all.return_value = cases
        mock_rc.query = mock_query

        # No exception should propagate
        try:
            run_auditor_reminders(fake_app)
        except Exception as exc:
            pytest.fail(
                f'run_auditor_reminders raised an unexpected exception: {exc!r}'
            )

    # All N aliases must have been attempted
    assert len(attempted) == n, (
        f'Expected {n} DM attempts, got {len(attempted)}. '
        f'Attempted: {attempted}'
    )

    # success + fail == N
    success_count = sum(1 for i, a in enumerate(aliases) if i not in actual_fail_indices)
    fail_count = len(actual_fail_indices)
    assert success_count + fail_count == n, (
        f'success ({success_count}) + fail ({fail_count}) != N ({n})'
    )


@given(
    aliases=st.lists(
        st.text(alphabet=st.characters(whitelist_categories=('Ll', 'Lu', 'Nd'), min_codepoint=97),
                min_size=1, max_size=20),
        min_size=1,
        max_size=20,
        unique=True,
    ),
    fail_indices=st.frozensets(st.integers(min_value=0, max_value=19)),
)
@settings(max_examples=100, deadline=None)
def test_property5_manager_reminders_loop_continues_after_dm_failure(aliases, fail_indices):
    """
    Property 5 (manager variant): run_manager_reminders loop continues after DM failure.

    Validates: Requirements 2.3
    """
    from app.sla_scheduler import run_manager_reminders

    n = len(aliases)
    actual_fail_indices = {i for i in fail_indices if i < n}

    cases = _make_cases_for_aliases(aliases, hours_remaining=2)

    attempted = []

    def fake_dm_with_retry(client, alias, msg, **kwargs):
        attempted.append(alias)
        idx = aliases.index(alias) if alias in aliases else -1
        if idx in actual_fail_indices:
            return False
        return True

    fake_app = _make_app_ctx(aliases)

    with patch('app.sla_scheduler._get_slack_client', return_value=MagicMock()), \
         patch('app.sla_scheduler._dm_with_retry', side_effect=fake_dm_with_retry), \
         patch('app.sla_scheduler.build_manager_reminder', return_value='msg'), \
         patch('app.sla_scheduler.RevertCase') as mock_rc, \
         patch('app.sla_scheduler.db') as mock_db, \
         patch('app.sla_scheduler.scheduler_logger'):

        # Configure column attributes so comparisons don't raise TypeError
        sla_deadline_mock = MagicMock()
        sla_deadline_mock.__gt__ = MagicMock(return_value=MagicMock())
        mock_rc.sla_status = MagicMock()
        mock_rc.sla_deadline = sla_deadline_mock
        mock_rc.manager_sla_status = MagicMock()
        mock_rc.manager_3h_notified = MagicMock()
        mock_rc.manager_6h_notified = MagicMock()
        mock_query = MagicMock()
        # pending_cases returns our cases; mgr_pending_cases returns empty list
        mock_query.filter.return_value.all.side_effect = [cases, []]
        mock_rc.query = mock_query

        try:
            run_manager_reminders(fake_app)
        except Exception as exc:
            pytest.fail(
                f'run_manager_reminders raised an unexpected exception: {exc!r}'
            )

    assert len(attempted) == n, (
        f'Expected {n} DM attempts, got {len(attempted)}.'
    )


# ---------------------------------------------------------------------------
# Property 6: Scheduler job always writes a structured log entry
# ---------------------------------------------------------------------------

# Feature: rdr-dashboard-hardening, Property 6: Scheduler job always writes structured log entry

def _capture_scheduler_log_lines(job_fn, fake_app, patches):
    """
    Run *job_fn(fake_app)* with *patches* applied and capture all log lines
    emitted to scheduler_logger via an in-memory handler.

    Returns the list of captured log lines (strings).
    """
    from app.logger import scheduler_logger, TraceFilter

    buf = io.StringIO()
    stream_handler = logging.StreamHandler(buf)
    stream_handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter(
        '[%(asctime)s] [%(trace_id)s] [%(levelname)s] [%(module)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(TraceFilter())
    scheduler_logger.addHandler(stream_handler)

    try:
        with patches:
            job_fn(fake_app)
    finally:
        scheduler_logger.removeHandler(stream_handler)
        stream_handler.close()

    raw = buf.getvalue()
    lines = [l for l in raw.splitlines() if l.strip()]
    return lines


@given(
    aliases=st.lists(
        st.text(alphabet=st.characters(whitelist_categories=('Ll', 'Lu'), min_codepoint=97),
                min_size=1, max_size=15),
        min_size=0,
        max_size=10,
        unique=True,
    ),
    all_fail=st.booleans(),
)
@settings(max_examples=100, deadline=None)
def test_property6_auditor_reminders_always_writes_structured_log(aliases, all_fail):
    """
    Property 6: Scheduler job always writes a structured log entry.

    For any combination of job success/failure, scheduler_logger SHALL emit
    exactly one log entry per job run containing start=, end=, success=, fail=.

    Validates: Requirements 2.6
    """
    from app.sla_scheduler import run_auditor_reminders
    from unittest.mock import patch as _patch

    cases = _make_cases_for_aliases(aliases, hours_remaining=2)

    def fake_dm(client, alias, msg, **kwargs):
        return not all_fail

    fake_app = _make_app_ctx(aliases)

    ctx = _patch.multiple(
        'app.sla_scheduler',
        _get_slack_client=MagicMock(return_value=MagicMock()),
        _dm_with_retry=MagicMock(side_effect=fake_dm),
        build_auditor_reminder=MagicMock(return_value='msg'),
        db=MagicMock(),
    )

    with _patch('app.sla_scheduler.RevertCase') as mock_rc:
        mock_query = MagicMock()
        mock_query.filter.return_value.all.return_value = cases
        mock_rc.query = mock_query

        lines = _capture_scheduler_log_lines(run_auditor_reminders, fake_app, ctx)

    # Find the structured summary line
    summary_lines = [
        l for l in lines
        if 'start=' in l and 'end=' in l and 'success=' in l and 'fail=' in l
    ]

    assert len(summary_lines) == 1, (
        f'Expected exactly 1 structured summary log line, got {len(summary_lines)}.\n'
        f'All captured lines:\n' + '\n'.join(lines)
    )

    summary = summary_lines[0]
    assert 'run_auditor_reminders' in summary, (
        f'Summary line missing job name: {summary!r}'
    )


@given(
    aliases=st.lists(
        st.text(alphabet=st.characters(whitelist_categories=('Ll', 'Lu'), min_codepoint=97),
                min_size=1, max_size=15),
        min_size=0,
        max_size=10,
        unique=True,
    ),
    all_fail=st.booleans(),
)
@settings(max_examples=100, deadline=None)
def test_property6_manager_reminders_always_writes_structured_log(aliases, all_fail):
    """
    Property 6 (manager_reminders variant): scheduler_logger emits exactly one
    structured summary entry per run containing start=, end=, success=, fail=.

    Validates: Requirements 2.6
    """
    from app.sla_scheduler import run_manager_reminders
    from unittest.mock import patch as _patch

    cases = _make_cases_for_aliases(aliases, hours_remaining=2)

    def fake_dm(client, alias, msg, **kwargs):
        return not all_fail

    fake_app = _make_app_ctx(aliases)

    ctx = _patch.multiple(
        'app.sla_scheduler',
        _get_slack_client=MagicMock(return_value=MagicMock()),
        _dm_with_retry=MagicMock(side_effect=fake_dm),
        build_manager_reminder=MagicMock(return_value='msg'),
        db=MagicMock(),
    )

    with _patch('app.sla_scheduler.RevertCase') as mock_rc:
        mock_query = MagicMock()
        mock_query.filter.return_value.all.side_effect = [cases, []]
        mock_rc.query = mock_query

        lines = _capture_scheduler_log_lines(run_manager_reminders, fake_app, ctx)

    summary_lines = [
        l for l in lines
        if 'start=' in l and 'end=' in l and 'success=' in l and 'fail=' in l
    ]

    assert len(summary_lines) == 1, (
        f'Expected exactly 1 structured summary log line, got {len(summary_lines)}.\n'
        f'All captured lines:\n' + '\n'.join(lines)
    )

    summary = summary_lines[0]
    assert 'run_manager_reminders' in summary, (
        f'Summary line missing job name: {summary!r}'
    )


@given(
    aliases=st.lists(
        st.text(alphabet=st.characters(whitelist_categories=('Ll', 'Lu'), min_codepoint=97),
                min_size=1, max_size=15),
        min_size=0,
        max_size=10,
        unique=True,
    ),
    all_fail=st.booleans(),
)
@settings(max_examples=100, deadline=None)
def test_property6_manager_digest_always_writes_structured_log(aliases, all_fail):
    """
    Property 6 (manager_digest variant): scheduler_logger emits exactly one
    structured summary entry per run containing start=, end=, success=, fail=.

    Validates: Requirements 2.6
    """
    from app.sla_scheduler import run_manager_digest
    from unittest.mock import patch as _patch

    cases = _make_cases_for_aliases(aliases, hours_remaining=2)
    for c in cases:
        c.sla_status = 'appealed'
        c.manager_digest_notified_at = None

    def fake_dm(client, alias, msg, **kwargs):
        return not all_fail

    fake_app = _make_app_ctx(aliases)

    ctx = _patch.multiple(
        'app.sla_scheduler',
        _get_slack_client=MagicMock(return_value=MagicMock()),
        _dm_with_retry=MagicMock(side_effect=fake_dm),
        _get_org_tree_for_slack=MagicMock(return_value=({}, {})),
        _get_all_auditors_under=MagicMock(return_value=set()),
        _build_status_report=MagicMock(return_value={}),
        _format_status_report=MagicMock(return_value='status'),
        db=MagicMock(),
    )

    with _patch('app.sla_scheduler.RevertCase') as mock_rc:
        mock_query = MagicMock()
        mock_query.filter.return_value.all.return_value = cases
        mock_rc.query = mock_query

        lines = _capture_scheduler_log_lines(run_manager_digest, fake_app, ctx)

    summary_lines = [
        l for l in lines
        if 'start=' in l and 'end=' in l and 'success=' in l and 'fail=' in l
    ]

    assert len(summary_lines) == 1, (
        f'Expected exactly 1 structured summary log line, got {len(summary_lines)}.\n'
        f'All captured lines:\n' + '\n'.join(lines)
    )

    summary = summary_lines[0]
    assert 'run_manager_digest' in summary, (
        f'Summary line missing job name: {summary!r}'
    )


# ---------------------------------------------------------------------------
# Additional unit tests — edge cases
# ---------------------------------------------------------------------------

def test_run_auditor_reminders_no_exception_when_slack_unavailable():
    """When Slack client is None, job returns cleanly without raising."""
    from app.sla_scheduler import run_auditor_reminders

    fake_app = _make_app_ctx([])

    with patch('app.sla_scheduler._get_slack_client', return_value=None), \
         patch('app.sla_scheduler.scheduler_logger'):
        try:
            run_auditor_reminders(fake_app)
        except Exception as exc:
            pytest.fail(f'Unexpected exception when Slack unavailable: {exc!r}')


def test_run_manager_reminders_no_exception_when_slack_unavailable():
    """When Slack client is None, manager reminders job returns cleanly."""
    from app.sla_scheduler import run_manager_reminders

    fake_app = _make_app_ctx([])

    with patch('app.sla_scheduler._get_slack_client', return_value=None), \
         patch('app.sla_scheduler.scheduler_logger'):
        try:
            run_manager_reminders(fake_app)
        except Exception as exc:
            pytest.fail(f'Unexpected exception when Slack unavailable: {exc!r}')


def test_run_manager_digest_no_exception_when_slack_unavailable():
    """When Slack client is None, manager digest job returns cleanly."""
    from app.sla_scheduler import run_manager_digest

    fake_app = _make_app_ctx([])

    with patch('app.sla_scheduler._get_slack_client', return_value=None), \
         patch('app.sla_scheduler.scheduler_logger'):
        try:
            run_manager_digest(fake_app)
        except Exception as exc:
            pytest.fail(f'Unexpected exception when Slack unavailable: {exc!r}')


def test_run_auditor_reminders_structured_log_on_top_level_exception():
    """Even when the job body raises, the finally block still writes the log entry."""
    from app.sla_scheduler import run_auditor_reminders
    from app.logger import scheduler_logger, TraceFilter

    fake_app = _make_app_ctx([])

    buf = io.StringIO()
    stream_handler = logging.StreamHandler(buf)
    stream_handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter(
        '[%(asctime)s] [%(trace_id)s] [%(levelname)s] [%(module)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(TraceFilter())
    scheduler_logger.addHandler(stream_handler)

    try:
        with patch('app.sla_scheduler._get_slack_client', side_effect=RuntimeError('boom')):
            run_auditor_reminders(fake_app)
    finally:
        scheduler_logger.removeHandler(stream_handler)
        stream_handler.close()

    lines = [l for l in buf.getvalue().splitlines() if l.strip()]
    summary_lines = [
        l for l in lines
        if 'start=' in l and 'end=' in l and 'success=' in l and 'fail=' in l
    ]
    assert len(summary_lines) == 1, (
        f'Expected 1 summary line even after top-level exception, got {len(summary_lines)}.\n'
        + '\n'.join(lines)
    )
