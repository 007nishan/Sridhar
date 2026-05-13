import csv
import io
import json
from flask import Blueprint, render_template, jsonify, request, Response, redirect, url_for
from flask_login import login_required, current_user
from app.models import Upload, RevertCase, User, AccessLog, AuditorManagerHistory, ColumnConfig
from collections import Counter
from datetime import datetime
from app import db

bp = Blueprint('dashboard', __name__)


def _calc_pre_appeal_quality(cases: list) -> float:
    """
    Calculate Pre-Appeal Quality.

    Matches the Auditor-Week Excel formula:
        Pre-Appeal Quality = (D - G) / D * 100

    Where (from Table Data sheet):
        D = Qc'd cases (count of all cases)
        G = pre-appeal incorrect = cases where qc2_judgement IN
            {'AUDITOR_INCORRECT', 'BOTH_INCORRECT'}

    Returns 0.0 when len(cases) == 0.
    Returns a float in [0.0, 100.0].
    """
    n = len(cases)
    if n == 0:
        return 0.0
    pre_incorrect = sum(
        1 for c in cases
        if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT')
    )
    return round((n - pre_incorrect) / n * 100, 1)


# Values of auditor_reappeal_final_judgement that indicate the auditor's
# appeal was upheld (the error was overturned). Matches the Excel
# Auditor-Week I-column formula (case-insensitive compare).
_CORRECT_APPEAL_BT_VALUES = {
    'correct', 'both correct', 'gl', 'auditor correct',
}


# qc2_reason values that should be clubbed under a single "no actual reason
# was provided" bucket on the Post-Appeal QC2 Reasons chart. "Correct" and
# "NA" are operator placeholders meaning the auditor was correct or no
# reason applied — neither carries actionable signal for the reasons chart,
# so we group them with truly blank entries.
_NO_REASON_PROVIDED_LABEL = 'No Reason Provided'
_NO_REASON_PROVIDED_VALUES = {'', 'correct', 'na', 'n/a', 'none'}


def _normalize_qc2_reason(raw: str | None) -> str:
    """
    Map a raw qc2_reason value to its display bucket for the reasons chart.

    Empty/missing values, the literal "Correct"/"NA"/"N/A"/"None" placeholders
    are all collapsed into a single "No Reason Provided" bucket. Everything
    else is returned as-entered (whitespace-trimmed).
    """
    cleaned = (raw or '').strip()
    if cleaned.lower() in _NO_REASON_PROVIDED_VALUES:
        return _NO_REASON_PROVIDED_LABEL
    return cleaned


def _is_correct_appeal(case) -> bool:
    """
    Return True when the case represents an auditor appeal that was upheld.

    Mirrors the Excel Auditor-Week "Correct appeal" (column I) formula:
      - auditor_appeal_judgement == 'YES' AND
        auditor_reappeal_final_judgement IN {CORRECT, BOTH CORRECT, GL,
                                             Auditor Correct}
      - OR auditor_appeal_judgement == 'BOTH CORRECT'

    Also accepts qc2_appeal_judgement == 'valid' as an explicit override
    signal for data sources that populate that column directly.
    """
    aj = (getattr(case, 'auditor_appeal_judgement', '') or '').strip().lower()
    bt = (getattr(case, 'auditor_reappeal_final_judgement', '') or '').strip().lower()
    qc2_aj = (getattr(case, 'qc2_appeal_judgement', '') or '').strip().lower()

    if aj == 'yes' and bt in _CORRECT_APPEAL_BT_VALUES:
        return True
    if aj == 'both correct':
        return True
    if qc2_aj == 'valid':
        return True
    return False


def _calc_post_appeal_quality(cases: list) -> float:
    """
    Calculate Post-Appeal Quality.

    Matches the Auditor-Week Excel formula:
        Post-Appeal Quality = (D - G + I) / D * 100

    Where (from Table Data sheet):
        D = Qc'd cases (count of all cases)
        G = pre-appeal incorrect (qc2_judgement IN AUDITOR_INCORRECT/BOTH_INCORRECT)
        I = correct appeals — the auditor's appeal was upheld. See
            ``_is_correct_appeal`` for the full predicate.

    We additionally require a correct-appeal case to have been pre-incorrect
    so the numerator never exceeds the error count and the quality stays
    within [0, 100].

    Post-Appeal Quality >= Pre-Appeal Quality always holds.

    Returns 0.0 when len(cases) == 0.
    Returns a float in [0.0, 100.0].
    """
    n = len(cases)
    if n == 0:
        return 0.0
    pre_incorrect = sum(
        1 for c in cases
        if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT')
    )
    correct_appeals = sum(
        1 for c in cases
        if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT')
        and _is_correct_appeal(c)
    )
    return round((n - pre_incorrect + correct_appeals) / n * 100, 1)


def _calc_qc_override_rate(cases: list) -> float:
    """
    Calculate QC Override Rate.

    Numerator:   cases where manager_action_type IN ('approve', 'approve_edit')
                 AND CaseLifecycle.final_judgement = 'Rejected'
    Denominator: cases where manager_action_type IN ('approve', 'approve_edit')

    Returns 0.0 when denominator is zero.
    Returns a float in [0.0, 100.0].

    Validates: Requirements 9.3, 9.4, 9.5
    """
    from app.models import CaseLifecycle

    manager_approved = [
        c for c in cases
        if c.manager_action_type in ('approve', 'approve_edit')
    ]
    denominator = len(manager_approved)
    if denominator == 0:
        return 0.0

    # Build a set of (address_id, audit_date, auditor_login) keys for approved cases
    approved_keys = {
        (c.address_id, c.audit_date, c.auditor_login)
        for c in manager_approved
        if c.address_id and c.audit_date and c.auditor_login
    }

    if not approved_keys:
        return 0.0

    # Query CaseLifecycle rows for these cases where final_judgement = 'Rejected'
    address_ids = list({k[0] for k in approved_keys})
    rejected_lifecycles = CaseLifecycle.query.filter(
        CaseLifecycle.address_id.in_(address_ids),
        CaseLifecycle.final_judgement == 'Rejected',
    ).all()

    # Count only those whose full composite key is in our approved set
    numerator = sum(
        1 for lc in rejected_lifecycles
        if (lc.address_id, lc.audit_date, lc.auditor_login) in approved_keys
    )

    return round(numerator / denominator * 100, 1)


# ─────────────────────────────────────────────────────────────────────────
# Manager View — hierarchical span roll-up
# ─────────────────────────────────────────────────────────────────────────

_PRE_CORRECT_JUDGEMENTS = {'QC_INCORRECT', 'BOTH_CORRECT', 'AUDITOR_CORRECT'}
_PRE_INCORRECT_JUDGEMENTS = {'AUDITOR_INCORRECT', 'BOTH_INCORRECT'}


def _compute_span_metrics(cases):
    """
    Return the metrics dict for an arbitrary list of RevertCase rows.

    Mirrors the Auditor-Week Breakdown (D–K) and adds SLA lifecycle
    counters so the Manager View roll-up row can display everything the
    user asked for in one pass.
    """
    n = len(cases)

    def _j_upper(c):
        return (c.qc2_judgement or '').strip().upper()

    qcd_cases = n  # D
    disagreement_volume = sum(1 for c in cases if (c.qc2_judgement or '').strip())  # E
    pre_appeal_correct = sum(1 for c in cases if _j_upper(c) in _PRE_CORRECT_JUDGEMENTS)  # F
    pre_appeal_incorrect = sum(1 for c in cases if _j_upper(c) in _PRE_INCORRECT_JUDGEMENTS)  # G
    appeal_volume = sum(  # H
        1 for c in cases
        if _j_upper(c) in _PRE_INCORRECT_JUDGEMENTS
        and (c.auditor_appeal_judgement or '').strip().lower() == 'yes'
    )
    correct_appeals = sum(  # I
        1 for c in cases
        if _j_upper(c) in _PRE_INCORRECT_JUDGEMENTS
        and _is_correct_appeal(c)
    )
    pre_q = round((qcd_cases - pre_appeal_incorrect) / qcd_cases * 100, 1) if qcd_cases else 0.0
    post_q = round((qcd_cases - pre_appeal_incorrect + correct_appeals) / qcd_cases * 100, 1) if qcd_cases else 0.0

    # SLA lifecycle counters (mirrors existing dashboard stats)
    sla_pending        = sum(1 for c in cases if (c.sla_status or 'pending') == 'pending')
    appealed_mgr_review = sum(1 for c in cases if c.manager_sla_status == 'pending')
    appealed           = sum(1 for c in cases if c.sla_status == 'appealed')
    no_action          = sum(
        1 for c in cases
        if c.sla_status == 'no_action' and (c.auditor_action_type or '') != 'sla_breached'
    )
    mgr_rejected       = sum(
        1 for c in cases
        if c.manager_sla_status == 'rejected' and (c.manager_action_type or '') != 'sla_breached'
    )
    mgr_modified       = sum(1 for c in cases if c.manager_sla_status == 'approved_edited')
    sla_breached       = sum(
        1 for c in cases
        if c.cycle_stage in ('sla_breached_auditor', 'sla_breached_manager')
    )

    return {
        'qcd_cases': qcd_cases,
        'disagreement_volume': disagreement_volume,
        'pre_appeal_correct': pre_appeal_correct,
        'pre_appeal_incorrect': pre_appeal_incorrect,
        'appeal_volume': appeal_volume,
        'correct_appeals': correct_appeals,
        'pre_quality': pre_q,
        'post_quality': post_q,
        'sla_pending': sla_pending,
        'appealed_mgr_review': appealed_mgr_review,
        'appealed': appealed,
        'no_action': no_action,
        'mgr_rejected': mgr_rejected,
        'mgr_modified': mgr_modified,
        'sla_breached': sla_breached,
    }


def _build_span_rollup(cases, root_user):
    """
    Build a nested span roll-up rooted at ``root_user``.

    Data policy (matches manager-profile drill):
      1. Children = User rows whose ``org_manager`` == node's username
         (CSV-seeded org tree is authoritative).
      2. Fallback = auditors seen only in revert cases whose ``manager``
         column points to the node but who have no ``org_manager`` entry
         in the User table. These are attached as leaf children.

    Each node carries:
      - user: the User row (display_name, username, job_level, role)
      - metrics: dict from _compute_span_metrics over the subtree's cases
      - children: list of child node dicts (same shape, empty for leaves)
      - is_leaf: True when no further reports exist below this node
      - case_count_direct: cases directly owned (auditor_login == node)
    """
    from app.models import User as _User

    # Index all non-admin users by alias and by manager for quick lookups
    directory = _User.query.filter(
        _User.role.in_(['auditor', 'manager', 'skip_manager'])
    ).all()
    users_by_alias = {u.username: u for u in directory}
    children_map = {}
    users_with_org_mgr = set()
    for u in directory:
        if u.org_manager:
            children_map.setdefault(u.org_manager, []).append(u)
        if u.org_manager:
            users_with_org_mgr.add(u.username)

    # Group cases by auditor_login for O(1) subtree roll-ups
    cases_by_auditor = {}
    # Also build a revert-file-sourced manager → auditors map for the fallback
    revert_mgr_auditors = {}
    for c in cases:
        al = (c.auditor_login or '').strip()
        if not al:
            continue
        cases_by_auditor.setdefault(al, []).append(c)
        mgr = (c.manager or '').strip()
        if mgr and al not in users_with_org_mgr:
            revert_mgr_auditors.setdefault(mgr, set()).add(al)

    def build_node(user, parent_id):
        # Children from the CSV org tree
        csv_children = sorted(
            children_map.get(user.username, []),
            key=lambda u: (u.job_level or 99, u.username),
        )

        # Fallback children for auditors present only in revert data
        fallback_children = []
        for al in sorted(revert_mgr_auditors.get(user.username, set())):
            if any(ch.username == al for ch in csv_children):
                continue
            # Synthesize a lightweight "stub" user for display
            stub = users_by_alias.get(al)
            if stub is None:
                stub = _User(
                    username=al,
                    display_name=al,
                    role='auditor',
                    job_level=3,
                )
            fallback_children.append(stub)

        child_users = csv_children + fallback_children

        # Stable, unique DOM id for this row
        row_id = f"span-row-{user.username}-{parent_id}" if parent_id else f"span-row-{user.username}"

        child_nodes = []
        subtree_cases = list(cases_by_auditor.get(user.username, []))
        for ch in child_users:
            cn = build_node(ch, row_id)
            child_nodes.append(cn)
            subtree_cases.extend(cn['_cases'])  # collect for parent rollup

        metrics = _compute_span_metrics(subtree_cases)
        # ACL share across this subtree (same buckets as top-level pie)
        acl_counter = Counter(
            ((c.ops_acl or '').replace('RDR_GEOSPATIAL_', '') or 'Unknown')
            for c in subtree_cases
        )
        acl_share = [
            {'name': name, 'count': count}
            for name, count in acl_counter.most_common()
        ]
        # QC2 reason distribution — scoped to POST-APPEAL cases only.
        # That is: every case with a non-empty qc2_judgement
        # (Disagreement Volume, column E) EXCEPT those whose appeal was
        # upheld (Correct Appeals, column I). So the chart total always
        # equals E - I for the current selection.
        reason_counter = Counter()
        for c in subtree_cases:
            if not (c.qc2_judgement or '').strip():
                continue
            if _is_correct_appeal(c):
                continue
            r = _normalize_qc2_reason(c.qc2_reason)
            reason_counter[r] += 1
        reason_share = [
            {'name': name, 'count': count}
            for name, count in reason_counter.most_common()
        ]
        is_leaf = len(child_nodes) == 0
        return {
            'user': user,
            'metrics': metrics,
            'children': child_nodes,
            'is_leaf': is_leaf,
            'case_count_direct': len(cases_by_auditor.get(user.username, [])),
            'row_id': row_id,
            'parent_id': parent_id,
            'acl_share': acl_share,
            'reason_share': reason_share,
            # Internal: used by the parent's rollup; stripped before rendering
            '_cases': subtree_cases,
        }

    # Root: viewer's direct reports only. The root itself (the viewer) is
    # not included as a row — the page already shows their aggregate view
    # elsewhere.
    top_children = sorted(
        children_map.get(root_user.username, []),
        key=lambda u: (u.job_level or 99, u.username),
    )
    # Add fallback reports directly under root too
    for al in sorted(revert_mgr_auditors.get(root_user.username, set())):
        if any(u.username == al for u in top_children):
            continue
        stub = users_by_alias.get(al) or _User(
            username=al, display_name=al, role='auditor', job_level=3,
        )
        top_children.append(stub)

    roots = [build_node(u, '') for u in top_children]

    # Strip the internal _cases field; template never needs it
    def _clean(n):
        n.pop('_cases', None)
        for c in n['children']:
            _clean(c)
    for r in roots:
        _clean(r)

    return roots


# Task 7.1: ordered column lists for manager and auditor views
MANAGER_TABLE_COLS = [
    'address_id','audit_date','auditor_login',
    'manager','week','month','auditor_appeal_date',
    'auditor_appeal_judgement','auditor_appeal_remarks','ops_acl',
    'tracking_id','criticality','critical_score','disagreement_type','qc1_audit_date',
    'qc2_audit_date','qc2_auditor_login','qc2_judgement','qc2_reason','qc2_sub_reason',
    'qc2_dp_lat','qc2_dp_long','qc2_re_lat','qc2_re_long','qc1_podcheck','qc2_pod',
    'podcheck','auditor_dp_lat','auditor_dp_long','auditor_re_lat','auditor_re_long',
    'aud_current_geofence','aud_updated_geofence','q_geofence','geofence_reduction_25m',
    'geofence_creation_25m','remarks','auditresolution','auditresolutionsource1p',
    'auditresolutionsource3p','auditresolutionsource3','source','deviation','re_deviation',
    'sacomment','level','suggestedgeocodepredp','suggestedgeocodepre','zip_identifier',
    'post_source','type','scope','version','confidence','tolerance','latitude','longitude',
    'dhdecoded','qc1_dhdecoded','pdldecoded','qc1_pdldecoded','dhtype','qc1_dhtype',
    'auditor_suggested_dp','auditor_suggested_re','qc1_suggested_dp','qc1_suggested_re',
    'qc2_queueid','a_appeal_timestamp','qcincorrectreason','qcincorrectsubreason',
]
# Note: auditor_reappeal_judgement, auditor_reappeal_final_judgement, auditor_reappeal_call_remarks
# removed per rdr-replan (requirements 7.16, 7.17)

AUDITOR_TABLE_COLS = [
    'address_id','audit_date','auditor_login',
    'manager','week','month','auditor_appeal_date',
    'auditor_appeal_judgement','auditor_appeal_remarks','ops_acl',
    'tracking_id','criticality','critical_score','disagreement_type','qc1_audit_date',
    'qc2_audit_date','qc2_judgement','qc2_reason','qc2_sub_reason',
    'auditor_dp_lat','auditor_dp_long','qc2_dp_lat','qc2_dp_long',
    'auditor_re_lat','auditor_re_long','qc2_re_lat','qc2_re_long',
    'qc1_podcheck','podcheck','qc2_pod','aud_current_geofence','aud_updated_geofence',
    'q_geofence','geofence_reduction_25m','geofence_creation_25m','remarks',
    'auditresolution','auditresolutionsource1p','auditresolutionsource3p',
    'auditresolutionsource3','source','deviation','re_deviation','sacomment',
    'suggestedgeocodepredp','suggestedgeocodepre','zip_identifier','tolerance',
    'latitude','longitude','dhdecoded','qc1_dhdecoded','pdldecoded','qc1_pdldecoded',
    'dhtype','qc1_dhtype','auditor_suggested_dp','auditor_suggested_re',
    'qc1_suggested_dp','qc1_suggested_re','qc2_queueid','a_appeal_timestamp',
    'qcincorrectreason','qcincorrectsubreason',
]
# Note: auditor_reappeal_judgement, auditor_reappeal_final_judgement, auditor_reappeal_call_remarks
# removed per rdr-replan (requirements 7.18, 7.19)


# Task 7.2: compute visible columns based on role and columns present in upload
def _compute_visible_cols(role, columns_present):
    """Return ordered list of columns to show for the given role."""
    if role in ('manager', 'skip_manager'):
        return [c for c in MANAGER_TABLE_COLS if c in columns_present]
    else:
        # auditor: also exclude columns where ColumnConfig.show_in_auditor_dashboard == False
        hidden = {
            cc.column_name for cc in ColumnConfig.query.filter_by(
                show_in_auditor_dashboard=False
            ).all()
        }
        return [c for c in AUDITOR_TABLE_COLS if c in columns_present and c not in hidden]


def _log(event, role, login, detail, status='ok'):
    try:
        entry = AccessLog(event=event, role=role, login=login, detail=detail, status=status)
        db.session.add(entry)
        db.session.commit()
    except Exception:
        db.session.rollback()


def _load_columns_present(active_upload):
    if not active_upload or not active_upload.columns_present:
        return set()
    try:
        return set(json.loads(active_upload.columns_present))
    except Exception:
        return set()


def _get_active_cases(auditor_login=None):
    from datetime import date, timedelta
    # Default: show cases from the last 60 days across all uploads
    cutoff = (date.today() - timedelta(days=60)).isoformat()
    q = RevertCase.query.filter(RevertCase.audit_date >= cutoff)
    if auditor_login:
        q = q.filter_by(auditor_login=auditor_login.lower())
    # Requirement 7.1: default sort by audit_date ascending
    q = q.order_by(RevertCase.audit_date.asc())
    # Return the most recent active upload for metadata purposes
    active = Upload.query.filter_by(is_active=True).first()
    return q.all(), active


def _apply_filters(cases, args):
    auditor   = args.get('f_auditor', '').lower().strip()
    from_d    = args.get('f_from', '').strip()
    to_d      = args.get('f_to', '').strip()
    judgement = args.get('f_judgement', '').upper().strip()
    reason    = args.get('f_reason', '').strip()
    sub_reason= args.get('f_sub_reason', '').strip()
    resol     = args.get('f_resolution', '').strip()
    acl       = args.get('f_acl', '').strip()
    appeal    = args.get('f_appeal', '').lower().strip()
    criticality = args.get('f_criticality', '').strip()
    week      = args.get('f_week', '').strip()

    action_status = args.get('f_action_status', '').lower().strip()
    pre_appeal  = args.get('f_pre_appeal', '').lower().strip()
    post_appeal = args.get('f_post_appeal', '').lower().strip()
    location    = args.get('f_location', '').strip()

    if auditor:
        cases = [c for c in cases if c.auditor_login == auditor]

    # Location filter — join to User.location
    if location:
        from app.models import User as _User
        logins_in_location = {
            u.username for u in _User.query.filter_by(location=location).all()
        }
        cases = [c for c in cases if c.auditor_login in logins_in_location]
    if judgement:
        cases = [c for c in cases if (c.qc2_judgement or '') == judgement]
    if reason:
        cases = [c for c in cases if (c.qc2_reason or '') == reason]
    if sub_reason:
        cases = [c for c in cases if (c.qc2_sub_reason or '') == sub_reason]
    if resol:
        cases = [c for c in cases if (c.auditresolution or '') == resol]
    if acl:
        cases = [c for c in cases if (c.ops_acl or '') == acl]
    if appeal:
        cases = [c for c in cases if (c.auditor_appeal_judgement or '').lower() == appeal]
    if criticality:
        cases = [c for c in cases if (c.criticality or '') == criticality]
    if week:
        cases = [c for c in cases if (c.week or '') == week]
    if action_status:
        if action_status == 'appealed':
            cases = [c for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and (c.auditor_appeal_judgement or '').lower() == 'yes']
        elif action_status == 'unappealed':
            cases = [c for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and (c.auditor_appeal_judgement or '').lower() == 'no']
        elif action_status == 'incorrect':
            cases = [c for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and not (c.auditor_appeal_judgement or '').strip()]

    # Pre-Appeal filter: correct = no error, incorrect = AUDITOR_INCORRECT or BOTH_INCORRECT
    if pre_appeal == 'correct':
        cases = [c for c in cases if c.qc2_judgement not in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT')]
    elif pre_appeal == 'incorrect':
        cases = [c for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT')]

    # Post-Appeal filter: correct = appeal was won (overturned), incorrect = still marked incorrect
    if post_appeal == 'correct':
        cases = [c for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and (
            (c.qc2_appeal_judgement or '').lower() == 'valid'
        )]
    elif post_appeal == 'incorrect':
        cases = [c for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and not (
            (c.qc2_appeal_judgement or '').lower() == 'valid'
        )]
    if from_d:
        cases = [c for c in cases if (c.audit_date or '')[:10] >= from_d]
    if to_d:
        cases = [c for c in cases if (c.audit_date or '')[:10] <= to_d]

    month = args.get('f_month', '').strip()  # format: YYYY-MM
    if month:
        cases = [c for c in cases if (c.audit_date or '')[:7] == month]

    # SLA tab filter
    sla_tab = args.get('f_sla_tab', '').strip()
    if sla_tab == 'pending':
        cases = [c for c in cases if (c.sla_status or 'pending') == 'pending']
    elif sla_tab == 'appealed':
        cases = [c for c in cases if c.sla_status == 'appealed']
    elif sla_tab == 'no_action':
        cases = [c for c in cases if c.sla_status == 'no_action' and (c.auditor_action_type or '') != 'sla_breached']
    elif sla_tab == 'mgr_review':
        cases = [c for c in cases if c.manager_sla_status == 'pending']
    elif sla_tab == 'mgr_rejected':
        cases = [c for c in cases if c.manager_sla_status == 'rejected' and (c.manager_action_type or '') != 'sla_breached']
    elif sla_tab == 'mgr_edited':
        cases = [c for c in cases if c.manager_sla_status == 'approved_edited']
    elif sla_tab == 'breached':
        cases = [c for c in cases if c.cycle_stage in ('sla_breached_auditor', 'sla_breached_manager')]

    return cases


def _build_stats(cases):
    n   = len(cases)
    ai  = sum(1 for c in cases if c.qc2_judgement == 'AUDITOR_INCORRECT')
    bi  = sum(1 for c in cases if c.qc2_judgement == 'BOTH_INCORRECT')
    ap  = sum(1 for c in cases if (c.auditor_appeal_judgement or '').lower() == 'yes')
    geo = sum(1 for c in cases if 'geofence' in (c.qc2_reason or '').lower())

    reason_counts  = Counter(c.qc2_reason or '(blank)' for c in cases)
    resol_counts   = Counter(c.auditresolution or '(blank)' for c in cases)
    date_counts    = Counter(c.audit_date or '' for c in cases if c.audit_date)
    usecase_counts = Counter(c.usecase or '(blank)' for c in cases)

    auditor_counts    = Counter(c.auditor_login for c in cases)
    auditor_appeals   = Counter(c.auditor_login for c in cases if (c.auditor_appeal_judgement or '').lower() == 'yes')
    auditor_acl       = {c.auditor_login: c.ops_acl for c in cases}

    leaderboard = []
    for aud, cnt in auditor_counts.most_common(50):
        leaderboard.append({
            'name':     aud,
            'reverts':  cnt,
            'appeals':  auditor_appeals.get(aud, 0),
            'rate':     round(cnt / n * 100, 1) if n else 0,
            'acl':      (auditor_acl.get(aud) or '').replace('RDR_GEOSPATIAL_', ''),
        })

    top_reasons  = reason_counts.most_common(8)
    sorted_dates = sorted(date_counts.keys())

    # Top 10 auditors for chart
    top_auditors = auditor_counts.most_common(10)

    total_errors = ai + bi
    pre_appeal_quality = _calc_pre_appeal_quality(cases)
    post_appeal_quality = _calc_post_appeal_quality(cases)
    qc_override_rate = _calc_qc_override_rate(cases)

    # ── Excel "Auditor-Week" parity metrics ────────────────────────────────
    # Column names below match the Excel headers in row 4 of the
    # Auditor-Week sheet (RDR_auditor_level+quality file) exactly.
    #   D = Qc'd cases
    #   E = Disagreement volume
    #   F = Pre-appeal correct
    #   G = Pre-appeal incorrect
    #   H = Appeal volume
    #   I = Correct appeal
    #   J = Auditor pre quality
    #   K = Auditor post re-appeal quality
    # Judgement buckets are case-insensitive and strip whitespace.
    _PRE_CORRECT_JUDGEMENTS = {'QC_INCORRECT', 'BOTH_CORRECT', 'AUDITOR_CORRECT'}
    _PRE_INCORRECT_JUDGEMENTS = {'AUDITOR_INCORRECT', 'BOTH_INCORRECT'}

    qcd_cases = n  # D
    disagreement_volume = sum(  # E
        1 for c in cases if (c.qc2_judgement or '').strip()
    )
    pre_appeal_correct = sum(  # F
        1 for c in cases
        if (c.qc2_judgement or '').strip().upper() in _PRE_CORRECT_JUDGEMENTS
    )
    pre_appeal_incorrect = sum(  # G
        1 for c in cases
        if (c.qc2_judgement or '').strip().upper() in _PRE_INCORRECT_JUDGEMENTS
    )
    appeal_volume = sum(  # H: pre-incorrect AND appeal filed (YES)
        1 for c in cases
        if (c.qc2_judgement or '').strip().upper() in _PRE_INCORRECT_JUDGEMENTS
        and (c.auditor_appeal_judgement or '').strip().lower() == 'yes'
    )
    correct_appeals = sum(  # I
        1 for c in cases
        if (c.qc2_judgement or '').strip().upper() in _PRE_INCORRECT_JUDGEMENTS
        and _is_correct_appeal(c)
    )

    appealed_count = appeal_volume
    did_not_appeal_count = sum(1 for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and (c.auditor_appeal_judgement or '').lower() == 'no')
    unactioned_incorrect_count = total_errors - appealed_count - did_not_appeal_count

    # SLA cycle stats
    sla_pending          = sum(1 for c in cases if (c.sla_status or 'pending') == 'pending')
    sla_appealed         = sum(1 for c in cases if c.sla_status == 'appealed')
    sla_no_action        = sum(1 for c in cases if c.sla_status == 'no_action' and (c.auditor_action_type or '') != 'sla_breached')
    sla_breached_aud     = sum(1 for c in cases if c.cycle_stage == 'sla_breached_auditor')
    mgr_pending_review   = sum(1 for c in cases if c.manager_sla_status == 'pending')
    mgr_approved         = sum(1 for c in cases if c.manager_sla_status in ('approved', 'approved_edited'))
    mgr_approved_edited  = sum(1 for c in cases if c.manager_sla_status == 'approved_edited')
    mgr_rejected         = sum(1 for c in cases if c.manager_sla_status == 'rejected' and (c.manager_action_type or '') != 'sla_breached')
    mgr_breached         = sum(1 for c in cases if c.cycle_stage == 'sla_breached_manager')

    return {
        'total': n,
        'total_errors': total_errors,
        'appealed_count': appealed_count,
        'did_not_appeal_count': did_not_appeal_count,
        'unactioned_incorrect_count': unactioned_incorrect_count,
        'pre_appeal_quality': pre_appeal_quality,
        'post_appeal_quality': post_appeal_quality,
        'qc_override_rate': qc_override_rate,
        # Excel Auditor-Week parity (columns D–K)
        'qcd_cases': qcd_cases,                     # D
        'disagreement_volume': disagreement_volume, # E
        'pre_appeal_correct': pre_appeal_correct,   # F
        'pre_appeal_incorrect': pre_appeal_incorrect, # G
        'appeal_volume': appeal_volume,             # H
        'correct_appeals': correct_appeals,         # I
        'auditor_incorrect': ai,
        'both_incorrect': bi,
        'appeals': ap,
        'geofence': geo,
        'ai_pct':     round(ai / n * 100, 1) if n else 0,
        'bi_pct':     round(bi / n * 100, 1) if n else 0,
        'appeal_pct': round(ap / n * 100, 1) if n else 0,
        'geo_pct':    round(geo / n * 100, 1) if n else 0,
        'reason_labels': [r[0] for r in top_reasons],
        'reason_data':   [r[1] for r in top_reasons],
        'resol_labels':  list(resol_counts.keys()),
        'resol_data':    list(resol_counts.values()),
        'date_labels':   sorted_dates,
        'date_data':     [date_counts[d] for d in sorted_dates],
        'usecase_labels':list(usecase_counts.keys()),
        'usecase_data':  list(usecase_counts.values()),
        'top_aud_labels':[a[0] for a in top_auditors],
        'top_aud_data':  [a[1] for a in top_auditors],
        'leaderboard':   leaderboard,
        # SLA cycle stats
        'sla_pending':         sla_pending,
        'sla_appealed':        sla_appealed,
        'sla_no_action':       sla_no_action,
        'sla_breached_aud':    sla_breached_aud,
        'mgr_pending_review':  mgr_pending_review,
        'mgr_approved':        mgr_approved,
        'mgr_approved_edited': mgr_approved_edited,
        'mgr_rejected':        mgr_rejected,
        'mgr_breached':        mgr_breached,
    }


def _build_filter_options(all_cases):
    weeks_raw = set(c.week or '' for c in all_cases if c.week)
    weeks_sorted = sorted(weeks_raw, key=lambda w: int(w) if w.isdigit() else 999)
    
    # Extract unique months from audit_date (format: YYYY-MM)
    months_raw = set()
    for c in all_cases:
        if c.audit_date and len(c.audit_date) >= 7:
            months_raw.add(c.audit_date[:7])
    months_sorted = sorted(months_raw, reverse=True)

    # Location options — from User.location for auditors in this case set
    auditor_logins = set(c.auditor_login for c in all_cases)
    location_users = User.query.filter(User.username.in_(auditor_logins)).all()
    locations = sorted(set(u.location for u in location_users if u.location))

    return {
        'auditors':    sorted(set(c.auditor_login for c in all_cases)),
        'reasons':     sorted(set(c.qc2_reason or '' for c in all_cases if c.qc2_reason)),
        'sub_reasons': sorted(set(c.qc2_sub_reason or '' for c in all_cases if c.qc2_sub_reason)),
        'resolutions': sorted(set(c.auditresolution or '' for c in all_cases if c.auditresolution)),
        'acls':        sorted(set(c.ops_acl or '' for c in all_cases if c.ops_acl)),
        'appeals':     sorted(set(c.auditor_appeal_judgement or '' for c in all_cases if c.auditor_appeal_judgement)),
        'criticalities':sorted(set(c.criticality or '' for c in all_cases if c.criticality)),
        'weeks':       weeks_sorted,
        'months':      months_sorted,
        'locations':   locations,
    }


@bp.route('/')
@login_required
def index():
    from app.org_hierarchy import (
        get_visible_auditor_logins, get_span_filter_options,
        get_auditors_under_span, get_org_tree
    )

    role  = current_user.role
    level = current_user.job_level or (3 if role == 'auditor' else 4)

    # ── Auditor: own data only ────────────────────────────────────────────────
    if level <= 3:
        all_cases, active_upload = _get_active_cases(auditor_login=current_user.username)
        columns_present = _load_columns_present(active_upload)
        visible_cols = _compute_visible_cols('auditor', columns_present)
        filtered = _apply_filters(all_cases, request.args)
        opts = _build_filter_options(all_cases)
        stats = _build_stats(filtered)
        cases_dicts = [c.to_dict() for c in filtered]

        # 6b: build lifecycle map for auditor's cases
        from app.models import CaseLifecycle
        lifecycle_map = {}
        if all_cases:
            address_ids = list({c.address_id for c in all_cases if c.address_id})
            if address_ids:
                lifecycles = CaseLifecycle.query.filter(
                    CaseLifecycle.address_id.in_(address_ids),
                    CaseLifecycle.auditor_login == current_user.username
                ).all()
                for lc in lifecycles:
                    lifecycle_map[(lc.address_id, lc.audit_date, lc.auditor_login)] = lc

        return render_template('dashboard/auditor.html',
                               stats=stats, cases=filtered, cases_json=cases_dicts,
                               active_upload=active_upload, opts=opts,
                               args=request.args, role=role, visible_cols=visible_cols,
                               lifecycle_map=lifecycle_map)

    # ── Manager / Skip Manager: org-hierarchy-based access ───────────────────
    from datetime import date, timedelta
    active_upload = Upload.query.filter_by(is_active=True).first()
    columns_present = _load_columns_present(active_upload)
    visible_cols = _compute_visible_cols('manager', columns_present)

    by_alias, children = get_org_tree()

    # Determine base auditor set for this user's default view
    default_auditor_logins = get_visible_auditor_logins(current_user)

    # Span filter: f_span can be submitted multiple times (multiselect checkboxes)
    f_spans = request.args.getlist('f_span')
    f_spans = [s.strip() for s in f_spans if s.strip()]
    if f_spans:
        # Expand each selected span to its auditor logins
        span_auditors = set()
        for span in f_spans:
            span_auditors.update(get_auditors_under_span(span, children, by_alias))
        auditor_logins = span_auditors
    else:
        auditor_logins = default_auditor_logins

    # Load cases from last 60 days across all uploads (6a: default to last 2 months)
    cutoff = (date.today() - timedelta(days=60)).isoformat()
    q = RevertCase.query.filter(RevertCase.audit_date >= cutoff)
    if auditor_logins is not None:
        q = q.filter(RevertCase.auditor_login.in_(auditor_logins))
    q = q.order_by(RevertCase.audit_date.asc())
    all_cases = q.all()

    # Build lifecycle map for cases (6b: pass lifecycle data to templates)
    from app.models import CaseLifecycle
    lifecycle_map = {}
    if all_cases:
        case_keys = [(c.address_id, c.audit_date, c.auditor_login) for c in all_cases if c.address_id and c.audit_date and c.auditor_login]
        if case_keys:
            address_ids = list({k[0] for k in case_keys})
            lifecycles = CaseLifecycle.query.filter(
                CaseLifecycle.address_id.in_(address_ids)
            ).all()
            for lc in lifecycles:
                lifecycle_map[(lc.address_id, lc.audit_date, lc.auditor_login)] = lc

    # Build span filter options for the dropdown
    span_options = get_span_filter_options(current_user)

    opts = _build_filter_options(all_cases)
    opts['span_options'] = span_options
    opts['selected_spans'] = f_spans  # list of selected span aliases

    filtered = _apply_filters(all_cases, request.args)
    stats = _build_stats(filtered)
    cases_dicts = [c.to_dict() for c in filtered]

    # Hierarchical Manager View roll-up, rooted at the viewer's span
    span_rollup = _build_span_rollup(filtered, current_user)

    # Manager View — overall rollup (sum across entire filtered span) and
    # ACL share data for the pie chart. Both automatically reflect active
    # filters because they read from ``filtered``.
    overall_metrics = _compute_span_metrics(filtered)
    acl_counter = Counter(
        ((c.ops_acl or '').replace('RDR_GEOSPATIAL_', '') or 'Unknown')
        for c in filtered
    )
    acl_share = [
        {'name': name, 'count': count}
        for name, count in acl_counter.most_common()
    ]

    # QC2 reason share — scoped to POST-APPEAL cases (E − I).
    # See _build_span_rollup for the rationale; this keeps the chart total
    # tied to disagreements minus correct-appeals for the current selection.
    reason_counter = Counter()
    for c in filtered:
        if not (c.qc2_judgement or '').strip():
            continue
        if _is_correct_appeal(c):
            continue
        r = _normalize_qc2_reason(c.qc2_reason)
        reason_counter[r] += 1
    reason_share = [
        {'name': name, 'count': count}
        for name, count in reason_counter.most_common()
    ]

    # Flat map: row_id → {name, acl_share[], reason_share[]} for client-side updates
    acl_share_by_row = {}

    def _collect_acl(nodes):
        for n in nodes:
            acl_share_by_row[n['row_id']] = {
                'name': n['user'].display_name or n['user'].username,
                'username': n['user'].username,
                'acl_share': n['acl_share'],
                'reason_share': n['reason_share'],
            }
            _collect_acl(n['children'])
    _collect_acl(span_rollup)

    return render_template('dashboard/manager.html',
                           stats=stats, cases=filtered, cases_json=cases_dicts,
                           active_upload=active_upload, opts=opts,
                           args=request.args, role=role, visible_cols=visible_cols,
                           current_level=level, lifecycle_map=lifecycle_map,
                           span_rollup=span_rollup,
                           overall_metrics=overall_metrics,
                           acl_share=acl_share,
                           reason_share=reason_share,
                           acl_share_by_row=acl_share_by_row)


@bp.route('/api/stats')
@login_required
def api_stats():
    if current_user.role == 'auditor':
        all_cases, _ = _get_active_cases(auditor_login=current_user.username)
    else:
        all_cases, _ = _get_active_cases()
    cases = _apply_filters(all_cases, request.args)
    return jsonify(_build_stats(cases))


@bp.route('/export/csv')
@login_required
def export_csv():
    from app.org_hierarchy import get_visible_auditor_logins, get_auditors_under_span, get_org_tree
    from datetime import date, timedelta

    role = current_user.role
    level = current_user.job_level or (3 if role == 'auditor' else 4)

    # ── Mirror exactly what index() does to load cases ───────────────────────
    if level <= 3:
        # Auditor: own cases only, last 60 days
        all_cases, active_upload = _get_active_cases(auditor_login=current_user.username)
    else:
        # Manager / Skip Manager: org-hierarchy scoped, last 60 days
        active_upload = Upload.query.filter_by(is_active=True).first()
        by_alias, children = get_org_tree()
        default_auditor_logins = get_visible_auditor_logins(current_user)

        # Respect span filter if present
        f_spans = request.args.getlist('f_span')
        f_spans = [s.strip() for s in f_spans if s.strip()]
        if f_spans:
            span_auditors = set()
            for span in f_spans:
                span_auditors.update(get_auditors_under_span(span, children, by_alias))
            auditor_logins = span_auditors
        else:
            auditor_logins = default_auditor_logins

        cutoff = (date.today() - timedelta(days=60)).isoformat()
        q = RevertCase.query.filter(RevertCase.audit_date >= cutoff)
        if auditor_logins is not None:
            q = q.filter(RevertCase.auditor_login.in_(auditor_logins))
        q = q.order_by(RevertCase.audit_date.asc())
        all_cases = q.all()

    cases = _apply_filters(all_cases, request.args)
    _log('EXPORT', current_user.role, current_user.username,
         f'Exported {len(cases)} rows as CSV', 'ok')

    # Determine visible columns — fall back to full role column list if no upload metadata
    columns_present = set()
    if active_upload and active_upload.columns_present:
        try:
            columns_present = set(json.loads(active_upload.columns_present))
        except Exception:
            pass

    if not columns_present:
        columns_present = set(MANAGER_TABLE_COLS) if role in ('manager', 'skip_manager', 'admin') else set(AUDITOR_TABLE_COLS)

    visible_cols = _compute_visible_cols(role, columns_present)

    if not visible_cols:
        visible_cols = MANAGER_TABLE_COLS if role in ('manager', 'skip_manager', 'admin') else AUDITOR_TABLE_COLS

    # Materialise the full CSV in memory — avoids generator/request-context issues
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(visible_cols)
    for c in cases:
        w.writerow([getattr(c, col, '') or '' for col in visible_cols])

    output = buf.getvalue()
    fname = f'rdr_{current_user.username}_{datetime.utcnow().strftime("%Y%m%d")}.csv'
    return Response(
        output,
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename={fname}'}
    )


# ── Alias search API (managers and skip managers) ───────────────────────────
@bp.route('/api/alias-search')
@login_required
def api_alias_search():
    if current_user.role not in ('manager', 'skip_manager'):
        return jsonify({'error': 'forbidden'}), 403
    alias = request.args.get('alias', '').strip().lower()
    if not alias:
        return jsonify({'found': False})
    user = User.query.filter_by(username=alias).first()
    if not user:
        return jsonify({'found': False})
    if user.role in ('manager', 'skip_manager'):
        return jsonify({'found': True, 'url': url_for('dashboard.profile_manager', username=alias)})
    else:
        return jsonify({'found': True, 'url': url_for('dashboard.profile_auditor', username=alias)})


# ── Task 7.6: manager profile page ───────────────────────────────────────────
@bp.route('/profile/manager/<username>')
@login_required
def profile_manager(username):
    """
    Manager-drill profile page.

    Source-of-truth order (as per org-data policy):
      1. Org tree — User.org_manager, seeded from shobhb_org_structure CSV
      2. Revert history — AuditorManagerHistory, only when the org tree has
         nothing to say about an auditor

    Current Auditors = every user whose User.org_manager == this manager
    (i.e. the CSV says they report to this manager today). For auditors
    who were never in the CSV but did appear in an uploaded revert file
    under this manager, we fall back to history.

    Past Auditors = anyone with a history row pointing at this manager
    whose *current* org_manager is NOT this manager (they moved or the
    CSV was updated).
    """
    from sqlalchemy import func

    user = User.query.filter_by(username=username).first_or_404()

    # ── (1) Current auditors from the org tree (CSV-sourced) ────────────────
    org_tree_reports = User.query.filter(
        User.org_manager == username,
        User.role.in_(['auditor', 'manager', 'skip_manager']),
    ).order_by(User.username).all()

    # For display consistency with the old template shape, expose each
    # current auditor as {auditor_login, effective_date}. The effective_date
    # comes from the earliest history row for that auditor+manager pair
    # when we have one; otherwise '—'.
    history_for_mgr = AuditorManagerHistory.query.filter_by(
        manager_login=username
    ).order_by(AuditorManagerHistory.effective_date.asc()).all()
    earliest_assigned = {}
    for e in history_for_mgr:
        earliest_assigned.setdefault(e.auditor_login, e.effective_date)

    current_auditor_logins = {u.username for u in org_tree_reports}
    current_auditors = [
        type('Row', (), {
            'auditor_login': u.username,
            'effective_date': earliest_assigned.get(u.username, '—'),
        })()
        for u in org_tree_reports
    ]

    # ── (2) Fallback: auditors seen only in revert files, not in the CSV ────
    # Use history as the fallback source. Include only auditors whose
    # latest history row points to *this* manager AND who have no
    # org_manager entry at all in the User table (so we aren't fighting
    # the CSV).
    if history_for_mgr:
        subq = db.session.query(
            AuditorManagerHistory.auditor_login,
            func.max(AuditorManagerHistory.effective_date).label('max_date'),
        ).group_by(AuditorManagerHistory.auditor_login).subquery()

        latest_entries = db.session.query(AuditorManagerHistory).join(
            subq,
            (AuditorManagerHistory.auditor_login == subq.c.auditor_login) &
            (AuditorManagerHistory.effective_date == subq.c.max_date),
        ).all()

        latest_by_login = {e.auditor_login: e for e in latest_entries}

        # Auditors who exist in User table AND already have an org_manager
        # — we trust the CSV for those and skip the history fallback.
        users_with_org_mgr = {
            u.username for u in User.query.filter(
                User.org_manager.isnot(None),
                User.org_manager != '',
            ).all()
        }

        for aud_login, entry in latest_by_login.items():
            if entry.manager_login != username:
                continue
            if aud_login in current_auditor_logins:
                continue
            if aud_login in users_with_org_mgr:
                # CSV has an org_manager for them that isn't this manager
                # (otherwise they'd already be in current_auditor_logins).
                # Respect the CSV; do not override with history.
                continue
            current_auditors.append(type('Row', (), {
                'auditor_login': aud_login,
                'effective_date': entry.effective_date,
            })())
            current_auditor_logins.add(aud_login)

    current_auditors.sort(key=lambda r: r.auditor_login)

    # ── (3) Past auditors: had this manager at some point but don't now ─────
    auditors_who_had_this_mgr = {e.auditor_login for e in history_for_mgr}
    past_auditor_logins = auditors_who_had_this_mgr - current_auditor_logins

    past_auditors = []
    for aud_login in sorted(past_auditor_logins):
        aud_entries_with_mgr = [e for e in history_for_mgr if e.auditor_login == aud_login]
        if not aud_entries_with_mgr:
            continue
        assigned_date = min(e.effective_date for e in aud_entries_with_mgr)
        last_with_mgr = max(e.effective_date for e in aud_entries_with_mgr)
        # Departure = first entry after last_with_mgr across all their history
        all_aud_entries = AuditorManagerHistory.query.filter_by(
            auditor_login=aud_login
        ).order_by(AuditorManagerHistory.effective_date.asc()).all()
        departure_date = None
        for e in all_aud_entries:
            if e.effective_date > last_with_mgr:
                departure_date = e.effective_date
                break
        past_auditors.append({
            'auditor_login': aud_login,
            'assigned_date': assigned_date,
            'departure_date': departure_date or '—',
        })

    return render_template('dashboard/profile_manager.html',
                           manager_user=user,
                           current_auditors=current_auditors,
                           past_auditors=past_auditors)


# ── Task 11 extra: auditor profile by username (skip_manager view) ────────────
@bp.route('/profile/auditor/<username>')
@login_required
def profile_auditor(username):
    """View any user's profile — accessible to managers and skip managers."""
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return 'Forbidden', 403
    from collections import Counter as _Counter
    from app.models import AuditorManagerHistory
    from app.org_hierarchy import get_org_tree

    target_user = User.query.filter_by(username=username).first_or_404()
    level = target_user.job_level or 3

    # Manager info from org tree
    current_manager_alias = target_user.org_manager
    current_manager_user = User.query.filter_by(username=current_manager_alias).first() if current_manager_alias else None

    # Manager history
    mgr_history_entries = AuditorManagerHistory.query.filter_by(
        auditor_login=username
    ).order_by(AuditorManagerHistory.effective_date.asc()).all()
    manager_history = []
    for entry in mgr_history_entries:
        if not manager_history or manager_history[-1]['manager_login'] != entry.manager_login:
            manager_history.append({
                'manager_login': entry.manager_login,
                'effective_date': entry.effective_date,
            })

    # Direct reports and span tree
    by_alias, children = get_org_tree()
    direct_reports = [by_alias[a] for a in sorted(children.get(username, [])) if by_alias.get(a)]
    span_tree = []
    if level >= 4:
        for dr in direct_reports:
            dr_reports = [by_alias[a] for a in sorted(children.get(dr.username, [])) if by_alias.get(a)]
            span_tree.append({'user': dr, 'reports': dr_reports})

    # Revert history
    uploads_with_data = db.session.query(Upload).join(
        RevertCase, RevertCase.upload_id == Upload.id
    ).filter(
        RevertCase.auditor_login == username
    ).distinct().order_by(Upload.uploaded_at.desc()).all()

    history = []
    for upload in uploads_with_data:
        cases = RevertCase.query.filter_by(upload_id=upload.id, auditor_login=username).all()
        ai  = sum(1 for c in cases if c.qc2_judgement == 'AUDITOR_INCORRECT')
        bi  = sum(1 for c in cases if c.qc2_judgement == 'BOTH_INCORRECT')
        ap  = sum(1 for c in cases if (c.auditor_appeal_judgement or '').lower() == 'yes')
        top_reason = _Counter(c.qc2_reason for c in cases if c.qc2_reason).most_common(1)
        history.append({
            'upload':     upload,
            'total':      len(cases),
            'ai':         ai,
            'bi':         bi,
            'appeals':    ap,
            'top_reason': top_reason[0][0] if top_reason else '—',
            'ai_pct':     round(ai / len(cases) * 100, 1) if cases else 0,
        })

    return render_template('auth/profile.html',
                           user=target_user,
                           current_manager=current_manager_alias or 'sowkatta',
                           current_manager_user=current_manager_user,
                           manager_history=manager_history,
                           direct_reports=direct_reports,
                           span_tree=span_tree,
                           history=history,
                           level=level)


# ── Admin routes ─────────────────────────────────────────────────────────────

@bp.route('/admin/users')
@login_required
def admin_users():
    if current_user.role != 'admin':
        return 'Forbidden', 403
    users = User.query.order_by(User.username).all()
    return render_template('dashboard/admin_users.html', users=users)


@bp.route('/admin/set-role/<int:user_id>/<role>', methods=['POST'])
@login_required
def set_role(user_id, role):
    if current_user.role != 'admin':
        return 'Forbidden', 403
    if role not in {'admin', 'manager', 'auditor'}:
        return 'Invalid role', 400
    u = User.query.get_or_404(user_id)
    u.role = role
    db.session.commit()
    return jsonify({'ok': True, 'username': u.username, 'role': u.role})


@bp.route('/admin/access-log')
@login_required
def access_log():
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return 'Forbidden', 403
    logs = AccessLog.query.order_by(AccessLog.timestamp.desc()).limit(200).all()
    return render_template('dashboard/access_log.html', logs=logs)


@bp.route('/admin/access-log/clear', methods=['POST'])
@login_required
def clear_access_log():
    if current_user.role != 'admin':
        return 'Forbidden', 403
    AccessLog.query.delete()
    db.session.commit()
    return jsonify({'ok': True})


@bp.route('/admin/auditor-links')
@login_required
def auditor_links():
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return 'Forbidden', 403
    all_cases, active_upload = _get_active_cases()
    auditors = sorted(set(c.auditor_login for c in all_cases))
    return render_template('dashboard/auditor_links.html',
                           auditors=auditors,
                           active_upload=active_upload)
