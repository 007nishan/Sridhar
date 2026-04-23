import os
from dotenv import load_dotenv
load_dotenv()

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-prod')
    SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(
        os.path.abspath(os.path.dirname(__file__)), 'app.db'
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Slack OAuth
    SLACK_CLIENT_ID     = os.environ.get('SLACK_CLIENT_ID', '')
    SLACK_CLIENT_SECRET = os.environ.get('SLACK_CLIENT_SECRET', '')
    SLACK_REDIRECT_URI  = os.environ.get('SLACK_REDIRECT_URI', 'http://localhost:5000/auth/slack/callback')

    # Dev login bypass (local testing without Slack)
    ALLOW_DEV_LOGIN = os.environ.get('ALLOW_DEV_LOGIN', 'true').lower() == 'true'

    UPLOAD_FOLDER = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'uploads')
    ALLOWED_EXTENSIONS = {'xlsx', 'xls'}
