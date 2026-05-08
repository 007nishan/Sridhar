"""
SLA Scheduler Jobs
Background jobs for SLA reminders and manager digest.

Key changes from original:
- Reminders use number breakup only (no AIDs listed)
- Both auditor AND manager get reminded when SLA is approaching
- Uses build_auditor_reminder / build_manager_reminder from slack_notify.py
- Manager digest uses status report format (number breakup)
- All jobs are fully isolated: top-level try/except + per-item try/except
- All print() replaced with scheduler_logger calls
- Structured timing log written in finally block for every job run
"""
from datetime import datetime, timedelta, date
from collections import defaultdict
from app import db
from app.models import RevertCase
from app.logger import scheduler_logger
from app.slack_notify import (
    _get_slack_client, _get_user_id, _open_dm, _send_text,
    _dm_with_retry,
    build_auditor_reminder, build_manager_reminder,
    _build_status_report, _format_status_report, _get_org_tree_for_slack,
    _get_all_auditors_under
)


def _effective_deadline(sla_deadline, uploaded_at, holiday_dates):
    """
    Return the SLA deadline adjusted for holidays.

    For each holiday date (YYYY-MM-DD string) in *holiday_dates* that falls
    within the inclusive window [uploaded_at.date(), sla_deadline.date()],
    the deadline is extended by 48 hours.

    Returns *sla_deadline* unchanged if either *sla_deadline* or *uploaded_at*
    is None.
    """
    if sla_deadline is None or uploaded_at is None:
        return sla_deadline

    adjusted = sla_deadline
    start_date = uploaded_at.date()
    end_date = adjusted.date()

    for holiday_str in holiday_dates:
        try:
            holiday_date = date.fromisoformat(holiday_str)
        except (ValueError, TypeError):
            continue
        if start_date <= holiday_date <= end_date:
            adjusted = adjusted + timedelta(hours=48)
            # Recalculate end_date in case the extension pushes it further
            end_date = adjusted.date()

    return adjusted


def run_auditor_reminders(app):
    """
    Auditor SLA reminder job (runs every 30 minutes).
    Sends 6h and 3h reminders to auditors with pending cases.
    Number breakup only — no AIDs listed.
    """
    start = datetime.utcnow()
    success_count = 0
    fail_count = 0
    try:
        with app.app_context():
            client = _get_slack_client()
            if not client:
                scheduler_logger.warning(
                    '[run_auditor_reminders] Slack client not configured — skipping auditor reminders.'
                )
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
                try:
                    msg = build_auditor_reminder(auditor, len(aud_cases), 6, dashboard_url)
                    success = _dm_with_retry(client, auditor, msg)
                    if success:
                        for c in aud_cases:
                            c.auditor_6h_notified = True
                        db.session.commit()
                        scheduler_logger.info(
                            f'[run_auditor_reminders] Sent 6h reminder to auditor: {auditor} '
                            f'({len(aud_cases)} cases)'
                        )
                        success_count += 1
                    else:
                        scheduler_logger.warning(
                            f'[run_auditor_reminders] Failed 6h reminder to auditor: {auditor}'
                        )
                        fail_count += 1
                except Exception as e:
                    scheduler_logger.warning(
                        f'[run_auditor_reminders] Per-item error for {auditor}: {e}'
                    )
                    fail_count += 1

            # Send 3h reminders
            for auditor, aud_cases in auditor_3h.items():
                try:
                    msg = build_auditor_reminder(auditor, len(aud_cases), 3, dashboard_url)
                    success = _dm_with_retry(client, auditor, msg)
                    if success:
                        for c in aud_cases:
                            c.auditor_3h_notified = True
                        db.session.commit()
                        scheduler_logger.info(
                            f'[run_auditor_reminders] Sent 3h reminder to auditor: {auditor} '
                            f'({len(aud_cases)} cases)'
                        )
                        success_count += 1
                    else:
                        scheduler_logger.warning(
                            f'[run_auditor_reminders] Failed 3h reminder to auditor: {auditor}'
                        )
                        fail_count += 1
                except Exception as e:
                    scheduler_logger.warning(
                        f'[run_auditor_reminders] Per-item error for {auditor}: {e}'
                    )
                    fail_count += 1

    except Exception as e:
        scheduler_logger.error(f'[run_auditor_reminders] Job failed: {e}')
    finally:
        end = datetime.utcnow()
        scheduler_logger.info(
            f'[run_auditor_reminders] start={start.isoformat()} end={end.isoformat()} '
            f'success={success_count} fail={fail_count}'
        )


def run_manager_reminders(app):
    """
    Manager SLA reminder job (runs every 30 minutes).
    Sends 6h and 3h reminders to managers when cases under their span
    are approaching SLA breach. Number breakup only — no AIDs.
    Also sends to managers when auditors haven't acted yet.
    """
    start = datetime.utcnow()
    success_count = 0
    fail_count = 0
    try:
        with app.app_context():
            client = _get_slack_client()
            if not client:
                scheduler_logger.warning(
                    '[run_manager_reminders] Slack client not configured — skipping manager reminders.'
                )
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
                try:
                    msg = build_manager_reminder(manager, len(mgr_cases), 6, dashboard_url)
                    success = _dm_with_retry(client, manager, msg)
                    if success:
                        for c in mgr_cases:
                            c.manager_6h_notified = True
                        db.session.commit()
                        scheduler_logger.info(
                            f'[run_manager_reminders] Sent 6h reminder to manager: {manager} '
                            f'({len(mgr_cases)} cases)'
                        )
                        success_count += 1
                    else:
                        scheduler_logger.warning(
                            f'[run_manager_reminders] Failed 6h reminder to manager: {manager}'
                        )
                        fail_count += 1
                except Exception as e:
                    scheduler_logger.warning(
                        f'[run_manager_reminders] Per-item error for {manager}: {e}'
                    )
                    fail_count += 1

            # Send 3h reminders to managers
            for manager, mgr_cases in manager_3h_cases.items():
                try:
                    msg = build_manager_reminder(manager, len(mgr_cases), 3, dashboard_url)
                    success = _dm_with_retry(client, manager, msg)
                    if success:
                        for c in mgr_cases:
                            c.manager_3h_notified = True
                        db.session.commit()
                        scheduler_logger.info(
                            f'[run_manager_reminders] Sent 3h reminder to manager: {manager} '
                            f'({len(mgr_cases)} cases)'
                        )
                        success_count += 1
                    else:
                        scheduler_logger.warning(
                            f'[run_manager_reminders] Failed 3h reminder to manager: {manager}'
                        )
                        fail_count += 1
                except Exception as e:
                    scheduler_logger.warning(
                        f'[run_manager_reminders] Per-item error for {manager}: {e}'
                    )
                    fail_count += 1

    except Exception as e:
        scheduler_logger.error(f'[run_manager_reminders] Job failed: {e}')
    finally:
        end = datetime.utcnow()
        scheduler_logger.info(
            f'[run_manager_reminders] start={start.isoformat()} end={end.isoformat()} '
            f'success={success_count} fail={fail_count}'
        )


def run_manager_digest(app):
    """
    Manager appeal digest job (runs every 6 hours).
    Sends status report (number breakup only) to each manager
    for cases awaiting their review.
    """
    start = datetime.utcnow()
    success_count = 0
    fail_count = 0
    try:
        with app.app_context():
            client = _get_slack_client()
            if not client:
                scheduler_logger.warning(
                    '[run_manager_digest] Slack client not configured — skipping manager digest.'
                )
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
                try:
                    mgr_user = by_alias.get(manager)
                    if not mgr_user:
                        fail_count += 1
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

                    success = _dm_with_retry(client, manager, msg)
                    if success:
                        for c in mgr_cases:
                            c.manager_digest_notified_at = now
                        db.session.commit()
                        scheduler_logger.info(
                            f'[run_manager_digest] Sent digest to manager: {manager} ({n} cases)'
                        )
                        success_count += 1
                    else:
                        scheduler_logger.warning(
                            f'[run_manager_digest] Failed digest to manager: {manager}'
                        )
                        fail_count += 1
                except Exception as e:
                    scheduler_logger.warning(
                        f'[run_manager_digest] Per-item error for {manager}: {e}'
                    )
                    fail_count += 1

    except Exception as e:
        scheduler_logger.error(f'[run_manager_digest] Job failed: {e}')
    finally:
        end = datetime.utcnow()
        scheduler_logger.info(
            f'[run_manager_digest] start={start.isoformat()} end={end.isoformat()} '
            f'success={success_count} fail={fail_count}'
        )
