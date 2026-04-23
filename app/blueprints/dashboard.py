import csv
import io
from flask import Blueprint, render_template, jsonify, request, Response, redirect, url_for
from flask_login import login_required, current_user
from app.models import Upload, RevertCase, User, AccessLog
from collections import Counter
from datetime import datetime
from app import db

bp = Blueprint('dashboard', __name__)

TABLE_COLS = [
    'auditor_login','ops_acl','address_id','tracking_id',
    'auditor_dp_lat','auditor_dp_long','auditor_re_lat','auditor_re_long',
    'auditresolution','qc2_judgement','qc2_reason','qc2_sub_reason',
    'qc2_dp_lat','qc2_dp_long','qc2_re_lat','qc2_re_long',
    'qc2_remarks','qc2_map_source','auditor_appeal_judgement','qc2_appeal_judgement',
    'auditor_reappeal_judgement','auditor_reappeal_final_judgement',
    'auditor_reappeal_call_remarks','aud_current_geofence','aud_updated_geofence',
    'geofence_reduction_25m','geofence_creation_25m','suggestedgeocodepredp',
    'suggestedgeocodepre','dhdecoded','qc2_pod','manager','audit_date'
]


def _log(event, role, login, detail, status='ok'):
    try:
        entry = AccessLog(event=event, role=role, login=login, detail=detail, status=status)
        db.session.add(entry)
        db.session.commit()
    except Exception:
        db.session.rollback()


def _get_active_cases(auditor_login=None):
    active = Upload.query.filter_by(is_active=True).first()
    if not active:
        return [], None
    q = RevertCase.query.filter_by(upload_id=active.id)
    if auditor_login:
        q = q.filter_by(auditor_login=auditor_login.lower())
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
    reappeal  = args.get('f_reappeal', '').lower().strip()
    criticality = args.get('f_criticality', '').strip()
    week      = args.get('f_week', '').strip()

    action_status = args.get('f_action_status', '').lower().strip()

    if auditor:
        cases = [c for c in cases if c.auditor_login == auditor]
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
    if reappeal:
        cases = [c for c in cases if (c.auditor_reappeal_judgement or '').lower() == reappeal]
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
    if from_d:
        cases = [c for c in cases if (c.audit_date or '') >= from_d]
    if to_d:
        cases = [c for c in cases if (c.audit_date or '') <= to_d]

    if period and not (from_d or to_d):
        from datetime import date, timedelta
        today = date.today()
        if period == 'today':
            cases = [c for c in cases if (c.audit_date or '') == today.isoformat()]
        elif period == 'week':
            cutoff = (today - timedelta(days=7)).isoformat()
            cases = [c for c in cases if (c.audit_date or '') >= cutoff]
        elif period == 'month':
            cutoff = (today - timedelta(days=30)).isoformat()
            cases = [c for c in cases if (c.audit_date or '') >= cutoff]

    return cases


def _build_stats(cases):
    n   = len(cases)
    ai  = sum(1 for c in cases if c.qc2_judgement == 'AUDITOR_INCORRECT')
    bi  = sum(1 for c in cases if c.qc2_judgement == 'BOTH_INCORRECT')
    ap  = sum(1 for c in cases if (c.auditor_appeal_judgement or '').lower() == 'yes')
    re  = sum(1 for c in cases if (c.auditor_reappeal_judgement or '').lower() == 'yes')
    geo = sum(1 for c in cases if 'geofence' in (c.qc2_reason or '').lower())

    reason_counts  = Counter(c.qc2_reason or '(blank)' for c in cases)
    resol_counts   = Counter(c.auditresolution or '(blank)' for c in cases)
    date_counts    = Counter(c.audit_date or '' for c in cases if c.audit_date)
    usecase_counts = Counter(c.usecase or '(blank)' for c in cases)

    auditor_counts    = Counter(c.auditor_login for c in cases)
    auditor_appeals   = Counter(c.auditor_login for c in cases if (c.auditor_appeal_judgement or '').lower() == 'yes')
    auditor_reappeals = Counter(c.auditor_login for c in cases if (c.auditor_reappeal_judgement or '').lower() == 'yes')
    auditor_acl       = {c.auditor_login: c.ops_acl for c in cases}

    leaderboard = []
    for aud, cnt in auditor_counts.most_common(50):
        leaderboard.append({
            'name':     aud,
            'reverts':  cnt,
            'appeals':  auditor_appeals.get(aud, 0),
            'reappeals':auditor_reappeals.get(aud, 0),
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
    pre_appeal_correct = n - total_errors
    pre_appeal_quality = round((pre_appeal_correct / n * 100), 1) if n else 0

    appealed_count = sum(1 for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and (c.auditor_appeal_judgement or '').lower() == 'yes')
    did_not_appeal_count = sum(1 for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and (c.auditor_appeal_judgement or '').lower() == 'no')
    unactioned_incorrect_count = total_errors - appealed_count - did_not_appeal_count

    correct_appeals = sum(1 for c in cases if c.qc2_judgement in ('AUDITOR_INCORRECT', 'BOTH_INCORRECT') and ((c.qc2_appeal_judgement or '').lower() == 'valid' or (c.auditor_reappeal_final_judgement or '').lower() in ('auditor correct', 'both correct')))
    
    post_appeal_quality = round(((pre_appeal_correct + correct_appeals) / n * 100), 1) if n else 0

    return {
        'total': n,
        'total_errors': total_errors,
        'appealed_count': appealed_count,
        'did_not_appeal_count': did_not_appeal_count,
        'unactioned_incorrect_count': unactioned_incorrect_count,
        'pre_appeal_quality': pre_appeal_quality,
        'post_appeal_quality': post_appeal_quality,
        'auditor_incorrect': ai,
        'both_incorrect': bi,
        'appeals': ap,
        'reappeals': re,
        'geofence': geo,
        'ai_pct':     round(ai / n * 100, 1) if n else 0,
        'bi_pct':     round(bi / n * 100, 1) if n else 0,
        'appeal_pct': round(ap / n * 100, 1) if n else 0,
        'reapp_pct':  round(re / ap * 100, 1) if ap else 0,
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
    }


def _build_filter_options(all_cases):
    weeks_raw = set(c.week or '' for c in all_cases if c.week)
    weeks_sorted = sorted(weeks_raw, key=lambda w: int(w) if w.isdigit() else 999)
    return {
        'auditors':    sorted(set(c.auditor_login for c in all_cases)),
        'reasons':     sorted(set(c.qc2_reason or '' for c in all_cases if c.qc2_reason)),
        'sub_reasons': sorted(set(c.qc2_sub_reason or '' for c in all_cases if c.qc2_sub_reason)),
        'resolutions': sorted(set(c.auditresolution or '' for c in all_cases if c.auditresolution)),
        'acls':        sorted(set(c.ops_acl or '' for c in all_cases if c.ops_acl)),
        'appeals':     sorted(set(c.auditor_appeal_judgement or '' for c in all_cases if c.auditor_appeal_judgement)),
        'reappeals':   sorted(set(c.auditor_reappeal_judgement or '' for c in all_cases if c.auditor_reappeal_judgement)),
        'criticalities':sorted(set(c.criticality or '' for c in all_cases if c.criticality)),
        'weeks':       weeks_sorted,
    }


def _mgr_drill(cases, mgr_full_name):
    """Build drill-down data for a specific manager."""
    rows = [c for c in cases if ((c.manager or '').strip() or c.ops_acl or 'Unknown') == mgr_full_name]
    reason_counts = Counter(c.qc2_reason or '(blank)' for c in rows)
    top_reasons   = reason_counts.most_common(7)
    ap_y = sum(1 for c in rows if (c.auditor_appeal_judgement or '').lower() == 'yes')
    ap_n = sum(1 for c in rows if (c.auditor_appeal_judgement or '').lower() == 'no')
    re   = sum(1 for c in rows if (c.auditor_reappeal_judgement or '').lower() == 'yes')

    aud_cnt = Counter(c.auditor_login for c in rows)
    aud_ap  = Counter(c.auditor_login for c in rows if (c.auditor_appeal_judgement or '').lower() == 'yes')
    aud_re  = Counter(c.auditor_login for c in rows if (c.auditor_reappeal_judgement or '').lower() == 'yes')
    total   = len(rows)

    lb = []
    for aud, cnt in aud_cnt.most_common(20):
        lb.append({
            'name':     aud,
            'reverts':  cnt,
            'appeals':  aud_ap.get(aud, 0),
            'reappeals':aud_re.get(aud, 0),
            'rate':     round(cnt / total * 100, 1) if total else 0,
        })

    return {
        'reason_labels': [r[0] for r in top_reasons],
        'reason_data':   [r[1] for r in top_reasons],
        'appeal_data':   [ap_y, ap_n, re],
        'leaderboard':   lb,
        'total':         total,
        'auditor_count': len(aud_cnt),
    }


@bp.route('/')
@login_required
def index():
    role = current_user.role

    # URL-based auditor pre-filter (direct link feature)
    url_auditor = request.args.get('auditor', '').lower().strip()

    if role in ('admin', 'manager'):
        all_cases, active_upload = _get_active_cases()
        opts = _build_filter_options(all_cases)
        filtered = _apply_filters(all_cases, request.args)
        stats = _build_stats(filtered)
        cases_dicts = [c.to_dict() for c in filtered]
        return render_template('dashboard/manager.html',
                               stats=stats,
                               cases=filtered,
                               cases_json=cases_dicts,
                               active_upload=active_upload,
                               opts=opts,
                               args=request.args,
                               role=role,
                               table_cols=TABLE_COLS)
    else:
        # Auditor — own data only (enforce row-level security)
        all_cases, active_upload = _get_active_cases(auditor_login=current_user.username)
        filtered = _apply_filters(all_cases, request.args)
        opts = _build_filter_options(all_cases)
        stats = _build_stats(filtered)
        cases_dicts = [c.to_dict() for c in filtered]
        return render_template('dashboard/auditor.html',
                               stats=stats,
                               cases=filtered,
                               cases_json=cases_dicts,
                               active_upload=active_upload,
                               opts=opts,
                               args=request.args,
                               role=role,
                               table_cols=TABLE_COLS)


@bp.route('/api/mgr-drill')
@login_required
def api_mgr_drill():
    if current_user.role not in ('admin', 'manager'):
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
    if current_user.role in ('admin', 'manager'):
        all_cases, _ = _get_active_cases()
    else:
        all_cases, _ = _get_active_cases(auditor_login=current_user.username)

    cases = _apply_filters(all_cases, request.args)
    _log('EXPORT', current_user.role, current_user.username,
         f'Exported {len(cases)} rows as CSV', 'ok')

    def generate():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(TABLE_COLS)
        for c in cases:
            w.writerow([getattr(c, col, '') or '' for col in TABLE_COLS])
            yield buf.getvalue()
            buf.seek(0); buf.truncate(0)

    fname = f'rdr_{current_user.username}_{datetime.utcnow().strftime("%Y%m%d")}.csv'
    return Response(generate(), mimetype='text/csv',
                    headers={'Content-Disposition': f'attachment; filename={fname}'})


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
    if current_user.role not in ('admin', 'manager'):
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
    if current_user.role not in ('admin', 'manager'):
        return 'Forbidden', 403
    all_cases, active_upload = _get_active_cases()
    auditors = sorted(set(c.auditor_login for c in all_cases))
    return render_template('dashboard/auditor_links.html',
                           auditors=auditors,
                           active_upload=active_upload)
