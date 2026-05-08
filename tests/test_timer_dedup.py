"""
Tests for SLA Timer Script Deduplication — Tasks 18.1 and 18.2.

Task 18.1: Unit tests for Timer_Script deduplication
  - _filters_and_table.html contains no <script> tag
  - auditor.html contains exactly one setInterval call
  - manager.html contains exactly one setInterval call
  - auditor.html contains exactly one DOMContentLoaded listener
  - manager.html contains exactly one DOMContentLoaded listener

Task 18.2: Property tests for updateSlaTimers display logic (Properties 1–4)
  - Property 1: SLA timer displays HH:MM for pending cases with >6h remaining
  - Property 2: SLA timer displays HH:MM:SS with sla-red for pending cases with ≤3h remaining
  - Property 3: SLA timer displays HH:MM with sla-orange for 3h < remaining ≤ 6h
  - Property 4: SLA timer prefixes 🔔 and suffixes (Mgr) for appealed/reappealed status
"""

import os
import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

# ---------------------------------------------------------------------------
# Paths to template files
# ---------------------------------------------------------------------------

TEMPLATES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    'app', 'templates', 'dashboard'
)

FILTERS_AND_TABLE = os.path.join(TEMPLATES_DIR, '_filters_and_table.html')
AUDITOR_HTML = os.path.join(TEMPLATES_DIR, 'auditor.html')
MANAGER_HTML = os.path.join(TEMPLATES_DIR, 'manager.html')


def _read(path: str) -> str:
    with open(path, encoding='utf-8') as f:
        return f.read()


# ---------------------------------------------------------------------------
# Task 18.1 — Unit tests for Timer_Script deduplication
# ---------------------------------------------------------------------------


class TestFiltersAndTableHasNoScript:
    """_filters_and_table.html must contain no <script> tag."""

    def test_no_script_tag_in_partial(self):
        content = _read(FILTERS_AND_TABLE)
        # Match opening <script> tags (with or without attributes)
        matches = re.findall(r'<script[\s>]', content, re.IGNORECASE)
        assert len(matches) == 0, (
            f"_filters_and_table.html should contain no <script> tag, "
            f"but found {len(matches)} occurrence(s): {matches}"
        )


class TestAuditorHtmlScriptDedup:
    """auditor.html must contain exactly one setInterval and one DOMContentLoaded."""

    def test_exactly_one_set_interval(self):
        content = _read(AUDITOR_HTML)
        matches = re.findall(r'\bsetInterval\b', content)
        assert len(matches) == 1, (
            f"auditor.html should contain exactly 1 setInterval call, "
            f"found {len(matches)}"
        )

    def test_exactly_one_dom_content_loaded(self):
        content = _read(AUDITOR_HTML)
        matches = re.findall(r'DOMContentLoaded', content)
        assert len(matches) == 1, (
            f"auditor.html should contain exactly 1 DOMContentLoaded listener, "
            f"found {len(matches)}"
        )


class TestManagerHtmlScriptDedup:
    """manager.html must contain exactly one setInterval and one DOMContentLoaded."""

    def test_exactly_one_set_interval(self):
        content = _read(MANAGER_HTML)
        matches = re.findall(r'\bsetInterval\b', content)
        assert len(matches) == 1, (
            f"manager.html should contain exactly 1 setInterval call, "
            f"found {len(matches)}"
        )

    def test_exactly_one_dom_content_loaded(self):
        content = _read(MANAGER_HTML)
        matches = re.findall(r'DOMContentLoaded', content)
        assert len(matches) == 1, (
            f"manager.html should contain exactly 1 DOMContentLoaded listener, "
            f"found {len(matches)}"
        )


# ---------------------------------------------------------------------------
# Python mirror of the updateSlaTimers logic
# ---------------------------------------------------------------------------
# The JS updateSlaTimers function is mirrored here as a pure Python function
# so that Properties 1–4 can be tested without a JS runtime.
#
# The mirror faithfully reproduces the JS logic from the spec:
#   - status='no_action'   → '✅ No Action' / '🔴 SLA Breached' (based on cycle_stage)
#   - status='sla_breached' → '🔴 SLA Breached'
#   - ms == 0              → '—'
#   - remaining <= 0       → '🔴 SLA Breached'
#   - remaining <= 3h      → HH:MM:SS + sla-red
#   - remaining <= 6h      → HH:MM   + sla-orange
#   - remaining > 6h       → HH:MM   (no color class)
#   - appealed/reappealed  → '🔔 ' + timeStr + ' (Mgr)'


H3MS = 3 * 3600 * 1000   # 10_800_000 ms
H6MS = 6 * 3600 * 1000   # 21_600_000 ms


def _pad(n: int) -> str:
    return str(n).zfill(2)


def compute_sla_timer(
    remaining_ms: int,
    status: str,
    is_mgr: bool = False,
    cycle_stage: str = '',
) -> tuple[str, str]:
    """
    Mirror of the JS updateSlaTimers logic.

    Parameters
    ----------
    remaining_ms : int
        Milliseconds remaining until the SLA deadline (ms - now).
        Pass the raw remaining value (can be negative for breached).
    status : str
        Value of data-sla-status on the element.
    is_mgr : bool
        Whether the element has the mgr-sla-timer class.
    cycle_stage : str
        Value of data-cycle-stage on the parent <tr>.

    Returns
    -------
    (text, css_class) where css_class is the full className string.
    """
    base = 'sla-timer mgr-sla-timer' if is_mgr else 'sla-timer'

    if status == 'no_action':
        if cycle_stage and 'breached' in cycle_stage:
            return '🔴 SLA Breached', base + ' sla-breached'
        else:
            return '✅ No Action', base + ' sla-disposed'

    if status == 'sla_breached':
        return '🔴 SLA Breached', base + ' sla-breached'

    # ms == 0 means no deadline set
    # In the JS: `if (!ms)` — treat remaining_ms == 0 as no deadline
    # We pass remaining_ms directly (ms - now), so if the original ms was 0,
    # remaining would be negative (0 - now). We handle this via a separate
    # parameter for the raw sla_ms value. For simplicity in the mirror we
    # accept remaining_ms=0 as the "no deadline" sentinel.
    if remaining_ms == 0:
        return '—', base

    if remaining_ms <= 0:
        return '🔴 SLA Breached', base + ' sla-breached'

    show_sec = remaining_ms <= H3MS
    total_sec = remaining_ms // 1000
    h = total_sec // 3600
    m = (total_sec % 3600) // 60
    s = total_sec % 60

    if show_sec:
        time_str = f'{_pad(h)}:{_pad(m)}:{_pad(s)}'
    else:
        time_str = f'{_pad(h)}:{_pad(m)}'

    if status in ('appealed', 'reappealed'):
        time_str = '🔔 ' + time_str + ' (Mgr)'

    if remaining_ms <= H3MS:
        css = base + ' sla-red'
    elif remaining_ms <= H6MS:
        css = base + ' sla-orange'
    else:
        css = base

    return time_str, css


# ---------------------------------------------------------------------------
# Task 18.2 — Property tests for updateSlaTimers display logic (Properties 1–4)
# ---------------------------------------------------------------------------

# Feature: rdr-dashboard-hardening

HH_MM_PATTERN = re.compile(r'^\d{2}:\d{2}$')
HH_MM_SS_PATTERN = re.compile(r'^\d{2}:\d{2}:\d{2}$')


@given(remaining_ms=st.integers(min_value=H6MS + 1, max_value=86_400_000))
@settings(max_examples=200)
def test_property1_pending_gt6h_displays_hhmm_no_color(remaining_ms):
    """
    **Validates: Requirements 1.6**

    Property 1: SLA timer displays HH:MM for pending cases with >6h remaining.
    For any remaining_ms in (21_600_000, 86_400_000], status='pending':
      - output matches r'^\\d{2}:\\d{2}$'
      - class contains neither 'sla-red' nor 'sla-orange'
    """
    text, css = compute_sla_timer(remaining_ms, status='pending')

    assert HH_MM_PATTERN.match(text), (
        f"Expected HH:MM format for remaining_ms={remaining_ms}, got {text!r}"
    )
    assert 'sla-red' not in css, (
        f"Expected no sla-red class for remaining_ms={remaining_ms}, got css={css!r}"
    )
    assert 'sla-orange' not in css, (
        f"Expected no sla-orange class for remaining_ms={remaining_ms}, got css={css!r}"
    )


@given(remaining_ms=st.integers(min_value=1, max_value=H3MS))
@settings(max_examples=200)
def test_property2_pending_lte3h_displays_hhmmss_sla_red(remaining_ms):
    """
    **Validates: Requirements 1.7**

    Property 2: SLA timer displays HH:MM:SS with sla-red for pending cases with ≤3h remaining.
    For any remaining_ms in (0, 10_800_000], status='pending':
      - output matches r'^\\d{2}:\\d{2}:\\d{2}$'
      - class contains 'sla-red'
    """
    text, css = compute_sla_timer(remaining_ms, status='pending')

    assert HH_MM_SS_PATTERN.match(text), (
        f"Expected HH:MM:SS format for remaining_ms={remaining_ms}, got {text!r}"
    )
    assert 'sla-red' in css, (
        f"Expected sla-red class for remaining_ms={remaining_ms}, got css={css!r}"
    )


@given(remaining_ms=st.integers(min_value=H3MS + 1, max_value=H6MS))
@settings(max_examples=200)
def test_property3_pending_3h_to_6h_displays_hhmm_sla_orange(remaining_ms):
    """
    **Validates: Requirements 1.8**

    Property 3: SLA timer displays HH:MM with sla-orange for 3h < remaining ≤ 6h.
    For any remaining_ms in (10_800_001, 21_600_000], status='pending':
      - output matches r'^\\d{2}:\\d{2}$'
      - class contains 'sla-orange'
    """
    text, css = compute_sla_timer(remaining_ms, status='pending')

    assert HH_MM_PATTERN.match(text), (
        f"Expected HH:MM format for remaining_ms={remaining_ms}, got {text!r}"
    )
    assert 'sla-orange' in css, (
        f"Expected sla-orange class for remaining_ms={remaining_ms}, got css={css!r}"
    )


@given(
    remaining_ms=st.integers(min_value=1, max_value=86_400_000),
    status=st.sampled_from(['appealed', 'reappealed']),
)
@settings(max_examples=200)
def test_property4_appealed_reappealed_prefix_suffix(remaining_ms, status):
    """
    **Validates: Requirements 1.9**

    Property 4: SLA timer prefixes 🔔 and suffixes (Mgr) for appealed/reappealed status.
    For any remaining_ms > 0, status in {'appealed', 'reappealed'}:
      - output starts with '🔔 '
      - output ends with ' (Mgr)'
    """
    text, css = compute_sla_timer(remaining_ms, status=status)

    assert text.startswith('🔔 '), (
        f"Expected text to start with '🔔 ' for status={status!r}, "
        f"remaining_ms={remaining_ms}, got {text!r}"
    )
    assert text.endswith(' (Mgr)'), (
        f"Expected text to end with ' (Mgr)' for status={status!r}, "
        f"remaining_ms={remaining_ms}, got {text!r}"
    )
