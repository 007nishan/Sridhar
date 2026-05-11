import os
from dotenv import load_dotenv
load_dotenv()

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-prod')
    SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(
        os.path.abspath(os.path.dirname(__file__)), 'app.db'
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Support running behind a reverse proxy at a sub-path (e.g. /rdr/)
    # Only use APPLICATION_ROOT if explicitly set in environment
    APPLICATION_ROOT = os.environ.get('APPLICATION_ROOT', None) or '/'

    # Slack OAuth (for login)
    SLACK_CLIENT_ID     = os.environ.get('SLACK_CLIENT_ID', '')
    SLACK_CLIENT_SECRET = os.environ.get('SLACK_CLIENT_SECRET', '')
    SLACK_REDIRECT_URI  = os.environ.get('SLACK_REDIRECT_URI', 'http://localhost:5000/auth/slack/callback')

    # Slack Bot (for outbound DM notifications)
    # Set SLACK_BOT_TOKEN in your .env file — do NOT hardcode here
    SLACK_BOT_TOKEN     = os.environ.get('SLACK_BOT_TOKEN', '')
    DASHBOARD_BASE_URL  = os.environ.get('DASHBOARD_BASE_URL', 'http://127.0.0.1:5000')

    # Dev login bypass (local testing without Slack)
    ALLOW_DEV_LOGIN = os.environ.get('ALLOW_DEV_LOGIN', 'true').lower() == 'true'

    UPLOAD_FOLDER = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'uploads')
    ALLOWED_EXTENSIONS = {'xlsx', 'xls'}

    STORAGE_BACKEND = os.environ.get('STORAGE_BACKEND', 'local')

    # Bot API integration (for bot-triggered file ingestion)
    SLACK_CHANNEL_ID = os.environ.get('SLACK_CHANNEL_ID', 'C0B2FUB6AK0')
    BOT_API_SECRET   = os.environ.get('BOT_API_SECRET', '')
