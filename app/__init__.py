from flask import Flask, g
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_migrate import Migrate
from config import Config
from app.logger import scheduler_logger
from datetime import datetime
import logging
import os
import uuid

db = SQLAlchemy()
migrate = Migrate()
login = LoginManager()
login.login_view = 'auth.login'


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Support running behind a reverse proxy at a sub-path (e.g. /rdr/)
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    if not app.config.get('BOT_API_SECRET'):
        logging.getLogger(__name__).warning(
            '[config] BOT_API_SECRET is not set — bot API endpoints will reject all requests'
        )

    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    login.init_app(app)

    # Check if we should mount under a sub-path (e.g., /rdr/)
    url_prefix = app.config.get('APPLICATION_ROOT')
    if url_prefix and url_prefix != '/':
        url_prefix = url_prefix.rstrip('/')
    else:
        url_prefix = None  # Root path, no prefix needed

    from app.blueprints.auth import bp as auth_bp
    app.register_blueprint(auth_bp, url_prefix=f'{url_prefix}/auth' if url_prefix else '/auth')

    from app.blueprints.dashboard import bp as dash_bp
    app.register_blueprint(dash_bp, url_prefix=url_prefix)

    from app.blueprints.upload import bp as upload_bp
    app.register_blueprint(upload_bp, url_prefix=f'{url_prefix}/upload' if url_prefix else '/upload')

    from app.blueprints.sla import bp as sla_bp
    app.register_blueprint(sla_bp, url_prefix=f'{url_prefix}/sla' if url_prefix else '/sla')

    from app.blueprints.admin import bp as admin_bp
    app.register_blueprint(admin_bp, url_prefix=f'{url_prefix}/admin' if url_prefix else '/admin')

    from app.blueprints.bot_api import bp as bot_api_bp
    app.register_blueprint(bot_api_bp, url_prefix=f'{url_prefix}/api/bot' if url_prefix else '/api/bot')

    from app.blueprints.architecture import bp as arch_bp
    app.register_blueprint(arch_bp, url_prefix=f'{url_prefix}/architecture' if url_prefix else '/architecture')

    @app.before_request
    def _set_trace_id():
        g.trace_id = str(uuid.uuid4())[:8]

    @app.template_filter('to_ist')
    def to_ist_filter(dt):
        if dt is None:
            return ''
        from datetime import timedelta
        return (dt + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d %H:%M')

    @app.template_filter('utc_ms')
    def utc_ms_filter(dt):
        """Convert a naive UTC datetime stored in DB to Unix milliseconds."""
        if dt is None:
            return 0
        import calendar
        return int(calendar.timegm(dt.timetuple()) * 1000)

    # Expose Python builtins needed in templates
    app.jinja_env.globals['getattr'] = getattr

    # Start APScheduler for SLA reminders and digest (Requirement 8.1, 9.1, 10.1)
    _start_scheduler(app)

    return app


def _start_scheduler(app):
    """
    Start APScheduler background jobs for SLA reminders and digest.
    Jobs run in background threads with app context.
    """
    from apscheduler.schedulers.background import BackgroundScheduler
    from app.sla_scheduler import run_auditor_reminders, run_manager_reminders, run_manager_digest, run_remarks_excel_poster
    from app.export_job import run_export_job
    from app.archiving_job import run_archiving_check

    scheduler = BackgroundScheduler()

    # Auditor SLA reminders (every 30 minutes)
    scheduler.add_job(
        lambda: run_auditor_reminders(app),
        'interval',
        minutes=30,
        id='auditor_sla_reminders',
        replace_existing=True
    )

    # Manager SLA reminders (every 30 minutes)
    scheduler.add_job(
        lambda: run_manager_reminders(app),
        'interval',
        minutes=30,
        id='manager_sla_reminders',
        replace_existing=True
    )

    # Manager appeal digest (every 6 hours)
    scheduler.add_job(
        lambda: run_manager_digest(app),
        'interval',
        hours=6,
        id='manager_digest',
        replace_existing=True
    )

    # SLA breach auto-close (every 15 minutes)
    scheduler.add_job(
        lambda: _run_breach_check(app),
        'interval',
        minutes=15,
        id='sla_breach_check',
        replace_existing=True
    )

    # Auditor Remarks Excel poster (every 15 minutes) — Requirement 12.1
    scheduler.add_job(
        lambda: run_remarks_excel_poster(app),
        'interval',
        minutes=15,
        id='remarks_excel_poster',
        replace_existing=True
    )

    # CSV export of finalized cases (every 5 hours)
    scheduler.add_job(
        lambda: run_export_job(app), 'interval', hours=5,
        id='export_job', replace_existing=True
    )

    # 1-year data archiving: warnings at 11 months, deletions at 12 months (every 24 hours)
    scheduler.add_job(
        lambda: run_archiving_check(app), 'interval', hours=24,
        id='archiving_check', replace_existing=True
    )

    scheduler.start()
    print("[APScheduler] Started SLA reminder, digest, and breach-check jobs.")


def _run_breach_check(app):
    start = datetime.utcnow()
    try:
        with app.app_context():
            try:
                from app.models import Holiday
                from app.blueprints.sla import _process_sla_breaches
                holiday_dates = {h.date for h in Holiday.query.all()}
                count = _process_sla_breaches(holiday_dates=holiday_dates)
                if count:
                    scheduler_logger.info(f'[_run_breach_check] Auto-closed {count} breached cases.')
            except Exception as e:
                scheduler_logger.error(f'[_run_breach_check] Error: {e}')
    except Exception as e:
        scheduler_logger.error(f'[_run_breach_check] Outer error: {e}')
    finally:
        scheduler_logger.info(f'[_run_breach_check] start={start.isoformat()} end={datetime.utcnow().isoformat()}')
