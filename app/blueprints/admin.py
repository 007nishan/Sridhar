import re
from flask import Blueprint, render_template, request, redirect, url_for, abort
from flask_login import login_required, current_user
from app import db
from app.models import Holiday

bp = Blueprint('admin', __name__)

_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


@bp.route('/holidays', methods=['GET'])
@login_required
def holidays():
    if current_user.role != 'skip_manager':
        abort(403)
    all_holidays = Holiday.query.order_by(Holiday.date.asc()).all()
    return render_template('admin/holidays.html', holidays=all_holidays)


@bp.route('/holidays', methods=['POST'])
@login_required
def add_holiday():
    if current_user.role != 'skip_manager':
        abort(403)
    date_str = (request.form.get('date') or '').strip()
    description = (request.form.get('description') or '').strip() or None

    if not date_str or not _DATE_RE.match(date_str):
        # Invalid date — redirect back without inserting
        return redirect(url_for('admin.holidays'))

    # Upsert: skip if date already exists
    existing = Holiday.query.filter_by(date=date_str).first()
    if not existing:
        holiday = Holiday(
            date=date_str,
            description=description,
            created_by=current_user.id,
        )
        db.session.add(holiday)
        db.session.commit()

    return redirect(url_for('admin.holidays'))


@bp.route('/holidays/delete/<int:id>', methods=['POST'])
@login_required
def delete_holiday(id):
    if current_user.role != 'skip_manager':
        abort(403)
    holiday = Holiday.query.get_or_404(id)
    db.session.delete(holiday)
    db.session.commit()
    return redirect(url_for('admin.holidays'))
