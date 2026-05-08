"""
5-hour scheduled CSV export job.

Exports all finalized RevertCase rows (cycle_stage in FINALIZED_STAGES) to a
timestamped CSV file under the exports/ directory at the workspace root.
"""

import csv
import os
from datetime import datetime

from app.models import CaseLifecycle, RevertCase
from app.logger import scheduler_logger

EXPORT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'exports')

FINALIZED_STAGES = {'closed', 'sla_breached', 'reappeal_reviewed', 'appeal_reviewed'}

EXPORT_COLS = [
    'address_id', 'audit_date', 'auditor_login', 'manager', 'week', 'month',
    'qc2_judgement', 'qc2_reason', 'qc2_sub_reason', 'auditresolution', 'criticality',
    'cycle_stage', 'final_judgement', 'auditor_action_type', 'auditor_action_at',
    'auditor_submitted_remarks', 'manager_action_type', 'manager_action_at',
    'manager_review_remarks', 'manager_rejection_remarks', 'sla_deadline', 'upload_id',
]


def run_export_job(app):
    """
    Query all finalized RevertCase rows and write them to a CSV file.

    Called by APScheduler every 5 hours. Wraps the entire body in
    try/except so failures are logged without crashing the scheduler.
    """
    start = datetime.utcnow()
    try:
        with app.app_context():
            os.makedirs(EXPORT_DIR, exist_ok=True)

            # Query all finalized cases
            cases = RevertCase.query.filter(
                RevertCase.cycle_stage.in_(FINALIZED_STAGES)
            ).all()

            # Build lifecycle map keyed by (address_id, audit_date, auditor_login)
            # for the final_judgement column
            lc_map = {}
            if cases:
                lc_rows = CaseLifecycle.query.filter(
                    CaseLifecycle.address_id.in_(
                        {c.address_id for c in cases if c.address_id}
                    )
                ).all()
                for lc in lc_rows:
                    lc_map[(lc.address_id, lc.audit_date, lc.auditor_login)] = lc

            # Write CSV with UTC timestamp in filename
            fname = f'rdr_export_{start.strftime("%Y%m%d_%H%M%S")}.csv'
            fpath = os.path.join(EXPORT_DIR, fname)
            with open(fpath, 'w', newline='', encoding='utf-8') as f:
                w = csv.writer(f)
                w.writerow(EXPORT_COLS)
                for c in cases:
                    lc = lc_map.get((c.address_id, c.audit_date, c.auditor_login))
                    row = []
                    for col in EXPORT_COLS:
                        if col == 'final_judgement':
                            row.append(lc.final_judgement if lc else '')
                        else:
                            val = getattr(c, col, '') or ''
                            row.append(str(val) if val else '')
                    w.writerow(row)

            duration = (datetime.utcnow() - start).total_seconds()
            scheduler_logger.info(
                f'[run_export_job] file={fname} rows={len(cases)} duration={duration:.1f}s'
            )
    except Exception as e:
        scheduler_logger.error(f'[run_export_job] Failed: {e}')
    finally:
        scheduler_logger.info(
            f'[run_export_job] start={start.isoformat()} end={datetime.utcnow().isoformat()}'
        )
