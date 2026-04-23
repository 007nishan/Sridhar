import urllib.parse
import urllib.request
import json
from flask import Blueprint, redirect, url_for, request, render_template, flash, jsonify
from flask_login import login_user, logout_user, login_required, current_user
from app import db
from app.models import User, AccessLog, RevertCase, Upload

bp = Blueprint('auth', __name__)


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
        role_req = request.form.get('role', 'auditor')
        email = (request.form.get('email') or '').strip().lower()
        slack_configured = bool(current_app_config_slack())

        if not alias:
            flash('Enter your login ID.', 'error')
            return redirect(url_for('auth.login'))

        # Check if alias exists in any upload's data
        has_data = db.session.query(RevertCase.id).filter_by(
            auditor_login=alias).first() is not None

        # Check if user profile already exists
        existing = User.query.filter_by(username=alias).first()

        if role_req in ('manager', 'admin'):
            if alias in ('manager', 'admin'):
                user = existing or _upsert_user(alias, role=role_req)
                login_user(user)
                _log('LOGIN', user.role, alias, 'Manual login — hardcoded role', 'ok')
                return redirect(url_for('dashboard.index'))
            elif existing and existing.role in ('manager', 'admin'):
                login_user(existing)
                _log('LOGIN', existing.role, alias, 'Manual login — manager', 'ok')
                return redirect(url_for('dashboard.index'))
            else:
                flash('Manager/Admin access not granted for this ID. Contact admin.', 'error')
                _log('LOGIN_FAIL', role_req, alias, 'Manager login denied', 'warn')
                return redirect(url_for('auth.login'))

        # Auditor: allow if data exists OR profile already exists
        if has_data or existing:
            user = _upsert_user(alias)
            # Update email if provided
            if email and not user.email:
                user.email = email
                db.session.commit()
            login_user(user)
            _log('LOGIN', user.role, alias,
                 f'Manual login — {"existing profile" if existing else "new profile from data"}',
                 'ok')
            return redirect(url_for('dashboard.index'))

        # Unknown alias — require email verification
        if not email:
            # Show email field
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
        flash(f'Identity verified. Your account is pending manager approval. '
              f'Contact your manager to get access.', 'info')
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
    """Returns known auditor aliases for login autocomplete."""
    # From user profiles
    profile_aliases = [u.username for u in
                       User.query.filter_by(role='auditor').order_by(User.username).all()]
    # From current active upload data
    from app.models import Upload
    active = Upload.query.filter_by(is_active=True).first()
    data_aliases = []
    if active:
        rows = db.session.query(RevertCase.auditor_login).filter_by(
            upload_id=active.id).distinct().all()
        data_aliases = [r[0] for r in rows]

    all_aliases = sorted(set(profile_aliases + data_aliases))
    return jsonify(all_aliases)


# ── Auditor profile & history ─────────────────────────────────────────────────
@bp.route('/profile')
@login_required
def profile():
    """Auditor's own profile with cross-upload history."""
    from collections import Counter
    from app.models import Upload

    # All uploads that contain this auditor's data
    uploads_with_data = db.session.query(Upload).join(
        RevertCase, RevertCase.upload_id == Upload.id
    ).filter(
        RevertCase.auditor_login == current_user.username
    ).distinct().order_by(Upload.uploaded_at.desc()).all()

    history = []
    for upload in uploads_with_data:
        cases = RevertCase.query.filter_by(
            upload_id=upload.id,
            auditor_login=current_user.username
        ).all()
        ai  = sum(1 for c in cases if c.qc2_judgement == 'AUDITOR_INCORRECT')
        bi  = sum(1 for c in cases if c.qc2_judgement == 'BOTH_INCORRECT')
        ap  = sum(1 for c in cases if (c.auditor_appeal_judgement or '').lower() == 'yes')
        top_reason = Counter(c.qc2_reason for c in cases if c.qc2_reason).most_common(1)
        history.append({
            'upload':      upload,
            'total':       len(cases),
            'ai':          ai,
            'bi':          bi,
            'appeals':     ap,
            'top_reason':  top_reason[0][0] if top_reason else '—',
            'ai_pct':      round(ai / len(cases) * 100, 1) if cases else 0,
        })

    return render_template('auth/profile.html',
                           history=history,
                           user=current_user)


@bp.route('/logout')
@login_required
def logout():
    _log('LOGOUT', current_user.role, current_user.username, 'Logged out', 'ok')
    logout_user()
    return redirect(url_for('auth.login'))


@bp.route('/pending-approvals')
@login_required
def pending_approvals():
    if current_user.role not in ('admin', 'manager'):
        return 'Forbidden', 403
    pending = User.query.filter_by(pending_approval=True).order_by(User.created_at.desc()).all()
    return render_template('auth/pending_approvals.html', pending=pending)


@bp.route('/approve/<int:user_id>', methods=['POST'])
@login_required
def approve_user(user_id):
    if current_user.role not in ('admin', 'manager'):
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
    if current_user.role not in ('admin', 'manager'):
        return 'Forbidden', 403
    user = User.query.get_or_404(user_id)
    db.session.delete(user)
    db.session.commit()
    _log('REJECT', current_user.role, current_user.username,
         f'Rejected user: {user.username}', 'warn')
    return jsonify({'ok': True})
