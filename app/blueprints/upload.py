import os
import json
from datetime import datetime, timedelta
from flask import Blueprint, request, redirect, url_for, flash, render_template, current_app, session
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from app import db
from app.models import Upload, RevertCase, User, AuditorManagerHistory, ColumnConfig, CaseLifecycle, CaseVersionHistory
from app.logger import app_logger
from app.storage import get_storage
import openpyxl

bp = Blueprint('upload', __name__)

JUDGEMENTS = {
    'AUDITOR_INCORRECT', 'BOTH_INCORRECT', 'QC_INCORRECT', 
    'BOTH_CORRECT', 'NO_ERROR_FOUND', ''
}

# ── Task 4.1: Known columns and unknown column detection ─────────────────────
KNOWN_COLUMNS = frozenset({
    'auditor_login', 'manager', 'ops_acl', 'address_id', 'tracking_id',
    'audit_date', 'usecase', 'auditor_dp_lat', 'auditor_dp_long',
    'auditor_re_lat', 'auditor_re_long', 'qc2_judgement', 'qc2_reason',
    'qc2_sub_reason', 'qc2_remarks', 'qc2_map_source', 'qc2_pod',
    'auditresolution', 'qc2_dp_lat', 'qc2_dp_long', 'qc2_re_lat', 'qc2_re_long',
    'auditor_appeal_judgement', 'qc2_appeal_judgement',
    'auditor_reappeal_judgement', 'auditor_reappeal_final_judgement',
    'auditor_reappeal_call_remarks', 'aud_current_geofence', 'aud_updated_geofence',
    'geofence_reduction_25m', 'geofence_creation_25m',
    'suggestedgeocodepredp', 'suggestedgeocodepre', 'dhdecoded',
    'criticality', 'week',
    'critical_score', 'disagreement_type', 'qc1_audit_date', 'qc2_audit_date',
    'qc2_auditor_login', 'remarks', 'auditresolutionsource1p',
    'auditresolutionsource3p', 'auditresolutionsource3', 'auditor_appeal_date',
    'auditor_appeal_remarks', 'month', 'podcheck', 'qc1_podcheck', 'q_geofence',
    'deviation', 're_deviation', 'sacomment', 'level', 'source', 'zip_identifier',
    'post_source', 'type', 'scope', 'version', 'confidence', 'tolerance',
    'latitude', 'longitude', 'qc1_dhdecoded', 'pdldecoded', 'qc1_pdldecoded',
    'dhtype', 'qc1_dhtype', 'auditor_suggested_dp', 'auditor_suggested_re',
    'qc1_suggested_dp', 'qc1_suggested_re', 'qc2_queueid', 'a_appeal_timestamp',
    'qcincorrectreason', 'qcincorrectsubreason',
})


def _detect_unknown_cols(headers):
    return sorted(set(headers) - KNOWN_COLUMNS - {''})


# ── Task 4.2: Normalise audit date ───────────────────────────────────────────
def normalise_audit_date(v):
    if not v:
        return ''
    return str(v).strip()[:10]

def _seed_auditor_profiles(filepath):
    """
    Read sheet 1 (Auditor-Week) column C for auditor login IDs.
    Create User profiles for any new aliases found.
    Existing profiles are never overwritten.
    """
    try:
        wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
        # Sheet 1 is 'Auditor-Week'
        sheet_name = wb.sheetnames[0]
        ws = wb[sheet_name]
        seeded = 0
        for row in ws.iter_rows(min_col=3, max_col=3, values_only=True):
            val = row[0]
            if not val:
                continue
            alias = str(val).strip().lower()
            # Skip header rows, numeric zeros, and non-alias values
            if not alias or alias in ('0', 'auditor login id', 'all') \
                    or alias.startswith('select') or len(alias) < 3:
                continue
            existing = User.query.filter_by(username=alias).first()
            if not existing:
                db.session.add(User(
                    username=alias,
                    display_name=alias,
                    role='auditor'
                ))
                seeded += 1
        if seeded:
            db.session.commit()
        wb.close()
    except Exception:
        db.session.rollback()



CHUNK_SIZE = 500  # rows per DB commit batch

# Fields compared during upsert to detect changes
UPSERT_COMPARE_FIELDS = [
    'qc2_judgement', 'qc2_reason', 'qc2_sub_reason', 'qc2_remarks', 'qc2_map_source',
    'qc2_pod', 'auditresolution', 'qc2_dp_lat', 'qc2_dp_long', 'qc2_re_lat', 'qc2_re_long',
    'auditor_appeal_judgement', 'qc2_appeal_judgement', 'auditor_reappeal_judgement',
    'auditor_reappeal_final_judgement', 'auditor_reappeal_call_remarks',
    'aud_current_geofence', 'aud_updated_geofence', 'criticality', 'week',
    'critical_score', 'disagreement_type', 'remarks', 'manager',
]


def _detect_phase(row_dict, col):
    """Detect if a row is Phase 1 or Phase 2 based on appeal fields."""
    appeal_judgement = col(row_dict, 'auditor_appeal_judgement')
    reappeal_judgement = col(row_dict, 'auditor_reappeal_judgement')
    # Phase 2: has appeal data but blank re-appeal data
    if appeal_judgement and not reappeal_judgement:
        return 'phase2'
    return 'phase1'


def _allowed(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in current_app.config['ALLOWED_EXTENSIONS']


def _build_revert_case_kwargs(row_dict, col, upload_id, upload_obj, manager_val, auditor, audit_date, judgement):
    """Build the full kwargs dict for a RevertCase row."""
    return dict(
        upload_id=upload_id,
        auditor_login=auditor,
        manager=manager_val,
        ops_acl=col(row_dict, 'ops_acl'),
        address_id=col(row_dict, 'address_id'),
        tracking_id=col(row_dict, 'tracking_id'),
        audit_date=audit_date,
        usecase=col(row_dict, 'usecase'),
        auditor_dp_lat=col(row_dict, 'auditor_dp_lat'),
        auditor_dp_long=col(row_dict, 'auditor_dp_long'),
        auditor_re_lat=col(row_dict, 'auditor_re_lat'),
        auditor_re_long=col(row_dict, 'auditor_re_long'),
        qc2_judgement=judgement,
        qc2_reason=col(row_dict, 'qc2_reason'),
        qc2_sub_reason=col(row_dict, 'qc2_sub_reason'),
        qc2_remarks=col(row_dict, 'qc2_remarks'),
        qc2_map_source=col(row_dict, 'qc2_map_source'),
        qc2_pod=col(row_dict, 'qc2_pod'),
        auditresolution=col(row_dict, 'auditresolution'),
        qc2_dp_lat=col(row_dict, 'qc2_dp_lat'),
        qc2_dp_long=col(row_dict, 'qc2_dp_long'),
        qc2_re_lat=col(row_dict, 'qc2_re_lat'),
        qc2_re_long=col(row_dict, 'qc2_re_long'),
        auditor_appeal_judgement=col(row_dict, 'auditor_appeal_judgement').lower(),
        qc2_appeal_judgement=col(row_dict, 'qc2_appeal_judgement').lower(),
        auditor_reappeal_judgement=col(row_dict, 'auditor_reappeal_judgement').lower(),
        auditor_reappeal_final_judgement=col(row_dict, 'auditor_reappeal_final_judgement'),
        auditor_reappeal_call_remarks=col(row_dict, 'auditor_reappeal_call_remarks'),
        aud_current_geofence=col(row_dict, 'aud_current_geofence'),
        aud_updated_geofence=col(row_dict, 'aud_updated_geofence'),
        geofence_reduction_25m=col(row_dict, 'geofence_reduction_25m'),
        geofence_creation_25m=col(row_dict, 'geofence_creation_25m'),
        suggestedgeocodepredp=col(row_dict, 'suggestedgeocodepredp'),
        suggestedgeocodepre=col(row_dict, 'suggestedgeocodepre'),
        dhdecoded=col(row_dict, 'dhdecoded'),
        criticality=col(row_dict, 'criticality'),
        week=col(row_dict, 'week'),
        critical_score=col(row_dict, 'critical_score'),
        disagreement_type=col(row_dict, 'disagreement_type'),
        qc1_audit_date=normalise_audit_date(col(row_dict, 'qc1_audit_date')),
        qc2_audit_date=normalise_audit_date(col(row_dict, 'qc2_audit_date')),
        qc2_auditor_login=col(row_dict, 'qc2_auditor_login'),
        remarks=col(row_dict, 'remarks'),
        auditresolutionsource1p=col(row_dict, 'auditresolutionsource1p'),
        auditresolutionsource3p=col(row_dict, 'auditresolutionsource3p'),
        auditresolutionsource3=col(row_dict, 'auditresolutionsource3'),
        auditor_appeal_date=col(row_dict, 'auditor_appeal_date'),
        auditor_appeal_remarks=col(row_dict, 'auditor_appeal_remarks'),
        month=col(row_dict, 'month'),
        podcheck=col(row_dict, 'podcheck'),
        qc1_podcheck=col(row_dict, 'qc1_podcheck'),
        q_geofence=col(row_dict, 'q_geofence'),
        deviation=col(row_dict, 'deviation'),
        re_deviation=col(row_dict, 're_deviation'),
        sacomment=col(row_dict, 'sacomment'),
        level=col(row_dict, 'level'),
        source=col(row_dict, 'source'),
        zip_identifier=col(row_dict, 'zip_identifier'),
        post_source=col(row_dict, 'post_source'),
        type=col(row_dict, 'type'),
        scope=col(row_dict, 'scope'),
        version=col(row_dict, 'version'),
        confidence=col(row_dict, 'confidence'),
        tolerance=col(row_dict, 'tolerance'),
        latitude=col(row_dict, 'latitude'),
        longitude=col(row_dict, 'longitude'),
        qc1_dhdecoded=col(row_dict, 'qc1_dhdecoded'),
        pdldecoded=col(row_dict, 'pdldecoded'),
        qc1_pdldecoded=col(row_dict, 'qc1_pdldecoded'),
        dhtype=col(row_dict, 'dhtype'),
        qc1_dhtype=col(row_dict, 'qc1_dhtype'),
        auditor_suggested_dp=col(row_dict, 'auditor_suggested_dp'),
        auditor_suggested_re=col(row_dict, 'auditor_suggested_re'),
        qc1_suggested_dp=col(row_dict, 'qc1_suggested_dp'),
        qc1_suggested_re=col(row_dict, 'qc1_suggested_re'),
        qc2_queueid=col(row_dict, 'qc2_queueid'),
        a_appeal_timestamp=col(row_dict, 'a_appeal_timestamp'),
        qcincorrectreason=col(row_dict, 'qcincorrectreason'),
        qcincorrectsubreason=col(row_dict, 'qcincorrectsubreason'),
        sla_deadline=upload_obj.uploaded_at + timedelta(hours=48),
        sla_status='pending',
    )


def _upsert_lifecycle(upload_id, upload_obj, address_id, audit_date, auditor, row_phase, revert_case_id):
    """
    Upsert a CaseLifecycle row for the given case key.
    Returns 'closed' if the case is already closed (skip), else None.
    """
    lc = CaseLifecycle.query.filter_by(
        address_id=address_id,
        audit_date=audit_date,
        auditor_login=auditor
    ).first()

    sla_deadline = upload_obj.uploaded_at + timedelta(hours=48)

    if lc is None:
        # New lifecycle
        lc = CaseLifecycle(
            address_id=address_id,
            audit_date=audit_date,
            auditor_login=auditor,
            current_phase='phase1',
            phase1_upload_id=upload_id,
            phase1_sla_deadline=sla_deadline,
            revert_case_id=revert_case_id,
        )
        db.session.add(lc)
        return None

    if lc.is_closed:
        return 'closed'

    # Existing open lifecycle
    if lc.current_phase == 'phase1' and row_phase == 'phase2':
        # Promote to phase 2
        lc.current_phase = 'phase2'
        lc.phase2_upload_id = upload_id
        lc.phase2_sla_deadline = sla_deadline
        # Also reset the RevertCase deadline
        rc = RevertCase.query.get(revert_case_id)
        if rc:
            rc.sla_deadline = sla_deadline
            rc.sla_status = 'pending'

    # Always update the pointer to the latest RevertCase row
    lc.revert_case_id = revert_case_id
    return None


def _stream_parse_and_insert(filepath, upload_id, upload_obj, declared_upload_type=None):
    """
    Stream-parse the Excel file row by row using openpyxl read_only mode.
    Implements upsert logic: update existing rows, insert new ones.
    Returns (row_count, auditor_count, date_range, columns_present, duplicate_count,
             missing_key_rows, closed_case_count).

    Args:
        filepath: Path to the Excel file
        upload_id: ID of the Upload row
        upload_obj: The Upload object (needed for sla_deadline calculation)
        declared_upload_type: 'phase1' | 'phase2' | 'mix' | None
    """
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    ws = wb['Table Data'] if 'Table Data' in wb.sheetnames else wb[wb.sheetnames[0]]

    rows_iter = ws.iter_rows(values_only=True)

    # First row = headers
    raw_headers = next(rows_iter, None)
    if not raw_headers:
        wb.close()
        return 0, 0, None, set(), 0, [], 0

    headers = [str(h).strip().lower().replace(' ', '_') if h else '' for h in raw_headers]

    # Capture columns_present and detect unknown columns
    columns_present = set(h for h in headers if h)
    unknown_cols = _detect_unknown_cols(headers)
    try:
        session['pending_unknown_cols'] = unknown_cols
    except Exception:
        pass

    # Detect whether manager column is present
    has_manager_col = 'manager' in columns_present

    def col(row_dict, *keys):
        for k in keys:
            v = row_dict.get(k, '')
            if v is not None and str(v).strip():
                return str(v).strip()
        return ''

    # ── Phase mismatch detection: scan first 100 rows ────────────────────────
    phase1_count = 0
    phase2_count = 0
    preview_rows = []
    for raw_row in rows_iter:
        row_dict = dict(zip(headers, raw_row))
        judgement = col(row_dict, 'qc2_judgement').upper()
        if judgement not in JUDGEMENTS:
            continue
        auditor = col(row_dict, 'auditor_login').lower()
        if not auditor:
            continue
        detected = _detect_phase(row_dict, col)
        if detected == 'phase2':
            phase2_count += 1
        else:
            phase1_count += 1
        preview_rows.append(raw_row)
        if len(preview_rows) >= 100:
            break

    # Check mismatch if declared type is not 'mix'
    if declared_upload_type and declared_upload_type != 'mix' and (phase1_count + phase2_count) > 0:
        total_preview = phase1_count + phase2_count
        if declared_upload_type == 'phase1':
            mismatch_pct = phase2_count / total_preview * 100
        else:  # phase2
            mismatch_pct = phase1_count / total_preview * 100

        if mismatch_pct > 10:
            # Store mismatch info in session for confirmation page
            try:
                session['phase_mismatch'] = {
                    'declared': declared_upload_type,
                    'phase1_count': phase1_count,
                    'phase2_count': phase2_count,
                    'mismatch_pct': round(mismatch_pct, 1),
                    'upload_id': upload_id,
                }
            except Exception:
                pass
            wb.close()
            return None, None, None, columns_present, None, None, None  # signal mismatch

    # ── Re-open file for full parse (we consumed the iterator above) ─────────
    wb.close()
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    ws = wb['Table Data'] if 'Table Data' in wb.sheetnames else wb[wb.sheetnames[0]]
    rows_iter = ws.iter_rows(values_only=True)
    next(rows_iter, None)  # skip header row

    total_rows = 0
    auditors = set()
    dates = []
    duplicate_count = 0
    missing_key_rows = []
    closed_case_count = 0
    uploader_alias = current_user.username if current_user and current_user.is_authenticated else None

    commit_counter = 0

    for raw_row in rows_iter:
        row_dict = dict(zip(headers, raw_row))
        judgement = col(row_dict, 'qc2_judgement').upper()
        if judgement not in JUDGEMENTS:
            continue

        auditor = col(row_dict, 'auditor_login').lower()
        address_id = col(row_dict, 'address_id')
        raw_date = col(row_dict, 'audit_date')
        audit_date = normalise_audit_date(raw_date)

        # Track missing key rows
        if not auditor or not address_id or not audit_date:
            missing_key_rows.append({
                'auditor': auditor,
                'address_id': address_id,
                'audit_date': audit_date,
            })
            continue

        auditors.add(auditor)
        if audit_date:
            dates.append(audit_date)

        manager_val = col(row_dict, 'manager') if has_manager_col else 'sowkatta'
        row_phase = _detect_phase(row_dict, col)

        # ── Upsert RevertCase ────────────────────────────────────────────────
        existing = RevertCase.query.filter_by(
            address_id=address_id,
            audit_date=audit_date,
            auditor_login=auditor
        ).first()

        kwargs = _build_revert_case_kwargs(
            row_dict, col, upload_id, upload_obj,
            manager_val, auditor, audit_date, judgement
        )

        if existing is None:
            # Insert new row
            new_case = RevertCase(**kwargs)
            db.session.add(new_case)
            db.session.flush()  # get new_case.id
            revert_case_id = new_case.id
        else:
            # Compare fields for changes
            changed = {}
            for field in UPSERT_COMPARE_FIELDS:
                old_val = getattr(existing, field, None) or ''
                new_val = kwargs.get(field, '') or ''
                if str(old_val) != str(new_val):
                    changed[field] = {'old': old_val, 'new': new_val}

            if not changed:
                duplicate_count += 1
                revert_case_id = existing.id
                # Still upsert lifecycle pointer
                result = _upsert_lifecycle(upload_id, upload_obj, address_id, audit_date, auditor, row_phase, revert_case_id)
                if result == 'closed':
                    closed_case_count += 1
                commit_counter += 1
                if commit_counter >= CHUNK_SIZE:
                    db.session.commit()
                    commit_counter = 0
                continue

            # Update existing row
            for field, vals in changed.items():
                setattr(existing, field, vals['new'])

            # Reset SLA deadline for Phase 2 upserts (open cases only)
            lc_check = CaseLifecycle.query.filter_by(
                address_id=address_id,
                audit_date=audit_date,
                auditor_login=auditor
            ).first()
            if row_phase == 'phase2' and not (lc_check and lc_check.is_closed):
                existing.sla_deadline = upload_obj.uploaded_at + timedelta(hours=48)
                existing.sla_status = 'pending'

            existing.upload_id = upload_id
            revert_case_id = existing.id

            # Create version history snapshot
            history = CaseVersionHistory(
                revert_case_id=revert_case_id,
                upload_id=upload_id,
                changed_by=uploader_alias,
                changed_at=datetime.utcnow(),
                changed_fields=json.dumps(changed),
                change_type='upload_update',
            )
            db.session.add(history)

        # ── Upsert CaseLifecycle ─────────────────────────────────────────────
        result = _upsert_lifecycle(upload_id, upload_obj, address_id, audit_date, auditor, row_phase, revert_case_id)
        if result == 'closed':
            closed_case_count += 1

        total_rows += 1
        commit_counter += 1

        if commit_counter >= CHUNK_SIZE:
            db.session.commit()
            commit_counter = 0

    # Final commit
    if commit_counter > 0:
        db.session.commit()

    wb.close()

    dates.sort()
    date_range = None
    if dates:
        date_range = dates[0] if dates[0] == dates[-1] else f"{dates[0]} \u2192 {dates[-1]}"

    return total_rows, len(auditors), date_range, columns_present, duplicate_count, missing_key_rows, closed_case_count


def _update_auditor_manager_history(upload_id, upload_date):
    """Task 4.9: Update AuditorManagerHistory for each distinct auditor-manager pair in the upload."""
    try:
        pairs = db.session.query(
            RevertCase.auditor_login, RevertCase.manager
        ).filter_by(upload_id=upload_id).distinct().all()

        for auditor_login, manager_login in pairs:
            if not auditor_login or not manager_login:
                continue
            latest = AuditorManagerHistory.query.filter_by(
                auditor_login=auditor_login
            ).order_by(AuditorManagerHistory.effective_date.desc()).first()

            if latest is None or latest.manager_login != manager_login:
                try:
                    entry = AuditorManagerHistory(
                        auditor_login=auditor_login,
                        manager_login=manager_login,
                        effective_date=upload_date,
                        upload_id=upload_id
                    )
                    db.session.add(entry)
                    db.session.flush()
                except Exception:
                    db.session.rollback()
        db.session.commit()
    except Exception:
        db.session.rollback()


@bp.route('/', methods=['GET', 'POST'])
@login_required
def index():
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        flash('Only managers can upload data.', 'error')
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        f = request.files.get('file')
        if not f or not f.filename:
            flash('No file selected.', 'error')
            return redirect(request.url)
        if not _allowed(f.filename):
            flash('Only .xlsx / .xls files allowed.', 'error')
            return redirect(request.url)

        upload_type = request.form.get('upload_type', '').strip() or None
        if not upload_type:
            flash('Please select a file type (Phase 1, Phase 2, or Mix).', 'error')
            return redirect(request.url)

        filename = secure_filename(f.filename)
        filepath = get_storage().save(filename, f)

        # Deactivate previous uploads first
        Upload.query.update({'is_active': False})

        upload = Upload(
            filename=filename,
            uploaded_by=current_user.id,
            is_active=True,
            upload_type=upload_type,
        )
        db.session.add(upload)
        db.session.flush()  # get upload.id before inserting cases

        try:
            result = _stream_parse_and_insert(filepath, upload.id, upload, declared_upload_type=upload_type)
        except Exception as e:
            db.session.rollback()
            try:
                get_storage().delete(filename)
            except Exception:
                pass
            flash(f'Error parsing file: {str(e)}', 'error')
            return redirect(request.url)

        row_count, auditor_count, date_range, columns_present, duplicate_count, missing_key_rows, closed_case_count = result

        # Phase mismatch detected — redirect to confirmation page
        if row_count is None:
            db.session.commit()  # save the upload row so confirm page can reference it
            return redirect(url_for('upload.confirm_phase'))

        if row_count == 0:
            db.session.rollback()
            try:
                get_storage().delete(filename)
            except Exception:
                pass
            flash('No AUDITOR_INCORRECT or BOTH_INCORRECT rows found in the file.', 'error')
            return redirect(request.url)

        upload.row_count = row_count
        upload.auditor_count = auditor_count
        upload.date_range = date_range
        upload.columns_present = json.dumps(sorted(columns_present))
        db.session.commit()

        _update_auditor_manager_history(upload.id, upload.uploaded_at.strftime('%Y-%m-%d'))
        _seed_auditor_profiles(filepath)

        app_logger.info(f'[upload] filename={filename} row_count={row_count} auditor_count={auditor_count} duplicate_count={duplicate_count}')

        # ── Slack notifications ───────────────────────────────────────────
        try:
            from app.slack_notify import send_upload_notifications
            send_upload_notifications(upload.id, current_app._get_current_object())
        except Exception as e:
            current_app.logger.warning(f"Slack notification error: {e}")

        # Build flash message with warnings
        msg_parts = [f'Uploaded {row_count} revert cases across {auditor_count} auditors.']
        if duplicate_count:
            msg_parts.append(f'{duplicate_count} duplicate row(s) skipped (no changes).')
        if missing_key_rows:
            msg_parts.append(f'{len(missing_key_rows)} row(s) skipped due to missing address_id/audit_date/auditor.')
        if closed_case_count:
            msg_parts.append(f'{closed_case_count} row(s) skipped — case already closed.')
        flash(' '.join(msg_parts), 'success')

        # Task 5.1: check for unknown columns that need configuration
        pending = session.get('pending_unknown_cols', [])
        if pending:
            already_decided = {
                cc.column_name for cc in ColumnConfig.query.filter(
                    ColumnConfig.column_name.in_(pending)
                ).all()
            }
            remaining = [c for c in pending if c not in already_decided]
            if remaining:
                session['pending_upload_id'] = upload.id
                return redirect(url_for('upload.column_config'))

        return redirect(url_for('dashboard.index'))

    uploads = Upload.query.order_by(Upload.uploaded_at.desc()).limit(10).all()
    return render_template('upload/index.html', uploads=uploads)


@bp.route('/confirm-phase', methods=['GET', 'POST'])
@login_required
def confirm_phase():
    """Show phase mismatch confirmation page and handle proceed/abort."""
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return redirect(url_for('dashboard.index'))

    mismatch = session.get('phase_mismatch')
    if not mismatch:
        return redirect(url_for('upload.index'))

    if request.method == 'POST':
        action = request.form.get('action', '')
        upload_id = mismatch.get('upload_id')

        if action == 'abort':
            # Roll back the upload
            if upload_id:
                upload = Upload.query.get(upload_id)
                if upload:
                    try:
                        RevertCase.query.filter_by(upload_id=upload_id).delete()
                        db.session.delete(upload)
                        db.session.commit()
                    except Exception:
                        db.session.rollback()
            session.pop('phase_mismatch', None)
            flash('Upload aborted. Please re-check your file and try again.', 'warning')
            return redirect(url_for('upload.index'))

        elif action == 'proceed':
            # Continue with auto-detection — re-run parse with upload_type='mix'
            upload = Upload.query.get(upload_id) if upload_id else None
            if not upload:
                session.pop('phase_mismatch', None)
                flash('Upload session expired. Please try again.', 'error')
                return redirect(url_for('upload.index'))

            filepath = get_storage().get_path(upload.filename)
            upload.upload_type = 'mix'

            try:
                result = _stream_parse_and_insert(filepath, upload.id, upload, declared_upload_type='mix')
            except Exception as e:
                db.session.rollback()
                session.pop('phase_mismatch', None)
                flash(f'Error parsing file: {str(e)}', 'error')
                return redirect(url_for('upload.index'))

            row_count, auditor_count, date_range, columns_present, duplicate_count, missing_key_rows, closed_case_count = result

            if not row_count:
                db.session.rollback()
                session.pop('phase_mismatch', None)
                flash('No valid rows found in the file.', 'error')
                return redirect(url_for('upload.index'))

            upload.row_count = row_count
            upload.auditor_count = auditor_count
            upload.date_range = date_range
            upload.columns_present = json.dumps(sorted(columns_present))
            db.session.commit()

            _update_auditor_manager_history(upload.id, upload.uploaded_at.strftime('%Y-%m-%d'))
            _seed_auditor_profiles(filepath)

            session.pop('phase_mismatch', None)

            msg_parts = [f'Uploaded {row_count} revert cases across {auditor_count} auditors (auto-detected phases).']
            if duplicate_count:
                msg_parts.append(f'{duplicate_count} duplicate(s) skipped.')
            if closed_case_count:
                msg_parts.append(f'{closed_case_count} closed case(s) skipped.')
            flash(' '.join(msg_parts), 'success')
            return redirect(url_for('dashboard.index'))

    return render_template('upload/confirm_phase.html', mismatch=mismatch)


@bp.route('/history')
@login_required
def history():
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return redirect(url_for('dashboard.index'))
    uploads = Upload.query.order_by(Upload.uploaded_at.desc()).all()
    return render_template('upload/history.html', uploads=uploads)


@bp.route('/activate/<int:upload_id>', methods=['POST'])
@login_required
def activate(upload_id):
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return redirect(url_for('dashboard.index'))
    Upload.query.update({'is_active': False})
    u = Upload.query.get_or_404(upload_id)
    u.is_active = True
    db.session.commit()
    flash(f'Activated upload: {u.filename}', 'success')
    return redirect(url_for('upload.history'))


# ── Task 5.2: GET /upload/column-config ─────────────────────────────────────
@bp.route('/column-config', methods=['GET'])
@login_required
def column_config():
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return redirect(url_for('dashboard.index'))

    pending = session.get('pending_unknown_cols', [])
    if not pending:
        return redirect(url_for('dashboard.index'))

    # Filter out columns already decided
    already_decided = {
        cc.column_name for cc in ColumnConfig.query.filter(
            ColumnConfig.column_name.in_(pending)
        ).all()
    }
    unknown_cols = [c for c in pending if c not in already_decided]

    if not unknown_cols:
        session.pop('pending_unknown_cols', None)
        session.pop('pending_upload_id', None)
        return redirect(url_for('dashboard.index'))

    return render_template('upload/column_config.html', unknown_cols=unknown_cols)


# ── Task 5.3: POST /upload/column-config ────────────────────────────────────
@bp.route('/column-config', methods=['POST'])
@login_required
def column_config_save():
    if current_user.role not in ('admin', 'manager', 'skip_manager'):
        return redirect(url_for('dashboard.index'))

    pending = session.get('pending_unknown_cols', [])
    already_decided = {
        cc.column_name for cc in ColumnConfig.query.filter(
            ColumnConfig.column_name.in_(pending)
        ).all()
    } if pending else set()

    for col_name in pending:
        if col_name in already_decided:
            continue
        decision = request.form.get(col_name, 'no')
        show = (decision == 'yes')
        entry = ColumnConfig(
            column_name=col_name,
            show_in_auditor_dashboard=show,
            decided_by=current_user.id,
            decided_at=datetime.utcnow()
        )
        db.session.add(entry)

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()

    session.pop('pending_unknown_cols', None)
    session.pop('pending_upload_id', None)

    flash('Column configuration saved.', 'success')
    return redirect(url_for('dashboard.index'))
