"""
Property-based tests for _dm_with_retry in app/slack_notify.py.

Feature: rdr-dashboard-hardening
"""
import time
from unittest.mock import MagicMock, patch, call

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_dm_side_effect(success_on_attempt):
    """Return a side_effect list: False for attempts < success_on_attempt, True on it."""
    effects = [False] * (success_on_attempt - 1) + [True]
    return effects


def _make_fail_n_side_effect(num_failures):
    """Return a side_effect list: False for num_failures times, then True (if < 3)."""
    if num_failures >= 3:
        return [False, False, False]
    return [False] * num_failures + [True]


# ---------------------------------------------------------------------------
# Property 8: _dm_with_retry stops on first success and returns True
# ---------------------------------------------------------------------------

# Feature: rdr-dashboard-hardening, Property 8: _dm_with_retry stops on first success

@given(success_on_attempt=st.integers(min_value=1, max_value=3))
@settings(max_examples=50, deadline=None)
def test_dm_with_retry_stops_on_first_success(success_on_attempt):
    """
    Property 8: _dm_with_retry stops on first success and returns True.

    For any attempt index K (1 ≤ K ≤ max_retries) where _dm() succeeds,
    _dm_with_retry SHALL return True and SHALL have called _dm() exactly K times.

    Validates: Requirements 4.5
    """
    from app.slack_notify import _dm_with_retry

    side_effects = _make_dm_side_effect(success_on_attempt)
    mock_client = MagicMock()

    with patch('app.slack_notify._dm', side_effect=side_effects) as mock_dm, \
         patch('app.slack_notify._time') as mock_time, \
         patch('app.slack_notify.app_logger'):

        result = _dm_with_retry(mock_client, 'test_alias', 'test message', max_retries=3)

    # Must return True when a success occurs
    assert result is True, (
        f"Expected True when _dm succeeds on attempt {success_on_attempt}, got {result}"
    )

    # Must have called _dm exactly success_on_attempt times (no extra attempts after success)
    assert mock_dm.call_count == success_on_attempt, (
        f"Expected _dm called {success_on_attempt} time(s), "
        f"but was called {mock_dm.call_count} time(s)"
    )


# ---------------------------------------------------------------------------
# Property 9: _dm_with_retry uses correct exponential backoff delays
# ---------------------------------------------------------------------------

# Feature: rdr-dashboard-hardening, Property 9: exponential backoff delays

@given(num_failures=st.integers(min_value=1, max_value=3))
@settings(max_examples=50, deadline=None)
def test_dm_with_retry_exponential_backoff_delays(num_failures):
    """
    Property 9: _dm_with_retry uses correct exponential backoff delays.

    For any sequence of consecutive failures, the sleep durations between
    attempts SHALL be exactly [2, 4, 8] seconds for attempts 1→2, 2→3, 3→4.

    Validates: Requirements 4.2, 4.3, 4.4
    """
    from app.slack_notify import _dm_with_retry

    side_effects = _make_fail_n_side_effect(num_failures)
    mock_client = MagicMock()
    expected_delays = [2, 4, 8][:num_failures]

    with patch('app.slack_notify._dm', side_effect=side_effects), \
         patch('app.slack_notify._time') as mock_time, \
         patch('app.slack_notify.app_logger'):

        _dm_with_retry(mock_client, 'test_alias', 'test message', max_retries=3)

    # Collect the actual sleep calls
    actual_sleep_calls = [c.args[0] for c in mock_time.sleep.call_args_list]

    assert actual_sleep_calls == expected_delays, (
        f"Expected sleep calls {expected_delays} for {num_failures} failure(s), "
        f"but got {actual_sleep_calls}"
    )


# ---------------------------------------------------------------------------
# Additional unit tests for edge cases
# ---------------------------------------------------------------------------

def test_dm_with_retry_all_fail_returns_false():
    """When all max_retries attempts fail, _dm_with_retry returns False without raising."""
    from app.slack_notify import _dm_with_retry

    mock_client = MagicMock()

    with patch('app.slack_notify._dm', return_value=False), \
         patch('app.slack_notify._time'), \
         patch('app.slack_notify.app_logger'):

        result = _dm_with_retry(mock_client, 'alias', 'msg', max_retries=3)

    assert result is False


def test_dm_with_retry_first_attempt_success():
    """When first attempt succeeds, _dm is called exactly once and returns True."""
    from app.slack_notify import _dm_with_retry

    mock_client = MagicMock()

    with patch('app.slack_notify._dm', return_value=True) as mock_dm, \
         patch('app.slack_notify._time') as mock_time, \
         patch('app.slack_notify.app_logger'):

        result = _dm_with_retry(mock_client, 'alias', 'msg', max_retries=3)

    assert result is True
    assert mock_dm.call_count == 1
    # No sleep on first-attempt success
    mock_time.sleep.assert_not_called()


def test_dm_with_retry_no_exception_on_all_failures():
    """_dm_with_retry never raises even when all attempts fail."""
    from app.slack_notify import _dm_with_retry

    mock_client = MagicMock()

    with patch('app.slack_notify._dm', return_value=False), \
         patch('app.slack_notify._time'), \
         patch('app.slack_notify.app_logger'):

        try:
            result = _dm_with_retry(mock_client, 'alias', 'msg', max_retries=3)
        except Exception as exc:
            pytest.fail(f"_dm_with_retry raised an unexpected exception: {exc}")

    assert result is False
