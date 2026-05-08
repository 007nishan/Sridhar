"""
Slack notification helpers for the RDR Dashboard.

Notifications sent:
1. On upload: DM to each auditor with their new cases (48h SLA)
2. On upload: DM to each manager with hierarchical breakdown + status report
3. On manager action: DM to auditor with outcome (approved/rejected/edited)
4. SLA reminders (via APScheduler): 6h and 3h warnings to both auditor and manager
"""
import time
import time as _time
import threading
from collections import defaultdict
from datetime import datetime, timedelta
from flask import current_app
from app import db
from app.models import RevertCase, User, CaseLifecycle
from app.logger import app_logger


def _get_slack_client():
    try:
        from slack_sdk import WebClient
        token = current_app.config.get('SLACK_BOT_TOKEN', '')
        if not token:
            return None
        return WebClient(token=token)
    except Exception:
        return None


def _get_user_id(client, alias):
    """Resolve alias → Slack user_id via alias@amazon.com email lookup."""
    try:
        resp = client.users_lookupByEmail(email=f"{alias.strip().lower()}@amazon.com")
        return resp['user']['id']
    except Exception:
        return None


def _open_dm(client, user_id):
    """Open a DM channel with a user and return the channel_id."""
    try:
        resp = client.conversations_open(users=user_id)
        return resp['channel']['id']
    except Exception:
        return None


def _send_text(client, channel_id, text):
    """Send a plain text DM. Returns True on success."""
    try:
        client.chat_postMessage(channel=channel_id, text=text)
        return True
    except Exception:
        return False


def _dm(client, alias, text):
    """Resolve alias, open DM, send text. Returns True on success."""
    user_id = _get_user_id(client, alias)
    if not user_id:
        print(f"[Slack] Could not resolve Slack ID for: {alias}")
        return False
    channel_id = _open_dm(client, user_id)
    if not channel_id:
        print(f"[Slack] Could not open DM for: {alias}")
        return False
    return _send_text(client, channel_id, text)


def _dm_with_retry(client, alias, text, max_retries=3):
    """Wrap _dm() with exponential backoff retry logic.

    Attempts to send a DM up to max_retries times with delays [2, 4, 8] seconds.
    Returns True on first success, False if all retries are exhausted.
    Never raises an exception.
    """
    delays = [2, 4, 8]
    for attempt in range(max_retries):
        success = _dm(client, alias, text)
        if success:
            app_logger.info(f'[Slack] DM sent to {alias} on attempt {attempt + 1}')
            return True
        wait = delays[attempt] if attempt < len(delays) else 8
        app_logger.warning(f'[Slack] Retry {attempt + 1}/{max_retries} for {alias} in {wait}s')
        _time.sleep(wait)
    app_logger.error(f'[Slack] All {max_retries} retries failed for {alias}')
    return False


# ── Auditor upload notification ───────────────────────────────────────────────

def _build_auditor_upload_message(alias, new_cases, all_auditor_cases_for_status, dashboard_url):
    """
    DM to auditor on upload: only NEW cases (unique AID+AuditDate not seen before).
    Shows 48h SLA, breakdown by week/month/audit_date, plus status report of all their cases.
    """
    n = len(new_cases)
    if n == 0:
        return None

    week_counts = defaultdict(int)
    month_counts = defaultdict(int)
    date_counts = defaultdict(int)

    for c in new_cases:
        w = (c.week or '').strip() or '(not set)'
        m = (c.audit_date or '')[:7].strip() or '(not set)'
        d = (c.audit_date or '').strip() or '(not set)'
        week_counts[w] += 1
        month_counts[m] += 1
        date_counts[d] += 1

    lines = [
        f"👋 Hi *{alias}*!",
        f"",
        f"A new revert batch has been uploaded. You have *{n} new case{'s' if n != 1 else ''}* to review within *48 hours*.",
        f"Please submit your judgement and remarks at the earliest:",
        f"🔗 {dashboard_url}",
        f"",
        f"*📊 Breakdown of your {n} new cases:*",
        f"",
    ]

    # Week-wise
    lines.append("*Week-wise:*")
    lines.append("```")
    lines.append(f"{'Week':<14} {'Cases':>6}")
    lines.append(f"{'-'*22}")
    for wk in sorted(week_counts.keys(), key=lambda x: (x == '(not set)', x)):
        label = f"Week {wk}" if wk != '(not set)' else '(not set)'
        lines.append(f"{label:<14} {week_counts[wk]:>6}")
    lines.append(f"{'-'*22}")
    lines.append(f"{'Total':<14} {sum(week_counts.values()):>6}")
    lines.append("```")
    lines.append("")

    # Month-wise
    lines.append("*Month-wise:*")
    lines.append("```")
    lines.append(f"{'Month':<14} {'Cases':>6}")
    lines.append(f"{'-'*22}")
    for mo in sorted(month_counts.keys(), key=lambda x: (x == '(not set)', x)):
        lines.append(f"{mo:<14} {month_counts[mo]:>6}")
    lines.append(f"{'-'*22}")
    lines.append(f"{'Total':<14} {sum(month_counts.values()):>6}")
    lines.append("```")
    lines.append("")

    # Audit-date-wise
    lines.append("*Audit Date-wise:*")
    lines.append("```")
    lines.append(f"{'Date':<14} {'Cases':>6}")
    lines.append(f"{'-'*22}")
    sorted_dates = sorted(date_counts.keys(), key=lambda x: (x == '(not set)', x))
    for dt in sorted_dates[:20]:
        lines.append(f"{dt:<14} {date_counts[dt]:>6}")
    if len(sorted_dates) > 20:
        remaining = sum(date_counts[d] for d in sorted_dates[20:])
        lines.append(f"{'(+more dates)':<14} {remaining:>6}")
    lines.append(f"{'-'*22}")
    lines.append(f"{'Total':<14} {sum(date_counts.values()):>6}")
    lines.append("```")
    lines.append("")

    # Status report for all their cases (including previously ingested)
    if all_auditor_cases_for_status:
        status = _build_auditor_status_report(all_auditor_cases_for_status)
        lines.append(_format_auditor_status_report(status))
        lines.append("")

    # Accountability notice
    lines.extend([
        "─" * 40,
        "⚠️ *Important Reminder:*",
        "It is your responsibility to ensure your Appeals and Re-Appeals are reviewed, approved, or edited and approved by your Manager within the 48-hour SLA window.",
        "",
        "If the SLA is breached due to absence of Managerial approval, *you are solely responsible* for the breach.",
        "Please follow up with your Manager proactively if your appeal is pending review.",
        "─" * 40,
    ])

    return "\n".join(lines)


# ── Status report (for previously ingested cases) ─────────────────────────────

def _build_status_report(auditor_logins, now=None):
    """
    Build a status report for a set of auditor logins.
    Returns number breakup only — no AIDs.
    """
    if now is None:
        now = datetime.utcnow()

    h6 = now + timedelta(hours=6)
    h3 = now + timedelta(hours=3)

    # Query all open cases for these auditors
    cases = RevertCase.query.filter(
        RevertCase.auditor_login.in_(auditor_logins),
        RevertCase.sla_status.in_(['pending', 'appealed', 'reappealed'])
    ).all()

    pending_appeal = 0       # auditor hasn't acted yet
    pending_reappeal = 0     # auditor re-appealed, manager hasn't reviewed
    sla_breached = 0         # already breached
    three_h_remaining = 0    # ≤3h left
    six_h_remaining = 0      # ≤6h left (but >3h)

    for c in cases:
        if c.cycle_stage == 'sla_breached':
            sla_breached += 1
            continue

        deadline = c.sla_deadline
        if not deadline:
            continue

        if deadline < now:
            sla_breached += 1
        elif deadline <= h3:
            three_h_remaining += 1
        elif deadline <= h6:
            six_h_remaining += 1

        if c.sla_status == 'pending':
            pending_appeal += 1
        elif c.sla_status == 'appealed' and c.manager_sla_status == 'pending':
            pending_reappeal += 1  # actually pending manager review of appeal
        elif c.sla_status == 'reappealed' and c.manager_sla_status == 'pending':
            pending_reappeal += 1

    return {
        'pending_appeal': pending_appeal,
        'pending_reappeal': pending_reappeal,
        'sla_breached': sla_breached,
        'three_h_remaining': three_h_remaining,
        'six_h_remaining': six_h_remaining,
    }


def _build_auditor_status_report(cases, now=None):
    """
    Build a personal status report for a single auditor's cases.
    Covers: pending appeal, pending re-appeal (awaiting manager), SLA breached, 3h/6h remaining.
    """
    if now is None:
        now = datetime.utcnow()

    h6 = now + timedelta(hours=6)
    h3 = now + timedelta(hours=3)

    pending_action = 0        # auditor hasn't acted yet
    awaiting_mgr_review = 0   # auditor appealed/re-appealed, manager hasn't reviewed
    sla_breached = 0
    three_h_remaining = 0
    six_h_remaining = 0

    for c in cases:
        if c.cycle_stage == 'sla_breached':
            sla_breached += 1
            continue

        deadline = c.sla_deadline
        if not deadline:
            continue

        if deadline < now:
            sla_breached += 1
        elif deadline <= h3:
            three_h_remaining += 1
        elif deadline <= h6:
            six_h_remaining += 1

        if c.sla_status == 'pending':
            pending_action += 1
        elif c.sla_status in ('appealed', 'reappealed') and c.manager_sla_status == 'pending':
            awaiting_mgr_review += 1

    return {
        'pending_action': pending_action,
        'awaiting_mgr_review': awaiting_mgr_review,
        'sla_breached': sla_breached,
        'three_h_remaining': three_h_remaining,
        'six_h_remaining': six_h_remaining,
    }


def _format_auditor_status_report(report):
    """Format the auditor status report dict into Slack text."""
    lines = [
        "*📋 Your Overall Case Status:*",
        "```",
        f"{'Pending Your Action':<42} {report['pending_action']:>5}",
        f"{'Awaiting Manager Review/Approval':<42} {report['awaiting_mgr_review']:>5}",
        f"{'SLA Breached':<42} {report['sla_breached']:>5}",
        f"{'⚠️  6 Hours Remaining':<42} {report['six_h_remaining']:>5}",
        f"{'🚨 3 Hours Remaining':<42} {report['three_h_remaining']:>5}",
        "```",
    ]
    return "\n".join(lines)


def _format_status_report(report):
    """Format the status report dict into Slack text."""
    lines = [
        "*📋 Status Report (Previously Ingested Cases):*",
        "```",
        f"{'Pending Auditor Action (Appeal)':<40} {report['pending_appeal']:>5}",
        f"{'Pending Manager Review (Appeal/Re-Appeal)':<40} {report['pending_reappeal']:>5}",
        f"{'SLA Breached':<40} {report['sla_breached']:>5}",
        f"{'⚠️  6 Hours Remaining':<40} {report['six_h_remaining']:>5}",
        f"{'🚨 3 Hours Remaining':<40} {report['three_h_remaining']:>5}",
        "```",
    ]
    return "\n".join(lines)


# ── Manager upload notification ───────────────────────────────────────────────

def _get_org_tree_for_slack():
    """Build alias → direct reports map from User.org_manager."""
    all_users = User.query.all()
    children = defaultdict(list)  # manager_alias → [direct report aliases]
    by_alias = {u.username: u for u in all_users}
    for u in all_users:
        if u.org_manager:
            children[u.org_manager.lower()].append(u.username)
    return by_alias, children


def _get_all_auditors_under(alias, children, by_alias, visited=None):
    """Recursively get all L2/L3 auditor logins under a given alias."""
    if visited is None:
        visited = set()
    if alias in visited:
        return set()
    visited.add(alias)

    result = set()
    for child in children.get(alias, []):
        u = by_alias.get(child)
        if u and u.job_level in (2, 3):
            result.add(child)
        else:
            result.update(_get_all_auditors_under(child, children, by_alias, visited))
    return result


def _build_manager_upload_message(manager_alias, manager_user, new_cases_by_auditor,
                                   direct_report_breakdown, status_report, dashboard_url):
    """
    DM to manager on upload.
    - direct_report_breakdown: {direct_report_alias: new_revert_count}
    - new_cases_by_auditor: {auditor_alias: count} for all auditors under this manager
    - status_report: dict from _build_status_report
    """
    total_new = sum(new_cases_by_auditor.values())
    level = manager_user.job_level or 4

    lines = [
        f"👋 Hi *{manager_alias}*!",
        f"",
        f"A new revert batch has been uploaded.",
        f"",
    ]

    # Direct reports breakdown (hierarchical)
    if direct_report_breakdown:
        lines.append(f"*📥 New Reverts Under Your Span ({total_new} total):*")
        lines.append("```")
        lines.append(f"{'Direct Report':<25} {'New Reverts':>12}")
        lines.append(f"{'-'*40}")
        for dr_alias in sorted(direct_report_breakdown.keys()):
            count = direct_report_breakdown[dr_alias]
            dr_user = User.query.filter_by(username=dr_alias).first()
            dr_name = (dr_user.display_name or dr_alias) if dr_user else dr_alias
            lines.append(f"{dr_name[:25]:<25} {count:>12}")
        lines.append(f"{'-'*40}")
        lines.append(f"{'TOTAL':<25} {total_new:>12}")
        lines.append("```")
        lines.append("")

    # Status report for previously ingested cases
    lines.append(_format_status_report(status_report))
    lines.append("")
    lines.append(f"🔗 View full dashboard: {dashboard_url}")

    return "\n".join(lines)


# ── Main upload notification dispatcher ──────────────────────────────────────

def send_upload_notifications(upload_id, app):
    """
    Send Slack DMs after an upload:
    1. Each auditor: their new cases with 48h SLA
    2. Each manager (hierarchical): new reverts under their span + status report

    Runs in a background thread.
    """
    def _run():
        with app.app_context():
            client = _get_slack_client()
            if not client:
                print("[Slack] Bot token not configured — skipping notifications.")
                return

            dashboard_url = app.config.get('DASHBOARD_BASE_URL', 'http://127.0.0.1:5000')
            now = datetime.utcnow()

            # Load only NEW cases from this upload (unique AID+AuditDate not seen before)
            # A case is "new" if its CaseLifecycle was just created (phase1_upload_id == upload_id)
            from app.models import CaseLifecycle
            new_lifecycles = CaseLifecycle.query.filter_by(phase1_upload_id=upload_id).all()
            new_case_ids = {lc.revert_case_id for lc in new_lifecycles if lc.revert_case_id}

            if not new_case_ids:
                print("[Slack] No new unique cases in this upload — skipping notifications.")
                return

            new_cases = RevertCase.query.filter(RevertCase.id.in_(new_case_ids)).all()

            # Group new cases by auditor
            auditor_new_cases = defaultdict(list)
            for c in new_cases:
                auditor_new_cases[c.auditor_login].append(c)

            # Build org tree
            by_alias, children = _get_org_tree_for_slack()

            # ── 1. Notify auditors ────────────────────────────────────────
            notified_auditors = set()
            print(f"[Slack] Notifying {len(auditor_new_cases)} auditors about new cases...")

            for auditor_alias, aud_cases in auditor_new_cases.items():
                # Get ALL cases for this auditor (for status report)
                all_aud_cases = RevertCase.query.filter_by(
                    auditor_login=auditor_alias
                ).filter(
                    RevertCase.sla_status.in_(['pending', 'appealed', 'reappealed'])
                ).all()

                msg = _build_auditor_upload_message(
                    auditor_alias, aud_cases, all_aud_cases, dashboard_url
                )
                if not msg:
                    continue

                success = _dm_with_retry(client, auditor_alias, msg)
                if success:
                    notified_auditors.add(auditor_alias)
                    print(f"[Slack] ✅ Notified auditor: {auditor_alias} ({len(aud_cases)} new cases)")
                else:
                    print(f"[Slack] ❌ Failed to notify auditor: {auditor_alias}")
                time.sleep(0.5)

            # ── 2. Notify managers (hierarchical) ─────────────────────────
            # Collect all managers who have auditors in this upload
            managers_to_notify = set()
            for c in new_cases:
                if c.manager:
                    managers_to_notify.add(c.manager.lower())
                # Also notify their managers up the chain
                auditor_user = by_alias.get(c.auditor_login)
                if auditor_user and auditor_user.org_manager:
                    mgr = auditor_user.org_manager.lower()
                    while mgr:
                        managers_to_notify.add(mgr)
                        mgr_user = by_alias.get(mgr)
                        if mgr_user and mgr_user.org_manager:
                            mgr = mgr_user.org_manager.lower()
                        else:
                            break

            print(f"[Slack] Notifying {len(managers_to_notify)} managers...")

            for mgr_alias in managers_to_notify:
                mgr_user = by_alias.get(mgr_alias)
                if not mgr_user:
                    continue

                # Get all auditors under this manager
                all_auditors_under = _get_all_auditors_under(mgr_alias, children, by_alias)

                # New reverts count per direct report
                direct_reports = children.get(mgr_alias, [])
                direct_report_breakdown = {}
                for dr in direct_reports:
                    dr_user = by_alias.get(dr)
                    if dr_user and dr_user.job_level in (2, 3):
                        # Direct auditor
                        count = len(auditor_new_cases.get(dr, []))
                        if count > 0:
                            direct_report_breakdown[dr] = count
                    else:
                        # Sub-manager — count all auditors under them
                        sub_auditors = _get_all_auditors_under(dr, children, by_alias)
                        count = sum(len(auditor_new_cases.get(a, [])) for a in sub_auditors)
                        if count > 0:
                            direct_report_breakdown[dr] = count

                # Skip if no new reverts under this manager
                total_new_under = sum(len(auditor_new_cases.get(a, [])) for a in all_auditors_under)
                if total_new_under == 0:
                    continue

                # New cases by auditor (for total count)
                new_cases_by_auditor = {
                    a: len(auditor_new_cases[a])
                    for a in all_auditors_under
                    if a in auditor_new_cases
                }

                # Status report for all auditors under this manager
                status = _build_status_report(list(all_auditors_under), now)

                msg = _build_manager_upload_message(
                    mgr_alias, mgr_user,
                    new_cases_by_auditor,
                    direct_report_breakdown,
                    status,
                    dashboard_url
                )

                success = _dm_with_retry(client, mgr_alias, msg)
                if success:
                    print(f"[Slack] ✅ Notified manager: {mgr_alias} ({total_new_under} new reverts)")
                else:
                    print(f"[Slack] ❌ Failed to notify manager: {mgr_alias}")
                time.sleep(0.5)

            print(f"[Slack] Upload notifications done. {len(notified_auditors)}/{len(auditor_new_cases)} auditors notified.")

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()


# ── Manager decision → Auditor notification ───────────────────────────────────

def notify_auditor_of_manager_decision(case_id, action, remarks, app):
    """
    Send a Slack DM to the auditor when a manager approves/rejects/edits their appeal.
    Called from sla.py after a successful manager action.
    """
    def _run():
        with app.app_context():
            client = _get_slack_client()
            if not client:
                return

            dashboard_url = app.config.get('DASHBOARD_BASE_URL', 'http://127.0.0.1:5000')

            case = RevertCase.query.get(case_id)
            if not case:
                return

            auditor_alias = case.auditor_login
            address_id = case.address_id or case.tracking_id or str(case_id)
            is_reappeal = case.cycle_stage in ('reappeal_pending', 'reappeal_reviewed')
            phase_label = "Re-Appeal" if is_reappeal else "Appeal"

            if action == 'approve':
                status_emoji = "✅"
                status_text = f"{phase_label} *Approved*"
                detail = f"Your {phase_label.lower()} has been approved by your manager."
            elif action == 'approve_edit':
                status_emoji = "✏️"
                status_text = f"{phase_label} *Approved with Edits*"
                detail = f"Your {phase_label.lower()} has been approved by your manager with the following remarks:\n\n_{remarks}_"
            elif action == 'reject':
                status_emoji = "❌"
                status_text = f"{phase_label} *Rejected*"
                detail = f"Your {phase_label.lower()} has been rejected by your manager."
                if remarks:
                    detail += f"\n\nRejection reason: _{remarks}_"
            else:
                return

            msg = "\n".join([
                f"{status_emoji} Hi *{auditor_alias}*!",
                f"",
                f"*Case Update — {address_id}*",
                f"",
                f"{status_text}",
                f"",
                detail,
                f"",
                f"🔗 View your dashboard: {dashboard_url}",
            ])

            success = _dm_with_retry(client, auditor_alias, msg)
            if success:
                print(f"[Slack] ✅ Notified auditor {auditor_alias} of manager decision: {action}")
            else:
                print(f"[Slack] ❌ Failed to notify auditor {auditor_alias}")

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()


# ── SLA reminder messages (called from sla_scheduler.py) ─────────────────────

def build_auditor_reminder(alias, n, hours_left, dashboard_url):
    """Build 6h or 3h reminder DM for an auditor — number breakup only, with accountability notice."""
    if hours_left <= 3:
        emoji = "🚨"
        urgency = "URGENT — Only 3 Hours Left!"
    else:
        emoji = "⚠️"
        urgency = "6 Hours Remaining"

    return "\n".join([
        f"{emoji} *SLA Reminder — {urgency}*",
        f"",
        f"Hi *{alias}*, you have *{n} case{'s' if n != 1 else ''}* still pending review.",
        f"Please act before the SLA window closes!",
        f"",
        f"─" * 40,
        f"⚠️ *Reminder:* It is your responsibility to ensure your Appeals and Re-Appeals are reviewed and approved by your Manager within the 48-hour SLA window.",
        f"If the SLA is breached due to absence of Managerial approval, *you are solely responsible* for the breach.",
        f"Please follow up with your Manager proactively.",
        f"─" * 40,
        f"",
        f"🔗 {dashboard_url}",
    ])


def build_manager_reminder(alias, n, hours_left, dashboard_url):
    """Build 6h or 3h reminder DM for a manager."""
    if hours_left <= 3:
        emoji = "🚨"
        urgency = "URGENT — Only 3 Hours Left!"
    else:
        emoji = "⚠️"
        urgency = "6 Hours Remaining"

    return "\n".join([
        f"{emoji} *Manager SLA Reminder — {urgency}*",
        f"",
        f"Hi *{alias}*, *{n} case{'s' if n != 1 else ''}* under your span are still pending action.",
        f"Please ensure your auditors act before the SLA window closes!",
        f"",
        f"🔗 {dashboard_url}",
    ])
