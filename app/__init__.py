from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_migrate import Migrate
from config import Config
import os

db = SQLAlchemy()
migrate = Migrate()
login = LoginManager()
login.login_view = 'auth.login'


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    login.init_app(app)

    from app.blueprints.auth import bp as auth_bp
    app.register_blueprint(auth_bp, url_prefix='/auth')

    from app.blueprints.dashboard import bp as dash_bp
    app.register_blueprint(dash_bp)

    from app.blueprints.upload import bp as upload_bp
    app.register_blueprint(upload_bp, url_prefix='/upload')

    from app.blueprints.sla import bp as sla_bp
    app.register_blueprint(sla_bp, url_prefix='/sla')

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
    from app.sla_scheduler import run_auditor_reminders, run_manager_reminders, run_manager_digest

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

    scheduler.start()
    print("[APScheduler] Started SLA reminder, digest, and breach-check jobs.")


def _run_breach_check(app):
    with app.app_context():
        try:
            from app.blueprints.sla import _process_sla_breaches
            count = _process_sla_breaches()
            if count:
                print(f"[SLA Breach] Auto-closed {count} breached cases.")
        except Exception as e:
            print(f"[SLA Breach] Error: {e}")
