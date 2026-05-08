"""
SLA Revert Cycle Blueprint

Single 48-hour SLA window from upload time, shared by auditor and manager.
- Auditor must act (appeal/reappeal/no_action) within 48h
- If auditor appeals, manager must review within the same 48h window
- Slack fires at 6h and 3h remaining to both auditor (if pending) and manager (if appeal pending review)

Cycle stages:
  appeal_pending     → auditor has not yet acted
  appeal_reviewed    → manager has reviewed the appeal
  reappeal_pending   → auditor re-appealed, manager has not yet reviewed
  reappeal_reviewed  → manager has reviewed the re-appeal
  closed             → cycle complete
  sla_breached       → 48h window expired without full resolution
"""
from datetime import datetime
from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import RevertCase, CaseLifecycle
from app.logger import app_logger

bp = Blueprint('sla', __name__)


@bp.route('/action/<int:case_id>', methods=['POST'])
@login_required
def auditor_action(case_id):
    """Auditor (or manager on behalf) action: no_action, appeal, reappeal."""
    if current_user.role not in ('auditor', 'manager', 'skip_manager', 'admin'):
        return jsonify({'error': 'forbidden'}), 403

    case = RevertCase.query.get(case_id)
    if not case:
        return jsonify({'error': 'not found'}), 404

    # Auditors can only act on their own cases
    if current_user.role == 'auditor' and case.auditor_login != current_user.username:
        return jsonify({'error': 'forbidden'}), 403

    # Block if already fully closed
    if case.cycle_stage == 'closed':
        return jsonify({'error': 'case already closed'}), 409

    data = request.get_json() or {}
    action = data.get('action', '').strip().lower()
    remarks = data.get('remarks', '').strip()

    if action not in {'no_action', 'appeal', 'reappeal'}:
        return jsonify({'error': 'invalid action'}), 400

    # ── Phase-aware action validation ────────────────────────────────────────
    lifecycle = None
    if case.address_id and case.audit_date and case.auditor_login:
        lifecycle = CaseLifecycle.query.filter_by(
            address_id=case.address_id,
            audit_date=case.audit_date,
            auditor_login=case.auditor_login
        ).first()

    if lifecycle:
        current_phase = lifecycle.current_phase or 'phase1'
        if current_phase == 'phase1' and action == 'reappeal':
            return jsonify({'error': 'wrong_phase', 'message': 'Re-appeal is only allowed in Phase 2'}), 400
        if current_phase == 'phase2' and action == 'appeal':
            return jsonify({'error': 'wrong_phase', 'message': 'Appeal is only allowed in Phase 1'}), 400

    now = datetime.utcnow()

    try:
        if action == 'no_action':
            case.sla_status = 'no_action'
            case.auditor_action_at = now
            case.auditor_action_type = 'no_action'
            case.cycle_stage = 'closed'

            # Update lifecycle
            if lifecycle:
                phase = lifecycle.current_phase or 'phase1'
                if phase == 'phase1':
                    lifecycle.phase1_auditor_action = 'no_action'
                    lifecycle.phase1_auditor_action_at = now
                    lifecycle.final_judgement = 'Not Appealed'
                else:
                    lifecycle.phase2_auditor_action = 'no_action'
                    lifecycle.phase2_auditor_action_at = now
                    lifecycle.final_judgement = 'Not Re-Appealed'
                lifecycle.is_closed = True

        elif action == 'appeal':
            case.sla_status = 'appealed'
            case.auditor_action_at = now
            case.auditor_action_type = 'appeal'
            case.auditor_submitted_remarks = remarks
            case.auditor_appeal_submitted_remarks = remarks
            case.manager_sla_status = 'pending'
            case.cycle_stage = 'appeal_pending'
            case.manager_6h_notified = False
            case.manager_3h_notified = False

            # Update lifecycle
            if lifecycle:
                lifecycle.phase1_auditor_action = 'appeal'
                lifecycle.phase1_auditor_action_at = now
                lifecycle.phase1_auditor_remarks = remarks

        elif action == 'reappeal':
            case.sla_status = 'reappealed'
            case.auditor_action_at = now
            case.auditor_action_type = 'reappeal'
            case.auditor_submitted_remarks = remarks
            case.auditor_reappeal_submitted_remarks = remarks
            case.manager_sla_status = 'pending'
            case.cycle_stage = 'reappeal_pending'
            case.manager_6h_notified = False
            case.manager_3h_notified = False

            # Update lifecycle
            if lifecycle:
                lifecycle.phase2_auditor_action = 'reappeal'
                lifecycle.phase2_auditor_action_at = now
                lifecycle.phase2_auditor_remarks = remarks

        db.session.commit()
        app_logger.info(f'[auditor_action] action={action} case_id={case_id} user={current_user.username}')
        return jsonify({'status': 'ok'}), 200

    except Exception:
        db.session.rollback()
        return jsonify({'error': 'internal error'}), 500


@bp.route('/manager-action/<int:case_id>', methods=['POST'])
@login_required
def manager_action(case_id):
    """Manager action: approve, approve_edit, reject (with optional remarks for all)."""
    if current_user.role not in ('manager', 'skip_manager', 'admin'):
        return jsonify({'error': 'forbidden'}), 403

    case = RevertCase.query.get(case_id)
    if not case:
        return jsonify({'error': 'not found'}), 404

    if case.manager_sla_status != 'pending':
        return jsonify({'error': 'case already actioned'}), 409

    data = request.get_json() or {}
    action = data.get('action', '').strip().lower()
    remarks = data.get('remarks', '').strip()

    if action not in {'approve', 'approve_edit', 'reject'}:
        return jsonify({'error': 'invalid action'}), 400

    now = datetime.utcnow()
    is_reappeal = case.cycle_stage == 'reappeal_pending'

    # Load lifecycle
    lifecycle = None
    if case.address_id and case.audit_date and case.auditor_login:
        lifecycle = CaseLifecycle.query.filter_by(
            address_id=case.address_id,
            audit_date=case.audit_date,
            auditor_login=case.auditor_login
        ).first()

    try:
        case.manager_action_at = now

        if action == 'approve':
            case.manager_action_type = 'approve'
            case.manager_sla_status = 'approved'
            if is_reappeal:
                case.manager_reappeal_review_remarks = case.auditor_reappeal_submitted_remarks
                case.manager_review_remarks = case.auditor_reappeal_submitted_remarks
                case.cycle_stage = 'reappeal_reviewed'
                if lifecycle:
                    lifecycle.phase2_manager_action = 'approve'
                    lifecycle.phase2_manager_action_at = now
                    lifecycle.phase2_manager_remarks = case.auditor_reappeal_submitted_remarks
                    lifecycle.final_judgement = 'Re-Appeal Approved'
                    lifecycle.is_closed = True
            else:
                case.manager_appeal_review_remarks = case.auditor_appeal_submitted_remarks
                case.manager_review_remarks = case.auditor_appeal_submitted_remarks
                case.cycle_stage = 'appeal_reviewed'
                if lifecycle:
                    lifecycle.phase1_manager_action = 'approve'
                    lifecycle.phase1_manager_action_at = now
                    lifecycle.phase1_manager_remarks = case.auditor_appeal_submitted_remarks
                    lifecycle.final_judgement = 'Appeal Approved'
                    # NOT closed — eligible for phase 2

        elif action == 'approve_edit':
            case.manager_action_type = 'approve_edit'
            case.manager_sla_status = 'approved_edited'
            if is_reappeal:
                case.manager_reappeal_review_remarks = remarks
                case.manager_review_remarks = remarks
                case.cycle_stage = 'reappeal_reviewed'
                if lifecycle:
                    lifecycle.phase2_manager_action = 'approve_edit'
                    lifecycle.phase2_manager_action_at = now
                    lifecycle.phase2_manager_remarks = remarks
                    lifecycle.final_judgement = 'Re-Appeal Approved & Edited'
                    lifecycle.is_closed = True
            else:
                case.manager_appeal_review_remarks = remarks
                case.manager_review_remarks = remarks
                case.cycle_stage = 'appeal_reviewed'
                if lifecycle:
                    lifecycle.phase1_manager_action = 'approve_edit'
                    lifecycle.phase1_manager_action_at = now
                    lifecycle.phase1_manager_remarks = remarks
                    lifecycle.final_judgement = 'Appeal Approved & Edited'
                    # NOT closed — eligible for phase 2

        elif action == 'reject':
            case.manager_action_type = 'reject'
            case.manager_sla_status = 'rejected'
            case.manager_rejection_remarks = remarks
            case.cycle_stage = 'closed'
            if lifecycle:
                if is_reappeal:
                    lifecycle.phase2_manager_action = 'reject'
                    lifecycle.phase2_manager_action_at = now
                    lifecycle.phase2_manager_rejection_remarks = remarks
                    lifecycle.final_judgement = 'Re-Appeal Rejected'
                else:
                    lifecycle.phase1_manager_action = 'reject'
                    lifecycle.phase1_manager_action_at = now
                    lifecycle.phase1_manager_rejection_remarks = remarks
                    lifecycle.final_judgement = 'Appeal Rejected'
                lifecycle.is_closed = True

        db.session.commit()

        app_logger.info(f'[manager_action] action={action} case_id={case_id} user={current_user.username}')

        # Notify auditor of manager's decision via Slack (non-blocking)
        try:
            from app.slack_notify import notify_auditor_of_manager_decision
            from flask import current_app
            notify_auditor_of_manager_decision(
                case_id, action, remarks, current_app._get_current_object()
            )
        except Exception:
            pass

        return jsonify({'status': 'ok'}), 200

    except Exception:
        db.session.rollback()
        return jsonify({'error': 'internal error'}), 500


def _process_sla_breaches(holiday_dates=None):
    """
    Auto-close cases that have breached the 48h SLA window.
    A case is breached if _effective_deadline(sla_deadline, uploaded_at, holiday_dates) < now.

    *holiday_dates* is a set of YYYY-MM-DD strings loaded once per job run.
    """
    from app.sla_scheduler import _effective_deadline
    from app.models import Upload

    if holiday_dates is None:
        holiday_dates = set()

    now = datetime.utcnow()
    count = 0

    # Cases where auditor never acted
    breached_pending = RevertCase.query.filter(
        RevertCase.sla_status == 'pending',
        RevertCase.sla_deadline.isnot(None)
    ).all()
    breached_pending = [
        case for case in breached_pending
        if _effective_deadline(
            case.sla_deadline,
            Upload.query.get(case.upload_id).uploaded_at if case.upload_id else None,
            holiday_dates
        ) < now
    ]
    for case in breached_pending:
        case.sla_status = 'no_action'
        case.auditor_action_type = 'sla_breached'
        case.auditor_action_at = now
        case.cycle_stage = 'sla_breached'
        count += 1

        # Update lifecycle
        if case.address_id and case.audit_date and case.auditor_login:
            lc = CaseLifecycle.query.filter_by(
                address_id=case.address_id,
                audit_date=case.audit_date,
                auditor_login=case.auditor_login
            ).first()
            if lc and not lc.is_closed:
                phase = lc.current_phase or 'phase1'
                if phase == 'phase1':
                    lc.phase1_auditor_action = 'sla_breached'
                    lc.phase1_auditor_action_at = now
                    lc.final_judgement = 'Appeal SLA Breached'
                else:
                    lc.phase2_auditor_action = 'sla_breached'
                    lc.phase2_auditor_action_at = now
                    lc.final_judgement = 'Re-Appeal SLA Breached'
                lc.is_closed = True

    # Cases where auditor appealed but manager never reviewed
    breached_mgr_candidates = RevertCase.query.filter(
        RevertCase.manager_sla_status == 'pending',
        RevertCase.sla_deadline.isnot(None)
    ).all()
    breached_mgr = [
        case for case in breached_mgr_candidates
        if _effective_deadline(
            case.sla_deadline,
            Upload.query.get(case.upload_id).uploaded_at if case.upload_id else None,
            holiday_dates
        ) < now
    ]
    for case in breached_mgr:
        case.manager_sla_status = 'rejected'
        case.manager_action_type = 'sla_breached'
        case.manager_action_at = now
        case.cycle_stage = 'sla_breached'
        count += 1

        # Update lifecycle
        if case.address_id and case.audit_date and case.auditor_login:
            lc = CaseLifecycle.query.filter_by(
                address_id=case.address_id,
                audit_date=case.audit_date,
                auditor_login=case.auditor_login
            ).first()
            if lc and not lc.is_closed:
                phase = lc.current_phase or 'phase1'
                if phase == 'phase1':
                    lc.phase1_manager_action = 'sla_breached'
                    lc.phase1_manager_action_at = now
                    lc.final_judgement = 'Appeal SLA Breached'
                else:
                    lc.phase2_manager_action = 'sla_breached'
                    lc.phase2_manager_action_at = now
                    lc.final_judgement = 'Re-Appeal SLA Breached'
                lc.is_closed = True

    if count:
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()

    # Send breach notifications
    if count > 0:
        try:
            from flask import current_app
            _send_breach_notifications(
                breached_pending + breached_mgr,
                current_app._get_current_object()
            )
        except Exception as e:
            print(f"[SLA Breach] Notification error: {e}")

    return count


def _send_breach_notifications(breached_cases, app):
    """Send Slack DMs to auditors and managers (hierarchically) when SLA is breached."""
    import threading

    def _run():
        with app.app_context():
            from app.slack_notify import (
                _get_slack_client, _dm, _dm_with_retry, _get_org_tree_for_slack, _get_all_auditors_under
            )
            from app.models import User

            client = _get_slack_client()
            if not client:
                return

            dashboard_url = app.config.get('DASHBOARD_BASE_URL', 'http://127.0.0.1:5000')
            by_alias, children = _get_org_tree_for_slack()

            # Group breached cases by auditor
            from collections import defaultdict
            auditor_breaches = defaultdict(list)
            for case in breached_cases:
                auditor_breaches[case.auditor_login].append(case)

            # Notify each auditor
            for auditor_alias, cases in auditor_breaches.items():
                lines = [
                    f"🔴 *SLA Breached — Action Required*",
                    f"",
                    f"Hi *{auditor_alias}*, the following case(s) have breached the 48-hour SLA window:",
                    f"",
                    f"```",
                    f"{'Auditor':<20} {'AID':<25} {'Phase'}",
                    f"{'-'*60}",
                ]
                for c in cases:
                    phase = 'Re-Appeal SLA Breach' if c.cycle_stage == 'sla_breached' and c.sla_status == 'reappealed' else 'Appeal SLA Breach'
                    aid = (c.address_id or c.tracking_id or str(c.id))[:25]
                    lines.append(f"{auditor_alias:<20} {aid:<25} {phase}")
                lines.extend([
                    f"```",
                    f"",
                    f"⚠️ You are solely responsible for this SLA breach.",
                    f"🔗 {dashboard_url}",
                ])
                _dm_with_retry(client, auditor_alias, "\n".join(lines))

            # Notify managers hierarchically
            # Collect all managers who need to be notified
            managers_notified = set()
            for auditor_alias, cases in auditor_breaches.items():
                auditor_user = by_alias.get(auditor_alias)
                mgr = auditor_user.org_manager if auditor_user else None
                while mgr:
                    if mgr in managers_notified:
                        break
                    managers_notified.add(mgr)
                    mgr_user = by_alias.get(mgr)
                    if mgr_user and mgr_user.org_manager:
                        mgr = mgr_user.org_manager.lower()
                    else:
                        break

            for mgr_alias in managers_notified:
                # Find breached cases under this manager
                all_under = _get_all_auditors_under(mgr_alias, children, by_alias)
                mgr_cases = [c for c in breached_cases if c.auditor_login in all_under]
                if not mgr_cases:
                    continue

                lines = [
                    f"🔴 *SLA Breach Alert — Cases Under Your Span*",
                    f"",
                    f"Hi *{mgr_alias}*, the following case(s) have breached the 48-hour SLA window:",
                    f"",
                    f"```",
                    f"{'Auditor':<20} {'AID':<25} {'Phase'}",
                    f"{'-'*60}",
                ]
                for c in mgr_cases:
                    phase = 'Re-Appeal SLA Breach' if c.sla_status == 'reappealed' else 'Appeal SLA Breach'
                    aid = (c.address_id or c.tracking_id or str(c.id))[:25]
                    lines.append(f"{c.auditor_login:<20} {aid:<25} {phase}")
                lines.extend([
                    f"```",
                    f"",
                    f"🔗 {dashboard_url}",
                ])
                _dm_with_retry(client, mgr_alias, "\n".join(lines))

    threading.Thread(target=_run, daemon=True).start()
