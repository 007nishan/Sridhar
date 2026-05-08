"""
1-year data archiving job.

Runs daily to:
  1. Send 11-month (335-day) Slack warnings to skip managers for uploads
     approaching the 1-year deletion threshold.
  2. Delete all data associated with uploads older than 1 year (365 days),
     including CaseVersionHistory, AuditorManagerHistory, CaseLifecycle,
     RevertCase rows, and the Upload row itself.
"""

from datetime import datetime, timedelta

from app import db
from app.models import (
    AuditorManagerHistory,
    CaseLifecycle,
    CaseVersionHistory,
    RevertCase,
    Upload,
)
from app.logger import scheduler_logger
from app.slack_notify import _dm_with_retry, _get_slack_client

SKIP_MANAGER_ALIASES = ['shobhb', 'sowkatta', 'rchettri']
WARN_DAYS = 335   # ~11 months
DELETE_DAYS = 365  # 1 year


def run_archiving_check(app):
    """
    Daily archiving job: send 11-month warnings and delete 12-month-old data.

    Called by APScheduler every 24 hours. Wraps the entire body in
    try/except so failures are logged without crashing the scheduler.
    """
    start = datetime.utcnow()
    warned = 0
    deleted = 0
    try:
        with app.app_context():
            now = datetime.utcnow()
            warn_cutoff = now - timedelta(days=WARN_DAYS)
            delete_cutoff = now - timedelta(days=DELETE_DAYS)

            # ── 11-month warnings ─────────────────────────────────────────────
            uploads_to_warn = Upload.query.filter(
                Upload.uploaded_at <= warn_cutoff,
                Upload.uploaded_at > delete_cutoff,
                Upload.archive_warned_at == None  # noqa: E711
            ).all()

            if uploads_to_warn:
                client = _get_slack_client()
                for upload in uploads_to_warn:
                    msg = (
                        f"⚠️ *Archive Warning*\n\n"
                        f"Upload `{upload.filename}` (ID {upload.id}, "
                        f"uploaded {upload.uploaded_at.date()}) "
                        f"will be automatically deleted in ~30 days as part of "
                        f"the 1-year data retention policy.\n"
                        f"Row count: {upload.row_count}"
                    )
                    if client:
                        for alias in SKIP_MANAGER_ALIASES:
                            _dm_with_retry(client, alias, msg)
                    upload.archive_warned_at = now
                    warned += 1
                db.session.commit()

            # ── 12-month deletions ────────────────────────────────────────────
            uploads_to_delete = Upload.query.filter(
                Upload.uploaded_at <= delete_cutoff
            ).all()

            for upload in uploads_to_delete:
                upload_id = upload.id

                # Delete dependent rows in dependency order
                CaseVersionHistory.query.filter_by(upload_id=upload_id).delete(
                    synchronize_session=False
                )
                AuditorManagerHistory.query.filter_by(upload_id=upload_id).delete(
                    synchronize_session=False
                )
                # CaseLifecycle rows linked via phase1 or phase2 upload_id
                CaseLifecycle.query.filter(
                    (CaseLifecycle.phase1_upload_id == upload_id) |
                    (CaseLifecycle.phase2_upload_id == upload_id)
                ).delete(synchronize_session=False)
                # RevertCase rows for this upload
                RevertCase.query.filter_by(upload_id=upload_id).delete(
                    synchronize_session=False
                )
                # Finally delete the Upload row itself
                db.session.delete(upload)
                db.session.commit()

                scheduler_logger.info(
                    f'[run_archiving_check] Deleted upload id={upload_id} filename={upload.filename}'
                )
                deleted += 1

    except Exception as e:
        scheduler_logger.error(f'[run_archiving_check] Failed: {e}')
        db.session.rollback()
    finally:
        scheduler_logger.info(
            f'[run_archiving_check] start={start.isoformat()} end={datetime.utcnow().isoformat()} '
            f'warned={warned} deleted={deleted}'
        )
