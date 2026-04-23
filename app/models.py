from datetime import datetime
from flask_login import UserMixin
from app import db, login


class User(UserMixin, db.Model):
    id              = db.Column(db.Integer, primary_key=True)
    # Slack alias / login ID — matches auditor_login in Excel
    username        = db.Column(db.String(64), unique=True, index=True, nullable=False)
    display_name    = db.Column(db.String(128), nullable=True)   # Slack real_name
    slack_user_id   = db.Column(db.String(32), unique=True, index=True, nullable=True)
    photo_url       = db.Column(db.String(255), nullable=True)
    # Roles: admin | manager | auditor | pending
    role            = db.Column(db.String(20), nullable=False, default='auditor')
    created_at      = db.Column(db.DateTime, default=datetime.utcnow)

    # Email verification for unknown aliases
    email           = db.Column(db.String(120), nullable=True)
    email_verified  = db.Column(db.Boolean, default=False)
    pending_approval= db.Column(db.Boolean, default=False)

    def __repr__(self):
        return f'<User {self.username}>'


@login.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


class Upload(db.Model):
    """Tracks every Excel file uploaded by a manager."""
    id           = db.Column(db.Integer, primary_key=True)
    filename     = db.Column(db.String(255), nullable=False)
    uploaded_by  = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    uploaded_at  = db.Column(db.DateTime, default=datetime.utcnow)
    row_count    = db.Column(db.Integer, default=0)
    auditor_count= db.Column(db.Integer, default=0)
    date_range   = db.Column(db.String(100), nullable=True)
    is_active    = db.Column(db.Boolean, default=True)   # latest active upload

    uploader = db.relationship('User', foreign_keys=[uploaded_by])

    def __repr__(self):
        return f'<Upload {self.filename}>'


class RevertCase(db.Model):
    """One row from the Excel Table Data sheet — only AUDITOR_INCORRECT / BOTH_INCORRECT rows."""
    id                  = db.Column(db.Integer, primary_key=True)
    upload_id           = db.Column(db.Integer, db.ForeignKey('upload.id'), nullable=False)

    # Identity
    auditor_login       = db.Column(db.String(64), index=True, nullable=False)
    manager             = db.Column(db.String(128), nullable=True)
    ops_acl             = db.Column(db.String(128), nullable=True)

    # Case identifiers
    address_id          = db.Column(db.String(64), nullable=True)
    tracking_id         = db.Column(db.String(64), nullable=True)
    audit_date          = db.Column(db.String(20), nullable=True)
    usecase             = db.Column(db.String(128), nullable=True)

    # Auditor coordinates
    auditor_dp_lat      = db.Column(db.String(40), nullable=True)
    auditor_dp_long     = db.Column(db.String(40), nullable=True)
    auditor_re_lat      = db.Column(db.String(40), nullable=True)
    auditor_re_long     = db.Column(db.String(40), nullable=True)

    # Judgement
    qc2_judgement       = db.Column(db.String(64), nullable=True)
    qc2_reason          = db.Column(db.String(255), nullable=True)
    qc2_sub_reason      = db.Column(db.String(255), nullable=True)
    qc2_remarks         = db.Column(db.Text, nullable=True)
    qc2_map_source      = db.Column(db.String(128), nullable=True)
    qc2_pod             = db.Column(db.String(255), nullable=True)
    auditresolution     = db.Column(db.String(64), nullable=True)

    # QC2 coordinates
    qc2_dp_lat          = db.Column(db.String(80), nullable=True)
    qc2_dp_long         = db.Column(db.String(80), nullable=True)
    qc2_re_lat          = db.Column(db.String(80), nullable=True)
    qc2_re_long         = db.Column(db.String(80), nullable=True)

    # Appeals
    auditor_appeal_judgement        = db.Column(db.String(20), nullable=True)
    qc2_appeal_judgement            = db.Column(db.String(20), nullable=True)
    auditor_reappeal_judgement      = db.Column(db.String(20), nullable=True)
    auditor_reappeal_final_judgement= db.Column(db.String(64), nullable=True)
    auditor_reappeal_call_remarks   = db.Column(db.Text, nullable=True)

    # Geofence
    aud_current_geofence    = db.Column(db.String(20), nullable=True)
    aud_updated_geofence    = db.Column(db.String(20), nullable=True)
    geofence_reduction_25m  = db.Column(db.String(10), nullable=True)
    geofence_creation_25m   = db.Column(db.String(10), nullable=True)
    suggestedgeocodepredp   = db.Column(db.String(80), nullable=True)
    suggestedgeocodepre     = db.Column(db.String(80), nullable=True)
    dhdecoded               = db.Column(db.String(255), nullable=True)

    # Extra
    criticality         = db.Column(db.String(20), nullable=True)
    week                = db.Column(db.String(10), nullable=True)

    upload = db.relationship('Upload', backref=db.backref('cases', lazy='dynamic'))

    def to_dict(self):
        return {c.name: getattr(self, c.name) for c in self.__table__.columns}

    def __repr__(self):
        return f'<RevertCase {self.auditor_login} {self.qc2_judgement}>'


class AccessLog(db.Model):
    """Security and access event log."""
    id         = db.Column(db.Integer, primary_key=True)
    timestamp  = db.Column(db.DateTime, default=datetime.utcnow)
    event      = db.Column(db.String(50), nullable=False)
    role       = db.Column(db.String(20), nullable=True)
    login      = db.Column(db.String(64), nullable=True)
    detail     = db.Column(db.String(500), nullable=True)
    status     = db.Column(db.String(20), nullable=True)  # ok | warn | blocked | info

    def __repr__(self):
        return f'<AccessLog {self.event} {self.login}>'
