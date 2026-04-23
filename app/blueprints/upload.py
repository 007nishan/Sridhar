import os
from flask import Blueprint, request, redirect, url_for, flash, render_template, current_app
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from app import db
from app.models import Upload, RevertCase, User
import openpyxl

bp = Blueprint('upload', __name__)

JUDGEMENTS = {
    'AUDITOR_INCORRECT', 'BOTH_INCORRECT', 'QC_INCORRECT', 
    'BOTH_CORRECT', 'NO_ERROR_FOUND', ''
}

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


def _allowed(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in current_app.config['ALLOWED_EXTENSIONS']


def _stream_parse_and_insert(filepath, upload_id):
    """
    Stream-parse the Excel file row by row using openpyxl read_only mode.
    Inserts in chunks of CHUNK_SIZE to keep memory flat for any file size.
    Returns (row_count, auditor_count, date_range).
    """
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    ws = wb['Table Data'] if 'Table Data' in wb.sheetnames else wb[wb.sheetnames[0]]

    rows_iter = ws.iter_rows(values_only=True)

    # First row = headers
    raw_headers = next(rows_iter, None)
    if not raw_headers:
        wb.close()
        return 0, 0, None

    headers = [str(h).strip().lower().replace(' ', '_') if h else '' for h in raw_headers]

    def col(row_dict, *keys):
        for k in keys:
            v = row_dict.get(k, '')
            if v is not None and str(v).strip():
                return str(v).strip()
        return ''

    total_rows = 0
    auditors = set()
    dates = []
    chunk = []

    for raw_row in rows_iter:
        row_dict = dict(zip(headers, raw_row))
        judgement = col(row_dict, 'qc2_judgement').upper()
        if judgement not in JUDGEMENTS:
            continue

        auditor = col(row_dict, 'auditor_login').lower()
        if not auditor:
            continue

        auditors.add(auditor)
        audit_date = col(row_dict, 'audit_date')
        if audit_date:
            dates.append(audit_date)

        chunk.append(RevertCase(
            upload_id=upload_id,
            auditor_login=auditor,
            manager=col(row_dict, 'manager'),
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
        ))
        total_rows += 1

        if len(chunk) >= CHUNK_SIZE:
            db.session.bulk_save_objects(chunk)
            db.session.commit()
            chunk.clear()

    # Final partial chunk
    if chunk:
        db.session.bulk_save_objects(chunk)
        db.session.commit()

    wb.close()

    dates.sort()
    date_range = None
    if dates:
        date_range = dates[0] if dates[0] == dates[-1] else f"{dates[0]} → {dates[-1]}"

    return total_rows, len(auditors), date_range


@bp.route('/', methods=['GET', 'POST'])
@login_required
def index():
    if current_user.role not in ('admin', 'manager'):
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

        filename = secure_filename(f.filename)
        filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
        f.save(filepath)

        # Deactivate previous uploads first
        Upload.query.update({'is_active': False})

        upload = Upload(
            filename=filename,
            uploaded_by=current_user.id,
            is_active=True
        )
        db.session.add(upload)
        db.session.flush()  # get upload.id before inserting cases

        try:
            row_count, auditor_count, date_range = _stream_parse_and_insert(filepath, upload.id)
        except Exception as e:
            db.session.rollback()
            # Clean up the saved file
            try:
                os.remove(filepath)
            except Exception:
                pass
            flash(f'Error parsing file: {str(e)}', 'error')
            return redirect(request.url)

        if row_count == 0:
            db.session.rollback()
            try:
                os.remove(filepath)
            except Exception:
                pass
            flash('No AUDITOR_INCORRECT or BOTH_INCORRECT rows found in the file.', 'error')
            return redirect(request.url)

        upload.row_count = row_count
        upload.auditor_count = auditor_count
        upload.date_range = date_range
        db.session.commit()

        # Auto-seed auditor profiles from sheet 1 (Auditor-Week)
        _seed_auditor_profiles(filepath)

        flash(f'Uploaded {row_count} revert cases across {auditor_count} auditors.', 'success')
        return redirect(url_for('dashboard.index'))

    uploads = Upload.query.order_by(Upload.uploaded_at.desc()).limit(10).all()
    return render_template('upload/index.html', uploads=uploads)


@bp.route('/history')
@login_required
def history():
    if current_user.role not in ('admin', 'manager'):
        return redirect(url_for('dashboard.index'))
    uploads = Upload.query.order_by(Upload.uploaded_at.desc()).all()
    return render_template('upload/history.html', uploads=uploads)


@bp.route('/activate/<int:upload_id>', methods=['POST'])
@login_required
def activate(upload_id):
    if current_user.role not in ('admin', 'manager'):
        return redirect(url_for('dashboard.index'))
    Upload.query.update({'is_active': False})
    u = Upload.query.get_or_404(upload_id)
    u.is_active = True
    db.session.commit()
    flash(f'Activated upload: {u.filename}', 'success')
    return redirect(url_for('upload.history'))
