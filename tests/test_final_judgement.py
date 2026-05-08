"""
Tests for Task 11 — Final Judgement column in _filters_and_table.html.

Covers:
  - Task 11.1: Unit tests for Final Judgement column rendering
    - Test that _filters_and_table.html contains a <th> with text "Final Judgement"
    - Test that a rendered row with a non-null lifecycle.final_judgement displays that value
    - Test that a rendered row with lifecycle=None displays '—'

Requirements: 5.8, 5.9, 5.10, 5.11, 5.12
"""

import os
import re

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

TEMPLATE_PATH = os.path.join(
    os.path.dirname(__file__), '..', 'app', 'templates', 'dashboard', '_filters_and_table.html'
)


def _read_template() -> str:
    with open(TEMPLATE_PATH, encoding='utf-8') as f:
        return f.read()


# ---------------------------------------------------------------------------
# Test 1: Static <th> check — no Flask app needed
# ---------------------------------------------------------------------------

class TestFinalJudgementHeader:
    """Test that the template contains a <th> with text 'Final Judgement'."""

    def test_th_final_judgement_present(self):
        """
        Requirement 5.8, 5.9, 5.12:
        _filters_and_table.html SHALL contain a <th> element with the text
        'Final Judgement' as a fixed column.
        """
        content = _read_template()
        # Match the exact <th ...>Final Judgement</th> pattern
        assert re.search(r'<th[^>]*>\s*Final Judgement\s*</th>', content), (
            "Expected a <th>Final Judgement</th> element in _filters_and_table.html"
        )

    def test_th_final_judgement_has_min_width_style(self):
        """
        The Final Judgement <th> should have a min-width style for consistent layout.
        """
        content = _read_template()
        match = re.search(r'<th([^>]*)>\s*Final Judgement\s*</th>', content)
        assert match, "Expected a <th>Final Judgement</th> element"
        attrs = match.group(1)
        assert 'min-width' in attrs, (
            f"Expected 'min-width' style on Final Judgement <th>, got attrs: {attrs!r}"
        )

    def test_th_final_judgement_not_in_visible_cols_block(self):
        """
        Requirement 5.12: The Final Judgement column SHALL NOT depend on visible_cols.
        It must be outside the {% if visible_cols is defined and visible_cols %} block.
        """
        content = _read_template()
        # Find the position of the Final Judgement th
        fj_match = re.search(r'<th[^>]*>\s*Final Judgement\s*</th>', content)
        assert fj_match, "Expected a <th>Final Judgement</th> element"

        # Find the visible_cols block start
        vc_match = re.search(r'\{%\s*if\s+visible_cols\s+is\s+defined', content)
        assert vc_match, "Expected a visible_cols conditional block in the template"

        # The Final Judgement th must appear BEFORE the visible_cols block
        assert fj_match.start() < vc_match.start(), (
            "Final Judgement <th> must appear before the visible_cols block "
            "(it is a fixed column, not a dynamic one)"
        )


# ---------------------------------------------------------------------------
# Test 2 & 3: Rendered row checks — requires Flask app context
# ---------------------------------------------------------------------------

class TestFinalJudgementRendering:
    """
    Test that the Final Judgement cell renders correctly for rows with and
    without a lifecycle object.

    Uses the Flask app's Jinja2 environment (via app context) so that
    Flask globals like url_for are available during rendering.
    """

    @pytest.fixture
    def flask_app(self):
        """Create a Flask app in testing mode with an in-memory SQLite DB."""
        import sys
        import os
        # Ensure the project root is on sys.path
        project_root = os.path.join(os.path.dirname(__file__), '..')
        if project_root not in sys.path:
            sys.path.insert(0, project_root)

        from app import create_app, db as _db
        from config import Config

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
            WTF_CSRF_ENABLED = False
            # Disable APScheduler during tests
            SERVER_NAME = None

        # Patch _start_scheduler to be a no-op during tests
        import app as app_module
        original_start = app_module._start_scheduler

        def _noop_scheduler(app):
            pass

        app_module._start_scheduler = _noop_scheduler
        try:
            flask_app = create_app(TestConfig)
        finally:
            app_module._start_scheduler = original_start

        with flask_app.app_context():
            _db.create_all()
            yield flask_app
            _db.drop_all()

    def _make_case(self, **kwargs):
        """Create a minimal mock case object with required attributes."""
        defaults = dict(
            id=1,
            address_id='ADDR001',
            audit_date='2024-01-15',
            auditor_login='test_auditor',
            sla_deadline=None,
            sla_status='pending',
            manager_sla_deadline=None,
            manager_sla_status=None,
            auditor_action_type=None,
            cycle_stage='appeal_pending',
            auditor_appeal_submitted_remarks=None,
            auditor_reappeal_submitted_remarks=None,
            manager_appeal_review_remarks=None,
            manager_reappeal_review_remarks=None,
            manager_rejection_remarks=None,
            qc2_judgement=None,
            auditresolution=None,
            qc2_reason=None,
            qc2_sub_reason=None,
            auditor_appeal_judgement=None,
            auditor_reappeal_judgement=None,
            criticality=None,
            week=None,
            ops_acl=None,
            manager=None,
            tracking_id=None,
            auditor_submitted_remarks=None,
            disagreement_type=None,
        )
        defaults.update(kwargs)
        return type('MockCase', (), defaults)()

    def _make_lifecycle(self, **kwargs):
        """Create a minimal mock lifecycle object."""
        defaults = dict(
            current_phase='phase1',
            final_judgement=None,
            is_closed=False,
        )
        defaults.update(kwargs)
        return type('MockLifecycle', (), defaults)()

    def _render_table_fragment(self, flask_app, cases, lifecycle_map):
        """
        Render _filters_and_table.html using the Flask app's Jinja2 environment
        with show_table_only=True so only the data table section is rendered.
        """
        with flask_app.test_request_context('/'):
            html = flask_app.jinja_env.get_template(
                'dashboard/_filters_and_table.html'
            ).render(
                cases=cases,
                lifecycle_map=lifecycle_map,
                role='auditor',
                visible_cols=[],
                opts={
                    'auditors': [],
                    'reasons': [],
                    'sub_reasons': [],
                    'resolutions': [],
                    'acls': [],
                    'criticalities': [],
                    'weeks': [],
                    'months': [],
                    'locations': [],
                    'span_options': [],
                    'selected_spans': [],
                    'managers': [],
                },
                args={},
                show_filter_only=False,
                show_table_only=True,  # skip filter bar, render only table
                show_auditor_filter=False,
            )
        return html

    def test_final_judgement_cell_shows_value_when_lifecycle_has_value(self, flask_app):
        """
        Requirement 5.10:
        When a CaseLifecycle row exists with a non-null final_judgement,
        the cell SHALL display that value.
        """
        case = self._make_case(address_id='ADDR001', audit_date='2024-01-15', auditor_login='alice')
        lc = self._make_lifecycle(final_judgement='AUDITOR_CORRECT')
        lifecycle_map = {('ADDR001', '2024-01-15', 'alice'): lc}

        html = self._render_table_fragment(flask_app, [case], lifecycle_map)

        assert 'AUDITOR_CORRECT' in html, (
            "Expected 'AUDITOR_CORRECT' to appear in the rendered table row "
            "when lifecycle.final_judgement is set"
        )

    def test_final_judgement_cell_shows_dash_when_lifecycle_is_none(self, flask_app):
        """
        Requirement 5.11:
        When no CaseLifecycle row exists for a case (lifecycle_map lookup returns None),
        the cell SHALL display '—'.
        """
        case = self._make_case(address_id='ADDR002', audit_date='2024-01-15', auditor_login='bob')
        lifecycle_map = {}  # no lifecycle for this case

        html = self._render_table_fragment(flask_app, [case], lifecycle_map)

        # The em-dash '—' should appear in the Final Judgement cell
        assert '—' in html, (
            "Expected '—' to appear in the rendered table row "
            "when no lifecycle entry exists"
        )

    def test_final_judgement_cell_shows_dash_when_final_judgement_is_none(self, flask_app):
        """
        Requirement 5.10:
        When a CaseLifecycle row exists but final_judgement is None,
        the cell SHALL display '—'.
        """
        case = self._make_case(address_id='ADDR003', audit_date='2024-01-15', auditor_login='carol')
        lc = self._make_lifecycle(final_judgement=None)
        lifecycle_map = {('ADDR003', '2024-01-15', 'carol'): lc}

        html = self._render_table_fragment(flask_app, [case], lifecycle_map)

        assert '—' in html, (
            "Expected '—' to appear in the rendered table row "
            "when lifecycle.final_judgement is None"
        )

    def test_final_judgement_cell_shows_dash_when_final_judgement_is_empty_string(self, flask_app):
        """
        Requirement 5.10:
        When a CaseLifecycle row exists but final_judgement is an empty string,
        the cell SHALL display '—'.
        """
        case = self._make_case(address_id='ADDR004', audit_date='2024-01-15', auditor_login='dave')
        lc = self._make_lifecycle(final_judgement='')
        lifecycle_map = {('ADDR004', '2024-01-15', 'dave'): lc}

        html = self._render_table_fragment(flask_app, [case], lifecycle_map)

        assert '—' in html, (
            "Expected '—' to appear in the rendered table row "
            "when lifecycle.final_judgement is an empty string"
        )

    def test_final_judgement_value_not_present_when_lifecycle_missing(self, flask_app):
        """
        Requirement 5.11:
        When no lifecycle exists, no stale final_judgement value should appear.
        """
        case = self._make_case(address_id='ADDR005', audit_date='2024-01-15', auditor_login='eve')
        lifecycle_map = {}

        html = self._render_table_fragment(flask_app, [case], lifecycle_map)

        # Ensure a specific value that would only come from lifecycle is absent
        assert 'AUDITOR_CORRECT' not in html
        assert 'BOTH_INCORRECT_FINAL' not in html
