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

    Formula (from Auditor-Week Excel sheet):
        Pre-Appeal Quality = (Qc'd cases - pre_incorrect) / Qc'd cases * 100

    Where:
        pre_incorrect = cases where qc2_judgement == 'AUDITOR_INCORRECT' only.
        BOTH_INCORRECT is treated as pre_correct (auditor not solely at fault).

    Returns 0.0 when len(cases) == 0.
    Returns a float in [0.0, 100.0].
    """
    n = len(cases)
    if n == 0:
        return 0.0
    ai_count = sum(1 for c in cases if c.qc2_judgement == 'AUDITOR_INCORRECT')
    return round((n - ai_count) / n * 100, 1)


def _calc_post_appeal_quality(cases: list) -> float:
    """
    Calculate Post-Appeal Quality.

    Formula (from Auditor-Week Excel sheet):
        Post-Appeal Quality = (Qc'd cases - pre_incorrect + correct_appeals) / Qc'd cases * 100

    Where:
        pre_incorrect    = cases where qc2_judgement == 'AUDITOR_INCORRECT'
        correct_appeals  = cases where qc2_appeal_judgement == 'valid'
                           (appeal was upheld / error overturned)

    Post-Appeal Quality >= Pre-Appeal Quality always holds because correct_appeals >= 0.

    Returns 0.0 when len(cases) == 0.
    Returns a float in [0.0, 100.0].
    """
    n = len(cases)
    if n == 0:
        return 0.0
    ai_count = sum(1 for c in cases if c.qc2_judgement == 'AUDITOR_INCORRECT')
    correct_appeals = sum(
        1 for c in cases
        if (c.qc2_appeal_judgement or '').lower() == 'valid'
    )
    return round((n - ai_count + correct_appeals) / n * 100, 1)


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
    period    = args.get('f_period', '').strip()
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

    if period and not (from_d or to_d):
        from datetime import date, timedelta
        today = date.today()
        if period == '7d':
            cutoff = (today - timedelta(days=7)).isoformat()
            cases = [c for c in cases if (c.audit_date or '') >= cutoff]
        elif period == '30d':
            cutoff = (today - timedelta(days=30)).isoformat()
            cases = [c for c in cases if (c.audit_date or '') >= cutoff]
        elif period == 'thisweek':
            # Sunday of current week (week starts Sunday)
            days_since_sunday = (today.weekday() + 1) % 7  # Monday=0..Sunday=6 → Sun=0
            cutoff = (today - timedelta(days=days_since_sunday)).isoformat()
            cases = [c for c in cases if (c.audit_date or '') >= cutoff]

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

    # Manager groups
    mgr_groups = {}
    for c in cases:
        mgr = (c.manager or '').strip() or (c.ops_acl or 'Unknown')
        if mgr not in mgr_groups:
            mgr_groups[mgr] = {'reverts': 0, 'ai': 0, 'appeals': 0, 'auditors': set()}
        mgr_groups[mgr]['reverts'] += 1
        if c.qc2_judgement == 'AUDITOR_INCORRECT':
            mgr_groups[mgr]['ai'] += 1
        if (c.auditor_appeal_judgement or '').lower() == 'yes':
            mgr_groups[mgr]['appeals'] += 1
        mgr_groups[mgr]['auditors'].add(c.auditor_login)

    mgr_summary = [
        {
            'name':     k.replace('RDR_GEOSPATIAL_', ''),
            'full_name':k,
            'reverts':  v['reverts'],
            'ai':       v['ai'],
            'appeals':  v['appeals'],
            'auditors': len(v['auditors']),
        }
        for k, v in sorted(mgr_groups.items(), key=lambda x: -x[1]['reverts'])
    ]

    total_errors = ai + bi
    pre_appeal_quality = _calc_pre_appeal_quality(cases)
    post_appeal_quality = _calc_post_appeal_quality(cases)
    qc_override_rate = _calc_qc_override_rate(cases)

    appealed_count = sum(1 for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and (c.auditor_appeal_judgement or '').lower() == 'yes')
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
        'mgr_summary':   mgr_summary,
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
        'managers':    sorted(set(c.manager for c in all_cases if c.manager)),
        'locations':   locations,
    }


def _mgr_drill(cases, mgr_full_name):
    """Build drill-down data for a specific manager."""
    rows = [c for c in cases if ((c.manager or '').strip() or c.ops_acl or 'Unknown') == mgr_full_name]
    reason_counts = Counter(c.qc2_reason or '(blank)' for c in rows)
    top_reasons   = reason_counts.most_common(7)
    ap_y = sum(1 for c in rows if (c.auditor_appeal_judgement or '').lower() == 'yes')
    ap_n = sum(1 for c in rows if (c.auditor_appeal_judgement or '').lower() == 'no')

    aud_cnt = Counter(c.auditor_login for c in rows)
    aud_ap  = Counter(c.auditor_login for c in rows if (c.auditor_appeal_judgement or '').lower() == 'yes')
    total   = len(rows)

    lb = []
    for aud, cnt in aud_cnt.most_common(20):
        lb.append({
            'name':     aud,
            'reverts':  cnt,
            'appeals':  aud_ap.get(aud, 0),
            'rate':     round(cnt / total * 100, 1) if total else 0,
        })

    return {
        'reason_labels': [r[0] for r in top_reasons],
        'reason_data':   [r[1] for r in top_reasons],
        'appeal_data':   [ap_y, ap_n],
        'leaderboard':   lb,
        'total':         total,
        'auditor_count': len(aud_cnt),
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

    return render_template('dashboard/manager.html',
                           stats=stats, cases=filtered, cases_json=cases_dicts,
                           active_upload=active_upload, opts=opts,
                           args=request.args, role=role, visible_cols=visible_cols,
                           current_level=level, lifecycle_map=lifecycle_map)


@bp.route('/api/mgr-drill')
@login_required
def api_mgr_drill():
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return jsonify({'error': 'forbidden'}), 403
    mgr = request.args.get('mgr', '')
    all_cases, _ = _get_active_cases()
    filtered = _apply_filters(all_cases, request.args)
    return jsonify(_mgr_drill(filtered, mgr))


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


# ── Task 7.5: alias search API (skip_manager only) ───────────────────────────
@bp.route('/api/alias-search')
@login_required
def api_alias_search():
    if current_user.role != 'skip_manager':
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
    user = User.query.filter_by(username=username).first_or_404()

    # All history entries for auditors who ever had this manager
    all_entries = AuditorManagerHistory.query.filter_by(
        manager_login=username
    ).order_by(AuditorManagerHistory.effective_date.asc()).all()

    # Most recent entry per auditor (across all managers)
    from sqlalchemy import func
    subq = db.session.query(
        AuditorManagerHistory.auditor_login,
        func.max(AuditorManagerHistory.effective_date).label('max_date')
    ).group_by(AuditorManagerHistory.auditor_login).subquery()

    latest_entries = db.session.query(AuditorManagerHistory).join(
        subq,
        (AuditorManagerHistory.auditor_login == subq.c.auditor_login) &
        (AuditorManagerHistory.effective_date == subq.c.max_date)
    ).all()

    # Current auditors: most recent entry points to this manager
    current_auditors = [e for e in latest_entries if e.manager_login == username]

    # Past auditors: had this manager at some point but most recent entry is different
    current_auditor_logins = {e.auditor_login for e in current_auditors}
    auditors_who_had_this_mgr = {e.auditor_login for e in all_entries}
    past_auditor_logins = auditors_who_had_this_mgr - current_auditor_logins

    # Build past auditors with assignment/departure info
    past_auditors = []
    for aud_login in sorted(past_auditor_logins):
        # Find when they were assigned to this manager
        aud_entries_with_mgr = [e for e in all_entries if e.auditor_login == aud_login]
        if aud_entries_with_mgr:
            assigned_date = min(e.effective_date for e in aud_entries_with_mgr)
            # Find when they left (next entry after last entry with this manager)
            all_aud_entries = AuditorManagerHistory.query.filter_by(
                auditor_login=aud_login
            ).order_by(AuditorManagerHistory.effective_date.asc()).all()
            last_with_mgr = max(e.effective_date for e in aud_entries_with_mgr)
            # Departure = first entry after last_with_mgr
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
