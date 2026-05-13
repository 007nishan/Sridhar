"""
Tests for the qc2_reason bucket normalisation used by the
Post-Appeal QC2 Reasons chart.

"Correct", "NA"/"N/A", "None" and truly blank values must collapse
into a single "No Reason Provided" bucket. Real reason strings pass
through unchanged (whitespace-trimmed).
"""
import os
import sys

project_root = os.path.join(os.path.dirname(__file__), '..')
if project_root not in sys.path:
    sys.path.insert(0, project_root)

import app as app_module

_original_start = app_module._start_scheduler
app_module._start_scheduler = lambda a: None
try:
    from app import create_app  # noqa: E402
    from config import Config  # noqa: E402

    class _TestConfig(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
        WTF_CSRF_ENABLED = False
        LOGIN_DISABLED = True
        SERVER_NAME = None

    _app = create_app(_TestConfig)
finally:
    app_module._start_scheduler = _original_start

from app.blueprints.dashboard import (  # noqa: E402
    _normalize_qc2_reason,
    _NO_REASON_PROVIDED_LABEL,
)


def test_blank_values_become_no_reason_provided():
    for raw in (None, '', '   '):
        assert _normalize_qc2_reason(raw) == _NO_REASON_PROVIDED_LABEL


def test_correct_variants_become_no_reason_provided():
    for raw in ('Correct', 'correct', 'CORRECT', '  Correct  '):
        assert _normalize_qc2_reason(raw) == _NO_REASON_PROVIDED_LABEL


def test_na_variants_become_no_reason_provided():
    for raw in ('NA', 'na', 'N/A', 'n/a', 'None', 'none'):
        assert _normalize_qc2_reason(raw) == _NO_REASON_PROVIDED_LABEL


def test_real_reasons_pass_through_unchanged():
    assert _normalize_qc2_reason('Geofence Issue') == 'Geofence Issue'
    assert _normalize_qc2_reason('  Wrong Address  ') == 'Wrong Address'
    assert _normalize_qc2_reason('POI Mismatch') == 'POI Mismatch'


def test_case_sensitivity_only_matters_for_bucketed_labels():
    # 'Correct address' is a real-looking reason and must NOT be bucketed.
    assert _normalize_qc2_reason('Correct address') == 'Correct address'
    # 'Other' is its own real bucket.
    assert _normalize_qc2_reason('Other') == 'Other'
