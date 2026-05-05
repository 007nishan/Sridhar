"""
SLA Scheduler Jobs
Background jobs for SLA reminders and manager digest.

Key changes from original:
- Reminders use number breakup only (no AIDs listed)
- Both auditor AND manager get reminded when SLA is approaching
- Uses build_auditor_reminder / build_manager_reminder from slack_notify.py
- Manager digest uses status report format (number breakup)
"""
from datetime import datetime, timedelta
from collections import defaultdict
from app import db
from app.models import RevertCase
from app.slack_notify import (
    _get_slack_client, _get_user_id, _open_dm, _send_text,
    build_auditor_reminder, build_manager_reminder,
    _build_status_report, _format_status_report, _get_org_tree_for_slack,
    _get_all_auditors_under
)


def run_auditor_reminders(app):
    """
    Auditor SLA reminder job (runs every 30 minutes).
    Sends 6h and 3h reminders to auditors with pending cases.
    Number breakup only — no AIDs listed.
    """
    with app.app_context():
        try:
            client = _get_slack_client()
            if not client:
                print("[SLA Scheduler] Slack client not configured — skipping auditor reminders.")
                return

            dashboard_url = app.config.get('DASHBOARD_BASE_URL', 'http://127.0.0.1:5000')
            now = datetime.utcnow()

            # Query pending cases with future deadlines
            cases = RevertCase.query.filter(
                RevertCase.sla_status == 'pending',
                RevertCase.sla_deadline > now
            ).all()

            if not cases:
                return

            auditor_6h = defaultdict(list)
            auditor_3h = defaultdict(list)

            for case in cases:
                remaining = (case.sla_deadline - now).total_seconds()
                h6 = 6 * 3600
                h3 = 3 * 3600

                if remaining <= h3 and not case.auditor_3h_notified:
                    auditor_3h[case.auditor_login].append(case)
                elif remaining <= h6 and not case.auditor_6h_notified:
                    auditor_6h[case.auditor_login].append(case)

            # Send 6h reminders
            for auditor, aud_cases in auditor_6h.items():
                msg = build_auditor_reminder(auditor, len(aud_cases), 6, dashboard_url)
                user_id = _get_user_id(client, auditor)
                if not user_id:
                    continue
                channel_id = _open_dm(client, user_id)
                if not channel_id:
                    continue
                success = _send_text(client, channel_id, msg)
                if success:
                    for c in aud_cases:
                        c.auditor_6h_notified = True
                    db.session.commit()
                    print(f"[SLA Scheduler] ✅ Sent 6h reminder to auditor: {auditor} ({len(aud_cases)} cases)")
                else:
                    print(f"[SLA Scheduler] ❌ Failed 6h reminder to auditor: {auditor}")

            # Send 3h reminders
            for auditor, aud_cases in auditor_3h.items():
                msg = build_auditor_reminder(auditor, len(aud_cases), 3, dashboard_url)
                user_id = _get_user_id(client, auditor)
                if not user_id:
                    continue
                channel_id = _open_dm(client, user_id)
                if not channel_id:
                    continue
                success = _send_text(client, channel_id, msg)
                if success:
                    for c in aud_cases:
                        c.auditor_3h_notified = True
                    db.session.commit()
                    print(f"[SLA Scheduler] ✅ Sent 3h reminder to auditor: {auditor} ({len(aud_cases)} cases)")
                else:
                    print(f"[SLA Scheduler] ❌ Failed 3h reminder to auditor: {auditor}")

        except Exception as e:
            print(f"[SLA Scheduler] Error in auditor reminders: {e}")
            db.session.rollback()


def run_manager_reminders(app):
    """
    Manager SLA reminder job (runs every 30 minutes).
    Sends 6h and 3h reminders to managers when cases under their span
    are approaching SLA breach. Number breakup only — no AIDs.
    Also sends to managers when auditors haven't acted yet.
    """
    with app.app_context():
        try:
            client = _get_slack_client()
            if not client:
                print("[SLA Scheduler] Slack client not configured — skipping manager reminders.")
                return

            dashboard_url = app.config.get('DASHBOARD_BASE_URL', 'http://127.0.0.1:5000')
            now = datetime.utcnow()

            # Query all pending cases (auditor hasn't acted) with future deadlines
            pending_cases = RevertCase.query.filter(
                RevertCase.sla_status == 'pending',
                RevertCase.sla_deadline > now
            ).all()

            # Also query cases where auditor appealed but manager hasn't reviewed
            mgr_pending_cases = RevertCase.query.filter(
                RevertCase.manager_sla_status == 'pending',
                RevertCase.sla_deadline > now
            ).all()

            all_cases = pending_cases + mgr_pending_cases

            if not all_cases:
                return

            # Group by manager
            manager_6h_cases = defaultdict(list)
            manager_3h_cases = defaultdict(list)

            for case in all_cases:
                remaining = (case.sla_deadline - now).total_seconds()
                h6 = 6 * 3600
                h3 = 3 * 3600
                mgr = case.manager
                if not mgr:
                    continue

                if remaining <= h3 and not case.manager_3h_notified:
                    manager_3h_cases[mgr].append(case)
                elif remaining <= h6 and not case.manager_6h_notified:
                    manager_6h_cases[mgr].append(case)

            # Send 6h reminders to managers
            for manager, mgr_cases in manager_6h_cases.items():
                msg = build_manager_reminder(manager, len(mgr_cases), 6, dashboard_url)
                user_id = _get_user_id(client, manager)
                if not user_id:
                    continue
                channel_id = _open_dm(client, user_id)
                if not channel_id:
                    continue
                success = _send_text(client, channel_id, msg)
                if success:
                    for c in mgr_cases:
                        c.manager_6h_notified = True
                    db.session.commit()
                    print(f"[SLA Scheduler] ✅ Sent 6h reminder to manager: {manager} ({len(mgr_cases)} cases)")
                else:
                    print(f"[SLA Scheduler] ❌ Failed 6h reminder to manager: {manager}")

            # Send 3h reminders to managers
            for manager, mgr_cases in manager_3h_cases.items():
                msg = build_manager_reminder(manager, len(mgr_cases), 3, dashboard_url)
                user_id = _get_user_id(client, manager)
                if not user_id:
                    continue
                channel_id = _open_dm(client, user_id)
                if not channel_id:
                    continue
                success = _send_text(client, channel_id, msg)
                if success:
                    for c in mgr_cases:
                        c.manager_3h_notified = True
                    db.session.commit()
                    print(f"[SLA Scheduler] ✅ Sent 3h reminder to manager: {manager} ({len(mgr_cases)} cases)")
                else:
                    print(f"[SLA Scheduler] ❌ Failed 3h reminder to manager: {manager}")

        except Exception as e:
            print(f"[SLA Scheduler] Error in manager reminders: {e}")
            db.session.rollback()


def run_manager_digest(app):
    """
    Manager appeal digest job (runs every 6 hours).
    Sends status report (number breakup only) to each manager
    for cases awaiting their review.
    """
    with app.app_context():
        try:
            client = _get_slack_client()
            if not client:
                print("[SLA Scheduler] Slack client not configured — skipping manager digest.")
                return

            dashboard_url = app.config.get('DASHBOARD_BASE_URL', 'http://127.0.0.1:5000')
            now = datetime.utcnow()
            six_hours_ago = now - timedelta(hours=6)

            # Query cases awaiting manager review
            cases = RevertCase.query.filter(
                RevertCase.sla_status.in_(['appealed', 'reappealed']),
                RevertCase.manager_sla_status == 'pending',
                db.or_(
                    RevertCase.manager_digest_notified_at == None,
                    RevertCase.manager_digest_notified_at < six_hours_ago
                )
            ).all()

            if not cases:
                return

            # Group by manager
            manager_cases = defaultdict(list)
            for case in cases:
                if case.manager:
                    manager_cases[case.manager].append(case)

            # Build org tree for hierarchical notifications
            by_alias, children = _get_org_tree_for_slack()

            # Send digest to each manager
            for manager, mgr_cases in manager_cases.items():
                mgr_user = by_alias.get(manager)
                if not mgr_user:
                    continue

                # Get all auditors under this manager for status report
                all_auditors = _get_all_auditors_under(manager, children, by_alias)
                if not all_auditors:
                    # L4 with direct auditors
                    all_auditors = {c.auditor_login for c in mgr_cases}

                # Build status report (number breakup only)
                status = _build_status_report(list(all_auditors), now)
                status_text = _format_status_report(status)

                n = len(mgr_cases)
                msg = "\n".join([
                    f"📋 *Cases Awaiting Your Review*",
                    f"",
                    f"Hi *{manager}*, you have *{n} case{'s' if n != 1 else ''}* pending your review.",
                    f"",
                    status_text,
                    f"",
                    f"🔗 {dashboard_url}",
                ])

                user_id = _get_user_id(client, manager)
                if not user_id:
                    print(f"[SLA Scheduler] Could not resolve Slack ID for manager: {manager}")
                    continue
                channel_id = _open_dm(client, user_id)
                if not channel_id:
                    continue

                success = _send_text(client, channel_id, msg)
                if success:
                    for c in mgr_cases:
                        c.manager_digest_notified_at = now
                    db.session.commit()
                    print(f"[SLA Scheduler] ✅ Sent digest to manager: {manager} ({n} cases)")
                else:
                    print(f"[SLA Scheduler] ❌ Failed digest to manager: {manager}")

        except Exception as e:
            print(f"[SLA Scheduler] Error in manager digest: {e}")
            db.session.rollback()
