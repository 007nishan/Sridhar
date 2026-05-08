# Feature: rdr-dashboard-hardening, Property 10: Phase 2 SLA deadline reset
"""
Property 10: Phase 2 upload resets sla_deadline to upload_time + 48h for open cases.

Tests the logic directly without the full upload pipeline by simulating the
reset logic from _stream_parse_and_insert() and _upsert_lifecycle().

Validates: Requirements 5.3, 5.4, 5.5, 5.6
"""
from datetime import datetime, timedelta
from hypothesis import given, settings
from hypothesis import strategies as st


# ── Helpers that mirror the production logic ─────────────────────────────────

class _MockRevertCase:
    """Minimal stand-in for RevertCase."""
    def __init__(self, sla_deadline):
        self.sla_deadline = sla_deadline
        self.sla_status = 'pending'


class _MockLifecycle:
    """Minimal stand-in for CaseLifecycle."""
    def __init__(self, is_closed):
        self.is_closed = is_closed


def _apply_phase2_reset_stream(existing, upload_time, lc_check, row_phase):
    """
    Mirrors the reset block added to _stream_parse_and_insert() in the else
    branch (existing case with changes detected).

    Returns the (possibly mutated) existing object.
    """
    if row_phase == 'phase2' and not (lc_check and lc_check.is_closed):
        existing.sla_deadline = upload_time + timedelta(hours=48)
        existing.sla_status = 'pending'
    return existing


def _apply_phase2_reset_lifecycle(rc, sla_deadline, current_phase, row_phase):
    """
    Mirrors the reset block added to _upsert_lifecycle() when promoting
    phase1 → phase2.

    Returns the (possibly mutated) rc object.
    """
    if current_phase == 'phase1' and row_phase == 'phase2':
        if rc:
            rc.sla_deadline = sla_deadline
            rc.sla_status = 'pending'
    return rc


# ── Strategy helpers ─────────────────────────────────────────────────────────

# Generate arbitrary datetimes in a reasonable range
_datetime_st = st.datetimes(
    min_value=datetime(2020, 1, 1),
    max_value=datetime(2030, 12, 31),
)


# ── Property 10a: stream reset — open case ───────────────────────────────────

@given(
    upload_time=_datetime_st,
    existing_sla_deadline=_datetime_st,
)
@settings(max_examples=200)
def test_phase2_stream_reset_open_case(upload_time, existing_sla_deadline):
    """
    **Validates: Requirements 5.3, 5.5**

    For any Phase 2 upload with an open case (is_closed=False),
    sla_deadline MUST be reset to upload_time + 48h.
    """
    existing = _MockRevertCase(sla_deadline=existing_sla_deadline)
    lc_check = _MockLifecycle(is_closed=False)

    _apply_phase2_reset_stream(existing, upload_time, lc_check, row_phase='phase2')

    expected = upload_time + timedelta(hours=48)
    assert existing.sla_deadline == expected, (
        f"Expected sla_deadline={expected}, got {existing.sla_deadline}"
    )
    assert existing.sla_status == 'pending'


# ── Property 10b: stream reset — closed case is NOT modified ─────────────────

@given(
    upload_time=_datetime_st,
    existing_sla_deadline=_datetime_st,
)
@settings(max_examples=200)
def test_phase2_stream_reset_closed_case_not_modified(upload_time, existing_sla_deadline):
    """
    **Validates: Requirements 5.6**

    When is_closed=True, sla_deadline MUST NOT be modified.
    """
    existing = _MockRevertCase(sla_deadline=existing_sla_deadline)
    lc_check = _MockLifecycle(is_closed=True)

    _apply_phase2_reset_stream(existing, upload_time, lc_check, row_phase='phase2')

    assert existing.sla_deadline == existing_sla_deadline, (
        f"Closed case sla_deadline should not change: "
        f"expected {existing_sla_deadline}, got {existing.sla_deadline}"
    )


# ── Property 10c: stream reset — phase1 row is NOT modified ──────────────────

@given(
    upload_time=_datetime_st,
    existing_sla_deadline=_datetime_st,
)
@settings(max_examples=200)
def test_phase1_stream_reset_not_applied(upload_time, existing_sla_deadline):
    """
    Phase 1 rows must not have their sla_deadline reset by the Phase 2 logic.
    """
    existing = _MockRevertCase(sla_deadline=existing_sla_deadline)
    lc_check = _MockLifecycle(is_closed=False)

    _apply_phase2_reset_stream(existing, upload_time, lc_check, row_phase='phase1')

    assert existing.sla_deadline == existing_sla_deadline, (
        f"Phase 1 row sla_deadline should not change: "
        f"expected {existing_sla_deadline}, got {existing.sla_deadline}"
    )


# ── Property 10d: lifecycle promotion reset — open case ──────────────────────

@given(
    upload_time=_datetime_st,
    existing_sla_deadline=_datetime_st,
)
@settings(max_examples=200)
def test_phase2_lifecycle_promotion_resets_deadline(upload_time, existing_sla_deadline):
    """
    **Validates: Requirements 5.4**

    When _upsert_lifecycle promotes phase1 → phase2, the RevertCase
    sla_deadline MUST be set to upload_time + 48h.
    """
    rc = _MockRevertCase(sla_deadline=existing_sla_deadline)
    sla_deadline = upload_time + timedelta(hours=48)

    _apply_phase2_reset_lifecycle(rc, sla_deadline, current_phase='phase1', row_phase='phase2')

    assert rc.sla_deadline == sla_deadline, (
        f"Expected sla_deadline={sla_deadline}, got {rc.sla_deadline}"
    )
    assert rc.sla_status == 'pending'


# ── Property 10e: lifecycle — no promotion when already phase2 ───────────────

@given(
    upload_time=_datetime_st,
    existing_sla_deadline=_datetime_st,
)
@settings(max_examples=200)
def test_phase2_lifecycle_no_promotion_when_already_phase2(upload_time, existing_sla_deadline):
    """
    When the lifecycle is already phase2, the _upsert_lifecycle promotion
    block does NOT fire, so the RevertCase deadline is not changed by that
    block (the stream reset block handles it instead).
    """
    rc = _MockRevertCase(sla_deadline=existing_sla_deadline)
    sla_deadline = upload_time + timedelta(hours=48)

    _apply_phase2_reset_lifecycle(rc, sla_deadline, current_phase='phase2', row_phase='phase2')

    # The promotion block should NOT have fired
    assert rc.sla_deadline == existing_sla_deadline, (
        f"Already-phase2 lifecycle should not re-promote: "
        f"expected {existing_sla_deadline}, got {rc.sla_deadline}"
    )


# ── Property 10f: stream reset — no lc_check (None) still resets ─────────────

@given(
    upload_time=_datetime_st,
    existing_sla_deadline=_datetime_st,
)
@settings(max_examples=200)
def test_phase2_stream_reset_no_lifecycle_still_resets(upload_time, existing_sla_deadline):
    """
    **Validates: Requirements 5.3**

    When lc_check is None (no lifecycle row yet), the reset still applies
    because `not (None and ...)` is True.
    """
    existing = _MockRevertCase(sla_deadline=existing_sla_deadline)

    _apply_phase2_reset_stream(existing, upload_time, lc_check=None, row_phase='phase2')

    expected = upload_time + timedelta(hours=48)
    assert existing.sla_deadline == expected, (
        f"Expected sla_deadline={expected}, got {existing.sla_deadline}"
    )
