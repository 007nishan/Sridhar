"""
Tests for the Pre-Appeal and Post-Appeal Quality calculation.

These mirror the Auditor-Week Excel formulas:
    Pre-Appeal  = (D - G) / D * 100
    Post-Appeal = (D - G + I) / D * 100
Where:
    D = total Qc'd cases
    G = cases where qc2_judgement IN {AUDITOR_INCORRECT, BOTH_INCORRECT}
    I = correct appeals (see _is_correct_appeal)
"""
import sys
import os
from unittest.mock import MagicMock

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
    from app import create_app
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


def _make_case(qc2_judgement=None, auditor_appeal_judgement=None,
               auditor_reappeal_final_judgement=None, qc2_appeal_judgement=None):
    """Build a minimal mock RevertCase object."""
    case = MagicMock()
    case.qc2_judgement = qc2_judgement
    case.auditor_appeal_judgement = auditor_appeal_judgement
    case.auditor_reappeal_final_judgement = auditor_reappeal_final_judgement
    case.qc2_appeal_judgement = qc2_appeal_judgement
    # Set string defaults for fields _build_stats reads so sorting works.
    case.qc2_reason = None
    case.auditresolution = None
    case.audit_date = None
    case.usecase = None
    case.auditor_login = 'aud_test'
    case.ops_acl = None
    case.manager = None
    case.manager_action_type = None
    case.manager_sla_status = None
    case.sla_status = None
    case.auditor_action_type = None
    case.cycle_stage = None
    case.address_id = None
    return case


def test_pre_appeal_counts_both_auditor_and_both_incorrect():
    """
    Pre-Appeal Quality must count both AUDITOR_INCORRECT and BOTH_INCORRECT
    as errors (matches Excel column G).
    """
    from app.blueprints.dashboard import _calc_pre_appeal_quality

    cases = [
        _make_case('AUDITOR_INCORRECT'),
        _make_case('AUDITOR_INCORRECT'),
        _make_case('BOTH_INCORRECT'),
        _make_case('QC_INCORRECT'),
        _make_case('BOTH_CORRECT'),
        _make_case('CORRECT'),
        _make_case(None),
        _make_case(None),
        _make_case(None),
        _make_case(None),
    ]
    # 3 pre-incorrect (2 AUDITOR_INCORRECT + 1 BOTH_INCORRECT) out of 10
    assert _calc_pre_appeal_quality(cases) == 70.0


def test_post_appeal_uses_reappeal_final_judgement():
    """
    Post-Appeal Quality correct-appeal count must use
    auditor_reappeal_final_judgement IN {CORRECT, BOTH CORRECT, GL,
    Auditor Correct} when auditor_appeal_judgement == 'yes'.
    """
    from app.blueprints.dashboard import _calc_pre_appeal_quality, _calc_post_appeal_quality

    cases = [
        # Won appeal (Excel column I hits): AI + YES + "Auditor Correct"
        _make_case('AUDITOR_INCORRECT', 'yes', 'Auditor Correct'),
        # Won appeal: BOTH_INCORRECT + YES + "Both Correct"
        _make_case('BOTH_INCORRECT', 'yes', 'Both Correct'),
        # Lost appeal: AI + YES but final says "Auditor Incorrect"
        _make_case('AUDITOR_INCORRECT', 'yes', 'Auditor Incorrect'),
        # AI but no appeal
        _make_case('AUDITOR_INCORRECT', 'no', None),
        # Unrelated cases
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
    ]
    # Pre: 4 pre-incorrect out of 10  -> (10-4)/10 = 60.0%
    # Post: 2 correct appeals  -> (10-4+2)/10 = 80.0%
    assert _calc_pre_appeal_quality(cases) == 60.0
    assert _calc_post_appeal_quality(cases) == 80.0


def test_post_appeal_accepts_both_correct_shortcut():
    """
    auditor_appeal_judgement == 'BOTH CORRECT' alone should count as a
    correct appeal, matching the second clause of the Excel I formula.
    """
    from app.blueprints.dashboard import _calc_post_appeal_quality

    cases = [
        _make_case('AUDITOR_INCORRECT', 'both correct', None),
        _make_case('AUDITOR_INCORRECT', 'no', None),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
    ]
    # 2 pre-incorrect, 1 correct appeal out of 4
    # Post = (4-2+1)/4 = 75.0%
    assert _calc_post_appeal_quality(cases) == 75.0


def test_post_appeal_same_as_pre_when_no_correct_appeals():
    """
    When no case has a won appeal, Pre- and Post-Appeal Quality should
    match exactly. This is the data pattern the user is currently seeing
    and it is the mathematically correct result.
    """
    from app.blueprints.dashboard import _calc_pre_appeal_quality, _calc_post_appeal_quality

    cases = [
        _make_case('AUDITOR_INCORRECT', 'no', None),
        _make_case('AUDITOR_INCORRECT', None, None),
        _make_case('BOTH_INCORRECT', 'yes', 'Auditor Incorrect'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
    ]
    pre = _calc_pre_appeal_quality(cases)
    post = _calc_post_appeal_quality(cases)
    assert pre == 70.0
    assert post == 70.0
    assert pre == post


def test_post_appeal_qc2_appeal_judgement_valid_override():
    """
    qc2_appeal_judgement == 'valid' is honoured as a direct override
    even when reappeal columns are empty.
    """
    from app.blueprints.dashboard import _calc_post_appeal_quality

    cases = [
        _make_case('AUDITOR_INCORRECT', None, None, 'valid'),
        _make_case('AUDITOR_INCORRECT', None, None, None),
        _make_case('CORRECT'),
        _make_case('CORRECT'),
    ]
    # 2 pre-incorrect, 1 correct appeal out of 4
    assert _calc_post_appeal_quality(cases) == 75.0


def test_quality_empty_list():
    """Guard: empty list returns 0.0 for both metrics."""
    from app.blueprints.dashboard import _calc_pre_appeal_quality, _calc_post_appeal_quality
    assert _calc_pre_appeal_quality([]) == 0.0
    assert _calc_post_appeal_quality([]) == 0.0


def test_post_appeal_never_exceeds_100():
    """Invariant: Post-Appeal Quality stays within [0, 100]."""
    from app.blueprints.dashboard import _calc_post_appeal_quality

    # Even if every case is a won appeal, result caps at 100
    cases = [
        _make_case('AUDITOR_INCORRECT', 'yes', 'Auditor Correct')
        for _ in range(5)
    ] + [_make_case('CORRECT') for _ in range(5)]
    post = _calc_post_appeal_quality(cases)
    assert 0.0 <= post <= 100.0
    # 5 pre-incorrect, 5 correct appeals, n=10 -> 100.0
    assert post == 100.0



# ─────────────────────────────────────────────────────────────────────────
# End-to-end corroboration of the Excel Auditor-Week columns D E F G H I J K
# ─────────────────────────────────────────────────────────────────────────

def _build_stats_for(cases):
    """Run _build_stats inside the test app context (_build_stats uses SQLAlchemy for QC override rate)."""
    from app.blueprints.dashboard import _build_stats
    from app import db as _db
    with _app.app_context():
        _db.drop_all()
        _db.create_all()
        return _build_stats(cases)


def test_excel_auditor_week_identities():
    """
    For any slice of cases, the stats must satisfy:
      - E (disagreement_volume) == F (pre_correct) + G (pre_incorrect)
        for every case where qc2_judgement is in the known bucket set
      - H (appeal_volume) <= G (pre_incorrect)
      - I (correct_appeals) <= H (appeal_volume) + BOTH CORRECT shortcuts
      - Pre Quality  == round((D - G) / D * 100, 1)
      - Post Quality == round((D - G + I) / D * 100, 1)
      - 0 <= Pre Quality <= Post Quality <= 100
    """
    cases = [
        _make_case('AUDITOR_INCORRECT', 'yes', 'Auditor Correct'),
        _make_case('AUDITOR_INCORRECT', 'yes', 'Auditor Incorrect'),
        _make_case('BOTH_INCORRECT', 'yes', 'Both Correct'),
        _make_case('BOTH_INCORRECT', 'no', None),
        _make_case('QC_INCORRECT', None, None),
        _make_case('BOTH_CORRECT', None, None),
        _make_case('AUDITOR_CORRECT', None, None),
        _make_case('CORRECT'),   # not in either bucket
        _make_case(None),        # blank judgement
        _make_case(None),
    ]
    s = _build_stats_for(cases)

    D = s['qcd_cases']
    E = s['disagreement_volume']
    F = s['pre_appeal_correct']
    G = s['pre_appeal_incorrect']
    H = s['appeal_volume']
    I = s['correct_appeals']
    pre_q = s['pre_appeal_quality']
    post_q = s['post_appeal_quality']

    assert D == 10
    # F + G should cover all rows whose qc2_judgement falls in the known buckets
    # (AUDITOR_CORRECT, QC_INCORRECT, BOTH_CORRECT, AUDITOR_INCORRECT, BOTH_INCORRECT)
    # The 'CORRECT' row is non-empty so it goes into E but not into F or G.
    known_bucket = 0
    for c in cases:
        j = (c.qc2_judgement or '').strip().upper()
        if j in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT',
                 'QC_INCORRECT', 'BOTH_CORRECT', 'AUDITOR_CORRECT'):
            known_bucket += 1
    assert F + G == known_bucket
    assert E >= F + G  # E can include other non-empty judgements

    # H is bounded above by G
    assert H <= G
    # I is bounded above by G (a correct appeal must be on a pre-incorrect case)
    assert I <= G

    # Formula identities
    assert pre_q == round((D - G) / D * 100, 1)
    assert post_q == round((D - G + I) / D * 100, 1)
    # Monotonicity
    assert 0.0 <= pre_q <= post_q <= 100.0


def test_stats_snapshot_matches_excel_semantics():
    """
    Snapshot a concrete hand-computed scenario with known Excel-like values:
      D=5 total, E=4 non-empty judgements,
      F=2 (QC_INCORRECT, BOTH_CORRECT),
      G=2 (AUDITOR_INCORRECT, BOTH_INCORRECT),
      H=1 (one auditor_appeal_judgement='yes' on AUDITOR_INCORRECT),
      I=1 (that appeal was upheld),
      Pre = (5-2)/5*100 = 60.0, Post = (5-2+1)/5*100 = 80.0
    """
    cases = [
        _make_case('AUDITOR_INCORRECT', 'yes', 'Auditor Correct'),
        _make_case('BOTH_INCORRECT', 'no', None),
        _make_case('QC_INCORRECT', None, None),
        _make_case('BOTH_CORRECT', None, None),
        _make_case(None, None, None),
    ]
    s = _build_stats_for(cases)
    assert s['qcd_cases'] == 5
    assert s['disagreement_volume'] == 4
    assert s['pre_appeal_correct'] == 2
    assert s['pre_appeal_incorrect'] == 2
    assert s['appeal_volume'] == 1
    assert s['correct_appeals'] == 1
    assert s['pre_appeal_quality'] == 60.0
    assert s['post_appeal_quality'] == 80.0
