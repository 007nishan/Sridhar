"""
app/blueprints/bot_api.py

Bot-facing ingest endpoints. No @login_required — authenticated solely by
the X-Bot-Api-Secret header using constant-time comparison (hmac.compare_digest).

Routes (registered with url_prefix='/api/bot' in app/__init__.py):
    POST /ingest                  — ingest a Daily_Dump_File (local file path)
    POST /ingest-upload           — ingest a Daily_Dump_File (raw file bytes, for Power Automate)
    POST /ingest-final-judgement  — ingest a Final_Judgement_File
"""

import hmac
import json
import os
import tempfile

import openpyxl
from flask import Blueprint, current_app, jsonify, request

from app import db
from app.models import CaseLifecycle, Upload
from app.logger import app_logger

bp = Blueprint('bot_api', __name__)


# ── Task 7.1: Secret authentication helper ───────────────────────────────────

def _check_secret() -> bool:
    """
    Constant-time comparison of the X-Bot-Api-Secret request header against
    the configured BOT_API_SECRET.

    Returns False if either value is empty or they do not match.
    The secret value is never logged.
    """
    provided = request.headers.get('X-Bot-Api-Secret', '')
    configured = current_app.config.get('BOT_API_SECRET', '')

    if not provided or not configured:
        return False

    # hmac.compare_digest requires bytes when inputs may contain non-ASCII
    # characters; encoding to UTF-8 (with errors='replace') ensures we never
    # raise TypeError while still performing a constant-time comparison.
    return hmac.compare_digest(
        provided.encode('utf-8', errors='replace'),
        configured.encode('utf-8', errors='replace'),
    )


# ── Task 7.2: POST /ingest ────────────────────────────────────────────────────

@bp.route('/ingest', methods=['POST'])
def ingest():
    """
    Ingest a Daily_Dump_File.

    Authenticated by X-Bot-Api-Secret header only (no @login_required).
    Runs the full upload pipeline and returns row/auditor counts.
    """
    # Requirement 1.3 — reject if secret is missing or wrong
    if not _check_secret():
        return jsonify({'error': 'unauthorized'}), 401

    # Parse JSON body
    data = request.get_json(silent=True) or {}
    file_path = data.get('file_path', '').strip()

    # Requirement 1.7 — 422 if file does not exist
    if not file_path or not os.path.exists(file_path):
        return jsonify({'error': 'file not found', 'path': file_path}), 422

    try:
        # Requirement 2.1 — deactivate all existing uploads
        Upload.query.update({'is_active': False})

        filename = os.path.basename(file_path)

        # Create new Upload row.
        # uploaded_by uses 0 as a system-user sentinel; SQLite does not enforce
        # FK constraints by default so this is safe in the current stack.
        upload = Upload(
            filename=filename,
            uploaded_by=0,
            is_active=True,
        )
        db.session.add(upload)
        db.session.flush()  # populate upload.id before parsing

        # Import here to avoid circular imports at module load time
        from app.blueprints.upload import _stream_parse_and_insert

        result = _stream_parse_and_insert(file_path, upload.id, upload)
        row_count, auditor_count, date_range, columns_present, _dup, _missing, _closed = result

        # Requirement 1.6 — persist counts and commit
        upload.row_count = row_count
        upload.auditor_count = auditor_count
        upload.date_range = date_range
        upload.columns_present = json.dumps(sorted(columns_present))
        db.session.commit()

        app_logger.info(
            f'[bot_api/ingest] filename={filename} '
            f'row_count={row_count} auditor_count={auditor_count}'
        )

        # Requirement 1.5 — trigger Slack notifications (non-blocking)
        try:
            from app.slack_notify import send_upload_notifications
            send_upload_notifications(upload.id, current_app._get_current_object())
        except Exception as notify_exc:
            app_logger.warning(f'[bot_api/ingest] Slack notification error: {notify_exc}')

        # Requirement 1.6 — return success payload
        return jsonify({
            'row_count': row_count,
            'auditor_count': auditor_count,
            'upload_id': upload.id,
        }), 200

    except Exception as exc:
        db.session.rollback()
        # Requirement 1.8 — log and return 500; never expose internal details
        app_logger.exception(f'[bot_api/ingest] Unhandled exception: {exc}')
        return jsonify({'error': 'internal error'}), 500


# ── Task 7.3: POST /ingest-final-judgement ────────────────────────────────────

@bp.route('/ingest-final-judgement', methods=['POST'])
def ingest_final_judgement():
    """
    Ingest a Final_Judgement_File.

    Authenticated by X-Bot-Api-Secret header only (no @login_required).
    Upserts CaseLifecycle rows with final_judgement and is_closed=True.
    """
    # Requirement 8.3 — reject if secret is missing or wrong
    if not _check_secret():
        return jsonify({'error': 'unauthorized'}), 401

    # Parse JSON body
    data = request.get_json(silent=True) or {}
    file_path = data.get('file_path', '').strip()

    # Requirement 8.4 — 422 if file does not exist
    if not file_path or not os.path.exists(file_path):
        return jsonify({'error': 'file not found', 'path': file_path}), 422

    try:
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        ws = wb.active

        rows_iter = ws.iter_rows(values_only=True)

        # First row = headers
        raw_headers = next(rows_iter, None)
        if not raw_headers:
            wb.close()
            return jsonify({'processed_count': 0, 'skipped_count': 0}), 200

        headers = [
            str(h).strip().lower().replace(' ', '_') if h else ''
            for h in raw_headers
        ]

        processed_count = 0
        skipped_count = 0

        for raw_row in rows_iter:
            row_dict = dict(zip(headers, raw_row))

            def _get(key):
                v = row_dict.get(key)
                return str(v).strip() if v is not None and str(v).strip() else ''

            address_id = _get('address_id')
            audit_date = _get('audit_date')
            auditor_login = _get('auditor_login').lower()
            final_judgement = _get('final_judgement')

            # Requirement 8.5 — skip rows missing any of the four key fields
            if not address_id or not audit_date or not auditor_login or not final_judgement:
                skipped_count += 1
                continue

            # Normalise audit_date to YYYY-MM-DD (first 10 chars)
            audit_date = str(audit_date)[:10]

            # Requirement 8.6 — upsert CaseLifecycle by (address_id, audit_date, auditor_login)
            lc = CaseLifecycle.query.filter_by(
                address_id=address_id,
                audit_date=audit_date,
                auditor_login=auditor_login,
            ).first()

            if lc is None:
                lc = CaseLifecycle(
                    address_id=address_id,
                    audit_date=audit_date,
                    auditor_login=auditor_login,
                    current_phase='phase1',
                )
                db.session.add(lc)

            lc.final_judgement = final_judgement
            lc.is_closed = True
            processed_count += 1

        db.session.commit()
        wb.close()

        app_logger.info(
            f'[bot_api/ingest-final-judgement] '
            f'processed={processed_count} skipped={skipped_count}'
        )

        # Requirement 8.9 — return success payload
        return jsonify({
            'processed_count': processed_count,
            'skipped_count': skipped_count,
        }), 200

    except FileNotFoundError:
        return jsonify({'error': 'file not found', 'path': file_path}), 422

    except Exception as exc:
        db.session.rollback()
        app_logger.exception(f'[bot_api/ingest-final-judgement] Unhandled exception: {exc}')
        return jsonify({'error': 'internal error', 'detail': str(exc)}), 500


# ── Power Automate endpoint: POST /ingest-upload ──────────────────────────────

@bp.route('/ingest-upload', methods=['POST'])
def ingest_upload():
    """
    Ingest a Daily_Dump_File sent as raw file bytes (for Power Automate / SharePoint).

    Authenticated by X-Bot-Api-Secret header only (no @login_required).

    Power Automate sends the file content in the request body.
    Accepts either:
      - multipart/form-data with a field named 'file'
      - raw binary body (application/octet-stream) with X-Filename header

    Returns the same payload as /ingest: row_count, auditor_count, upload_id.
    """
    if not _check_secret():
        return jsonify({'error': 'unauthorized'}), 401

    # Determine filename and file bytes from the request
    file_bytes = None
    filename = None

    if request.files.get('file'):
        # multipart/form-data upload
        f = request.files['file']
        filename = f.filename or 'upload.xlsx'
        file_bytes = f.read()
    elif request.data:
        # Check if Power Automate sent JSON-wrapped binary
        # Power Automate wraps binary as: {"$content-type": "...", "$content": "<base64>"}
        content_type = request.content_type or ''
        if 'json' in content_type or request.data.startswith(b'{'):
            try:
                import base64
                body = request.get_json(silent=True, force=True) or {}
                if '$content' in body:
                    # Power Automate base64-encoded binary format
                    file_bytes = base64.b64decode(body['$content'])
                    filename = request.headers.get('X-Filename', 'upload.xlsx')
                else:
                    file_bytes = request.data
                    filename = request.headers.get('X-Filename', 'upload.xlsx')
            except Exception:
                file_bytes = request.data
                filename = request.headers.get('X-Filename', 'upload.xlsx')
        else:
            # Raw binary body
            file_bytes = request.data
            filename = request.headers.get('X-Filename', 'upload.xlsx')
    else:
        return jsonify({'error': 'no file content in request body'}), 422

    if not file_bytes:
        return jsonify({'error': 'empty file'}), 422

    # Write bytes to a temp file so the existing pipeline can read it
    tmp_path = None
    try:
        suffix = os.path.splitext(filename)[1] or '.xlsx'
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name

        # Deactivate all existing uploads
        Upload.query.update({'is_active': False})

        upload = Upload(
            filename=filename,
            uploaded_by=0,
            is_active=True,
        )
        db.session.add(upload)
        db.session.flush()

        from app.blueprints.upload import _stream_parse_and_insert

        result = _stream_parse_and_insert(tmp_path, upload.id, upload)
        row_count, auditor_count, date_range, columns_present, _dup, _missing, _closed = result

        upload.row_count = row_count
        upload.auditor_count = auditor_count
        upload.date_range = date_range
        upload.columns_present = json.dumps(sorted(columns_present))
        db.session.commit()

        app_logger.info(
            f'[bot_api/ingest-upload] filename={filename} '
            f'row_count={row_count} auditor_count={auditor_count}'
        )

        try:
            from app.slack_notify import send_upload_notifications
            send_upload_notifications(upload.id, current_app._get_current_object())
        except Exception as notify_exc:
            app_logger.warning(f'[bot_api/ingest-upload] Slack notification error: {notify_exc}')

        return jsonify({
            'row_count': row_count,
            'auditor_count': auditor_count,
            'upload_id': upload.id,
        }), 200

    except Exception as exc:
        db.session.rollback()
        app_logger.exception(f'[bot_api/ingest-upload] Unhandled exception: {exc}')
        return jsonify({'error': 'internal error'}), 500

    finally:
        # Always clean up the temp file
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
