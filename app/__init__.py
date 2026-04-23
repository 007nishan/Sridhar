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

    @app.template_filter('to_ist')
    def to_ist_filter(dt):
        if dt is None:
            return ''
        from datetime import timedelta
        return (dt + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d %H:%M')

    return app
