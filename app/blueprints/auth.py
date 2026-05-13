import urllib.parse
import urllib.request
import json
from flask import Blueprint, redirect, url_for, request, render_template, flash, jsonify
from flask_login import login_user, logout_user, login_required, current_user
from app import db
from app.models import User, AccessLog, RevertCase, Upload

bp = Blueprint('auth', __name__)

# ── Role assignment constants ─────────────────────────────────────────────────
SKIP_MANAGER_ALIASES = frozenset({'sowkatta', 'shobhb', 'rchettri'})

KNOWN_MANAGERS = [
    'kschau', 'mypwsekh', 'utwsingh', 'zaidaffn', 'sandefsb',
    'zgsampat', 'saifumh', 'nsarwar', 'akhmula', 'manikkoy',
    'rohanjit', 'karivep', 'aiswm', 'edasudhe', 'wpedarla',
    'anurkris', 'budumus', 'smeghams'
]


def assign_role(alias: str, stored_role) -> str:
    """Pure function. Returns correct role for alias. Never downgrades skip_manager/manager."""
    if not alias:
        return 'auditor'
    if alias in SKIP_MANAGER_ALIASES:
        return 'skip_manager'
    manager_aliases = {u.username for u in User.query.filter(
        User.role.in_(['manager', 'skip_manager'])
    ).all()}
    if alias in manager_aliases:
        return stored_role if stored_role in ('skip_manager', 'manager') else 'manager'
    if stored_role in ('skip_manager', 'manager'):
        return stored_role
    return 'auditor'


def validate_alias(alias: str) -> bool:
    return isinstance(alias, str) and len(alias) >= 3


def _seed_known_managers():
    """Create User records for all known managers and skip managers if they don't exist."""
    try:
        seeded = 0
        # Seed skip managers
        for alias in SKIP_MANAGER_ALIASES:
            existing = User.query.filter_by(username=alias).first()
            if not existing:
                db.session.add(User(username=alias, display_name=alias, role='skip_manager'))
                seeded += 1
            elif existing.role not in ('skip_manager',):
                existing.role = 'skip_manager'
                seeded += 1
        # Seed managers (only if not already skip_manager)
        for alias in KNOWN_MANAGERS:
            existing = User.query.filter_by(username=alias).first()
            if not existing:
                db.session.add(User(username=alias, display_name=alias, role='manager'))
                seeded += 1
            elif existing.role == 'auditor':
                existing.role = 'manager'
                seeded += 1
        if seeded:
            db.session.commit()
    except Exception:
        db.session.rollback()


def _log(event, role, login, detail, status='ok'):
    try:
        db.session.add(AccessLog(event=event, role=role, login=login,
                                 detail=detail, status=status))
        db.session.commit()
    except Exception:
        db.session.rollback()


def _upsert_user(username, display_name=None, slack_user_id=None,
                 photo_url=None, role=None):
    """
    Get or create a user profile. Never downgrades an existing role.
    Slack fields are updated if provided (future-proof for OAuth).
    """
    user = User.query.filter_by(username=username.lower()).first()
    if not user:
        user = User(
            username=username.lower(),
            display_name=display_name or username,
            slack_user_id=slack_user_id,
            photo_url=photo_url,
            role=role or 'auditor'
        )
        db.session.add(user)
    else:
        # Update Slack fields if we now have them
        if slack_user_id and not user.slack_user_id:
            user.slack_user_id = slack_user_id
        if display_name and not user.display_name:
            user.display_name = display_name
        if photo_url and not user.photo_url:
            user.photo_url = photo_url
        # Never downgrade role
        if role and role != 'auditor' and user.role == 'auditor':
            user.role = role
    db.session.commit()
    return user


# ── Manual login (alias-based, no Slack needed) ─────────────────────────────
@bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        alias = (request.form.get('alias') or '').strip().lower()
        email = (request.form.get('email') or '').strip().lower()
        slack_configured = bool(current_app_config_slack())

        if not alias:
            flash('Enter your login ID.', 'error')
            return redirect(url_for('auth.login'))

        # Seed known managers on every login attempt (cheap no-op if already seeded)
        _seed_known_managers()

        # Check if alias exists in any upload's data
        has_data = db.session.query(RevertCase.id).filter_by(
            auditor_login=alias).first() is not None

        # Check if user profile already exists
        existing = User.query.filter_by(username=alias).first()

        # Determine correct role via assign_role (handles skip_manager, manager, auditor)
        tentative_role = assign_role(alias, existing.role if existing else None)

        # If elevated role (manager/skip_manager): allow login if profile exists or alias is known
        if tentative_role in ('manager', 'skip_manager'):
            user = existing or _upsert_user(alias, role=tentative_role)
            if user.role != tentative_role:
                user.role = tentative_role
                db.session.commit()
            login_user(user)
            _log('LOGIN', user.role, alias, f'Login — {tentative_role}', 'ok')
            return redirect(url_for('dashboard.index'))

        # Auditor: allow if data exists OR profile already exists
        if has_data or existing:
            user = _upsert_user(alias)
            if email and not user.email:
                user.email = email
                db.session.commit()
            new_role = assign_role(user.username, user.role)
            if user.role != new_role:
                user.role = new_role
                db.session.commit()
            login_user(user)
            _log('LOGIN', user.role, alias,
                 f'Login — {"existing profile" if existing else "new profile from data"}', 'ok')
            return redirect(url_for('dashboard.index'))

        # Unknown alias — require email verification
        if not email:
            return render_template('auth/login.html',
                                   slack_configured=slack_configured,
                                   show_email=True,
                                   prefill_alias=alias)

        # Validate email format: alias@amazon.com
        expected_email = f'{alias}@amazon.com'
        if email != expected_email:
            flash(f'Email must be {expected_email} to verify your identity.', 'error')
            _log('LOGIN_FAIL', 'auditor', alias,
                 f'Email mismatch: provided {email}', 'warn')
            return render_template('auth/login.html',
                                   slack_configured=slack_configured,
                                   show_email=True,
                                   prefill_alias=alias)

        # Email matches — create pending profile
        user = _upsert_user(alias)
        user.email = email
        user.email_verified = True
        user.pending_approval = True
        db.session.commit()

        _log('PENDING_REQUEST', 'auditor', alias,
             f'New user pending approval — email: {email}', 'info')
        flash('Identity verified. Your account is pending manager approval. '
              'Contact your manager to get access.', 'info')
        return redirect(url_for('auth.login'))

    slack_configured = bool(current_app_config_slack())
    return render_template('auth/login.html',
                           slack_configured=slack_configured,
                           show_email=False,
                           prefill_alias='')


def current_app_config_slack():
    from flask import current_app
    return current_app.config.get('SLACK_CLIENT_ID', '')


# ── Slack OAuth (ready for when credentials are added) ──────────────────────
@bp.route('/slack/login')
def slack_login():
    from flask import current_app
    client_id = current_app.config.get('SLACK_CLIENT_ID', '')
    if not client_id:
        flash('Slack OAuth not configured yet.', 'error')
        return redirect(url_for('auth.login'))
    redirect_uri = current_app.config['SLACK_REDIRECT_URI']
    params = urllib.parse.urlencode({
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'scope': 'identity.basic,identity.avatar',
        'state': 'rdr-dashboard',
    })
    return redirect(f'https://slack.com/oauth/v2/authorize?{params}')


@bp.route('/slack/callback')
def slack_callback():
    from flask import current_app
    code = request.args.get('code')
    if not code:
        flash('Slack login failed.', 'error')
        return redirect(url_for('auth.login'))

    client_id     = current_app.config['SLACK_CLIENT_ID']
    client_secret = current_app.config['SLACK_CLIENT_SECRET']
    redirect_uri  = current_app.config['SLACK_REDIRECT_URI']

    data = urllib.parse.urlencode({
        'client_id': client_id, 'client_secret': client_secret,
        'code': code, 'redirect_uri': redirect_uri,
    }).encode()
    with urllib.request.urlopen(
            urllib.request.Request('https://slack.com/api/oauth.v2.access', data=data)
    ) as resp:
        token_data = json.loads(resp.read())

    if not token_data.get('ok'):
        flash(f"Slack error: {token_data.get('error')}", 'error')
        return redirect(url_for('auth.login'))

    access_token = token_data.get('authed_user', {}).get('access_token')
    with urllib.request.urlopen(urllib.request.Request(
        'https://slack.com/api/users.identity',
        headers={'Authorization': f'Bearer {access_token}'}
    )) as resp:
        identity = json.loads(resp.read())

    if not identity.get('ok'):
        flash('Could not fetch Slack identity.', 'error')
        return redirect(url_for('auth.login'))

    slack_id  = identity['user']['id']
    alias     = identity['user']['name'].lower()
    real_name = identity['user'].get('real_name', alias)
    photo_url = identity['user'].get('image_72', '')

    # Check by slack_id first, then alias
    user = User.query.filter_by(slack_user_id=slack_id).first() or \
           User.query.filter_by(username=alias).first()

    user = _upsert_user(alias, display_name=real_name,
                        slack_user_id=slack_id, photo_url=photo_url)
    login_user(user)
    _log('LOGIN', user.role, alias, 'Slack OAuth login', 'ok')
    return redirect(url_for('dashboard.index'))


# ── API: autocomplete auditor aliases ────────────────────────────────────────
@bp.route('/api/aliases')
def api_aliases():
    """
    Returns all known aliases (auditor/manager/skip_manager) with display names.

    Explicitly excludes admin users. This endpoint powers the login page
    autocomplete and the dashboard's Auditor / Search-Alias combo boxes.
    """
    ALLOWED_ROLES = ('auditor', 'manager', 'skip_manager')

    all_users = User.query.filter(User.role.in_(ALLOWED_ROLES)) \
        .order_by(User.username).all()

    # Build alias → name map from the User table (no admins by construction).
    alias_map = {u.username: u.display_name or u.username for u in all_users}

    # Also include aliases from active upload data that aren't in the User
    # table yet. A known admin alias must NEVER appear in suggestions even if
    # their username shows up in a revert case, so we re-check every candidate.
    from app.models import Upload
    active = Upload.query.filter_by(is_active=True).first()
    if active:
        rows = db.session.query(RevertCase.auditor_login).filter_by(
            upload_id=active.id).distinct().all()
        unknown = [login for (login,) in rows if login and login not in alias_map]
        if unknown:
            # Bulk look up these aliases; anyone with role='admin' is dropped.
            existing = {
                u.username: u for u in User.query.filter(
                    User.username.in_(unknown)
                ).all()
            }
            for login in unknown:
                user = existing.get(login)
                if user and user.role == 'admin':
                    continue  # defense: never suggest admin aliases
                name = (user.display_name if user else None) or login
                alias_map[login] = name

    # Return sorted list of {alias, name} objects
    result = sorted(
        [{'alias': k, 'name': v} for k, v in alias_map.items()],
        key=lambda x: x['alias']
    )
    return jsonify(result)


# ── Auditor profile & history ─────────────────────────────────────────────────
@bp.route('/profile')
@login_required
def profile():
    """User's own profile — works for all levels."""
    from collections import Counter
    from app.models import Upload, AuditorManagerHistory
    from app.org_hierarchy import get_org_tree, get_auditors_under_span

    user = current_user
    level = user.job_level or 3

    # Manager info from User.org_manager (source of truth from CSV)
    current_manager_alias = user.org_manager
    current_manager_user = User.query.filter_by(username=current_manager_alias).first() if current_manager_alias else None

    # Manager history from AuditorManagerHistory (upload-based changes)
    mgr_history_entries = AuditorManagerHistory.query.filter_by(
        auditor_login=user.username
    ).order_by(AuditorManagerHistory.effective_date.asc()).all()
    manager_history = []
    for entry in mgr_history_entries:
        if not manager_history or manager_history[-1]['manager_login'] != entry.manager_login:
            manager_history.append({
                'manager_login': entry.manager_login,
                'effective_date': entry.effective_date,
            })

    # Direct reports from org tree
    by_alias, children = get_org_tree()
    direct_reports = []
    for child_alias in sorted(children.get(user.username, [])):
        child_user = by_alias.get(child_alias)
        if child_user:
            direct_reports.append(child_user)

    # For L4+: build clickable span tree (direct reports + their reports)
    span_tree = []
    if level >= 4:
        for dr in direct_reports:
            dr_reports = [by_alias[a] for a in sorted(children.get(dr.username, [])) if by_alias.get(a)]
            span_tree.append({'user': dr, 'reports': dr_reports})

    # Revert history (all uploads)
    uploads_with_data = db.session.query(Upload).join(
        RevertCase, RevertCase.upload_id == Upload.id
    ).filter(
        RevertCase.auditor_login == user.username
    ).distinct().order_by(Upload.uploaded_at.desc()).all()

    history = []
    for upload in uploads_with_data:
        cases = RevertCase.query.filter_by(
            upload_id=upload.id, auditor_login=user.username
        ).all()
        ai  = sum(1 for c in cases if c.qc2_judgement == 'AUDITOR_INCORRECT')
        bi  = sum(1 for c in cases if c.qc2_judgement == 'BOTH_INCORRECT')
        ap  = sum(1 for c in cases if (c.auditor_appeal_judgement or '').lower() == 'yes')
        top_reason = Counter(c.qc2_reason for c in cases if c.qc2_reason).most_common(1)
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
                           user=user,
                           current_manager=current_manager_alias or 'sowkatta',
                           current_manager_user=current_manager_user,
                           manager_history=manager_history,
                           direct_reports=direct_reports,
                           span_tree=span_tree,
                           history=history,
                           level=level)


@bp.route('/logout')
@login_required
def logout():
    _log('LOGOUT', current_user.role, current_user.username, 'Logged out', 'ok')
    logout_user()
    return redirect(url_for('auth.login'))


@bp.route('/pending-approvals')
@login_required
def pending_approvals():
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return 'Forbidden', 403
    pending = User.query.filter_by(pending_approval=True).order_by(User.created_at.desc()).all()
    return render_template('auth/pending_approvals.html', pending=pending)


@bp.route('/approve/<int:user_id>', methods=['POST'])
@login_required
def approve_user(user_id):
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return 'Forbidden', 403
    user = User.query.get_or_404(user_id)
    user.pending_approval = False
    db.session.commit()
    _log('APPROVE', current_user.role, current_user.username,
         f'Approved user: {user.username}', 'ok')
    return jsonify({'ok': True, 'username': user.username})


@bp.route('/reject/<int:user_id>', methods=['POST'])
@login_required
def reject_user(user_id):
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return 'Forbidden', 403
    user = User.query.get_or_404(user_id)
    db.session.delete(user)
    db.session.commit()
    _log('REJECT', current_user.role, current_user.username,
         f'Rejected user: {user.username}', 'warn')
    return jsonify({'ok': True})


# ── Add alias route (skip_manager only) ──────────────────────────────────────
@bp.route('/add-alias', methods=['POST'])
@login_required
def add_alias():
    if current_user.role != 'skip_manager':
        return jsonify({'error': 'forbidden'}), 403
    alias = request.json.get('alias', '').strip().lower()
    role = request.json.get('role', '')
    if not validate_alias(alias):
        return jsonify({'error': 'alias_too_short'}), 400
    if role not in ('manager', 'skip_manager'):
        return jsonify({'error': 'invalid_role'}), 400
    existing = User.query.filter_by(username=alias).first()
    if existing and existing.role in ('manager', 'skip_manager'):
        return jsonify({'info': 'already_elevated', 'username': alias, 'role': existing.role})
    if existing:
        existing.role = role
        db.session.commit()
        return jsonify({'ok': True, 'username': alias, 'role': role})
    new_user = User(username=alias, display_name=alias, role=role)
    db.session.add(new_user)
    db.session.commit()
    return jsonify({'ok': True, 'username': alias, 'role': role})
