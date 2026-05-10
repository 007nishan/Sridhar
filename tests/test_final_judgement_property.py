# Feature: rdr-replan, Property 6
"""
Property 6: Final Judgement File upsert does not close absent cases

For any set of existing CaseLifecycle rows and any Final Judgement File
containing a strict subset of those case keys (address_id + audit_date +
auditor_login), after processing the file, only the cases whose keys appear
in the file SHALL have is_closed = True; all other cases SHALL retain their
original is_closed value.

Validates: Requirements 8.7
"""
import os
import sys
import tempfile

import openpyxl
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

_CORRECT_SECRET = 'test-secret-property6'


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
        BOT_API_SECRET = _CORRECT_SECRET

    _app = create_app(_TestConfig)
finally:
    app_module._start_scheduler = _original_start


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Constrain identifiers to simple alphanumeric strings to avoid edge cases
# with special characters in composite keys.
_ID_CHARS = 'abcdefghijklmnopqrstuvwxyz0123456789'
_id_text = st.text(alphabet=_ID_CHARS, min_size=1, max_size=12)

# Audit dates in YYYY-MM-DD format
_AUDIT_DATES = [
    '2024-01-01', '2024-01-02', '2024-01-03',
    '2024-02-01', '2024-02-15', '2024-03-10',
]

# Final judgement values that appear in the file
_FJ_VALUES = [
    'Appeal Approved',
    'Appeal Rejected',
    'Appeal Approved & Edited',
    'Not Appealed',
]


@st.composite
def lifecycle_strategy(draw):
    """
    Generate a dict representing one CaseLifecycle row.
    Keys: address_id, audit_date, auditor_login, is_closed, final_judgement.
    """
    address_id = draw(_id_text)
    audit_date = draw(st.sampled_from(_AUDIT_DATES))
    auditor_login = draw(_id_text)
    is_closed = draw(st.booleans())
    final_judgement = draw(st.one_of(st.none(), st.sampled_from(_FJ_VALUES)))
    return {
        'address_id': address_id,
        'audit_date': audit_date,
        'auditor_login': auditor_login,
        'is_closed': is_closed,
        'final_judgement': final_judgement,
    }


@st.composite
def fj_row_strategy(draw):
    """
    Generate a dict representing one row in the Final Judgement File.
    Keys: address_id, audit_date, auditor_login, final_judgement.
    """
    address_id = draw(_id_text)
    audit_date = draw(st.sampled_from(_AUDIT_DATES))
    auditor_login = draw(_id_text)
    final_judgement = draw(st.sampled_from(_FJ_VALUES))
    return {
        'address_id': address_id,
        'audit_date': audit_date,
        'auditor_login': auditor_login,
        'final_judgement': final_judgement,
    }


def _make_composite_key(row):
    """Return the (address_id, audit_date, auditor_login) tuple for a row dict."""
    return (
        row['address_id'],
        row['audit_date'],
        row['auditor_login'].lower(),
    )


def _build_excel_file(fj_rows):
    """
    Build a real Excel file (bytes) from a list of Final Judgement row dicts.
    Returns the path to a temporary file that the caller must delete.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Final Judgements'

    # Write header row
    headers = ['address_id', 'audit_date', 'auditor_login', 'final_judgement']
    ws.append(headers)

    # Write data rows
    for row in fj_rows:
        ws.append([
            row['address_id'],
            row['audit_date'],
            row['auditor_login'],
            row['final_judgement'],
        ])

    # Write to a temporary file
    tmp = tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False)
    tmp.close()
    wb.save(tmp.name)
    return tmp.name


# ---------------------------------------------------------------------------
# Property 6: Final Judgement File upsert does not close absent cases
# ---------------------------------------------------------------------------

@given(
    st.lists(lifecycle_strategy(), min_size=0, max_size=10),
    st.lists(fj_row_strategy(), min_size=0, max_size=8),
)
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_property6_fj_upsert_does_not_close_absent_cases(lifecycle_rows, fj_rows):
    """
    **Validates: Requirements 8.7**

    For any set of existing CaseLifecycle rows and any Final Judgement File
    containing a strict subset of those case keys, after processing the file,
    only the cases whose keys appear in the file SHALL have is_closed = True;
    all other cases SHALL retain their original is_closed value.

    # Feature: rdr-replan, Property 6
    """
    from app.models import CaseLifecycle

    # ── Step 1: Deduplicate lifecycle_rows by composite key ──────────────────
    # The DB has a unique constraint on (address_id, audit_date, auditor_login).
    # Keep only the first occurrence of each key.
    seen_keys = set()
    unique_lifecycle_rows = []
    for row in lifecycle_rows:
        key = _make_composite_key(row)
        if key not in seen_keys:
            seen_keys.add(key)
            unique_lifecycle_rows.append(row)

    # ── Step 2: Deduplicate fj_rows by composite key ─────────────────────────
    # The endpoint processes each row independently; duplicates in the file
    # would result in the last write winning. For the property test we keep
    # only the first occurrence to make the expected outcome deterministic.
    seen_fj_keys = set()
    unique_fj_rows = []
    for row in fj_rows:
        key = _make_composite_key(row)
        if key not in seen_fj_keys:
            seen_fj_keys.add(key)
            unique_fj_rows.append(row)

    # ── Step 3: Seed the database ─────────────────────────────────────────────
    with _app.app_context():
        _db.drop_all()
        _db.create_all()

        for row in unique_lifecycle_rows:
            lc = CaseLifecycle(
                address_id=row['address_id'],
                audit_date=row['audit_date'],
                auditor_login=row['auditor_login'].lower(),
                current_phase='phase1',
                is_closed=row['is_closed'],
                final_judgement=row['final_judgement'],
            )
            _db.session.add(lc)
        _db.session.commit()

    # ── Step 4: Build the Final Judgement Excel file ──────────────────────────
    excel_path = _build_excel_file(unique_fj_rows)

    try:
        # ── Step 5: Call the endpoint ─────────────────────────────────────────
        client = _app.test_client()
        response = client.post(
            '/api/bot/ingest-final-judgement',
            json={'file_path': excel_path, 'file_type': 'final_judgement'},
            headers={'X-Bot-Api-Secret': _CORRECT_SECRET},
        )

        assert response.status_code == 200, (
            f"Expected HTTP 200, got {response.status_code}: {response.get_json()}"
        )

        # ── Step 6: Verify the selectivity property ───────────────────────────
        # Build the set of keys that appear in the Final Judgement File
        fj_key_set = {_make_composite_key(row) for row in unique_fj_rows}

        with _app.app_context():
            all_lc_rows = CaseLifecycle.query.all()

            for lc in all_lc_rows:
                key = (lc.address_id, lc.audit_date, lc.auditor_login)

                if key in fj_key_set:
                    # Cases present in the FJ file MUST be closed
                    assert lc.is_closed is True, (
                        f"Case {key} appears in the Final Judgement File "
                        f"but is_closed={lc.is_closed!r} (expected True)."
                    )
                else:
                    # Cases NOT in the FJ file MUST retain their original is_closed value
                    # Find the original row to compare
                    original = next(
                        (r for r in unique_lifecycle_rows
                         if _make_composite_key(r) == key),
                        None,
                    )
                    if original is not None:
                        expected_closed = original['is_closed']
                        assert lc.is_closed == expected_closed, (
                            f"Case {key} does NOT appear in the Final Judgement File "
                            f"but is_closed changed from {expected_closed!r} to "
                            f"{lc.is_closed!r}. The endpoint must not close absent cases."
                        )
    finally:
        # Clean up the temporary Excel file
        try:
            os.unlink(excel_path)
        except OSError:
            pass
