from datetime import datetime
from flask_login import UserMixin
from app import db, login


class User(UserMixin, db.Model):
    id              = db.Column(db.Integer, primary_key=True)
    username        = db.Column(db.String(64), unique=True, index=True, nullable=False)
    display_name    = db.Column(db.String(128), nullable=True)
    slack_user_id   = db.Column(db.String(32), unique=True, index=True, nullable=True)
    photo_url       = db.Column(db.String(255), nullable=True)
    # Roles: admin | skip_manager | manager | auditor | pending
    role            = db.Column(db.String(20), nullable=False, default='auditor')
    # Org hierarchy fields
    job_level       = db.Column(db.Integer, nullable=True)   # 2, 3, 4, 5, 6
    org_manager     = db.Column(db.String(64), nullable=True) # direct manager alias
    job_title       = db.Column(db.String(128), nullable=True)
    location        = db.Column(db.String(128), nullable=True)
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
    columns_present = db.Column(db.Text, nullable=True)  # JSON-serialised list of column names
    upload_type  = db.Column(db.String(20), nullable=True)  # phase1 | phase2 | mix

    archive_warned_at = db.Column(db.DateTime, nullable=True)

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

    # Extended columns (Requirement 6.1)
    critical_score              = db.Column(db.String(40), nullable=True)
    disagreement_type           = db.Column(db.String(128), nullable=True)
    qc1_audit_date              = db.Column(db.String(20), nullable=True)
    qc2_audit_date              = db.Column(db.String(20), nullable=True)
    qc2_auditor_login           = db.Column(db.String(64), nullable=True)
    remarks                     = db.Column(db.Text, nullable=True)
    auditresolutionsource1p     = db.Column(db.String(128), nullable=True)
    auditresolutionsource3p     = db.Column(db.String(128), nullable=True)
    auditresolutionsource3      = db.Column(db.String(128), nullable=True)
    auditor_appeal_date         = db.Column(db.String(20), nullable=True)
    auditor_appeal_remarks      = db.Column(db.Text, nullable=True)
    month                       = db.Column(db.String(10), nullable=True)
    podcheck                    = db.Column(db.String(20), nullable=True)
    qc1_podcheck                = db.Column(db.String(20), nullable=True)
    q_geofence                  = db.Column(db.String(20), nullable=True)
    deviation                   = db.Column(db.String(40), nullable=True)
    re_deviation                = db.Column(db.String(40), nullable=True)
    sacomment                   = db.Column(db.Text, nullable=True)
    level                       = db.Column(db.String(40), nullable=True)
    source                      = db.Column(db.String(128), nullable=True)
    zip_identifier              = db.Column(db.String(40), nullable=True)
    post_source                 = db.Column(db.String(128), nullable=True)
    type                        = db.Column(db.String(64), nullable=True)
    scope                       = db.Column(db.String(64), nullable=True)
    version                     = db.Column(db.String(40), nullable=True)
    confidence                  = db.Column(db.String(40), nullable=True)
    tolerance                   = db.Column(db.String(40), nullable=True)
    latitude                    = db.Column(db.String(40), nullable=True)
    longitude                   = db.Column(db.String(40), nullable=True)
    qc1_dhdecoded               = db.Column(db.String(255), nullable=True)
    pdldecoded                  = db.Column(db.String(255), nullable=True)
    qc1_pdldecoded              = db.Column(db.String(255), nullable=True)
    dhtype                      = db.Column(db.String(64), nullable=True)
    qc1_dhtype                  = db.Column(db.String(64), nullable=True)
    auditor_suggested_dp        = db.Column(db.String(80), nullable=True)
    auditor_suggested_re        = db.Column(db.String(80), nullable=True)
    qc1_suggested_dp            = db.Column(db.String(80), nullable=True)
    qc1_suggested_re            = db.Column(db.String(80), nullable=True)
    qc2_queueid                 = db.Column(db.String(64), nullable=True)
    a_appeal_timestamp          = db.Column(db.String(40), nullable=True)
    qcincorrectreason           = db.Column(db.String(255), nullable=True)
    qcincorrectsubreason        = db.Column(db.String(255), nullable=True)

    # SLA fields (Requirement 1.1)
    sla_deadline                = db.Column(db.DateTime, nullable=True)
    sla_status                  = db.Column(db.String(20), nullable=True, default='pending')
    auditor_action_at           = db.Column(db.DateTime, nullable=True)
    auditor_action_type         = db.Column(db.String(20), nullable=True)
    # Separate remark fields per cycle stage
    auditor_appeal_submitted_remarks   = db.Column(db.Text, nullable=True)  # Appeal step
    auditor_reappeal_submitted_remarks = db.Column(db.Text, nullable=True)  # Re-Appeal step
    auditor_submitted_remarks          = db.Column(db.Text, nullable=True)  # legacy / current step
    manager_sla_deadline        = db.Column(db.DateTime, nullable=True)
    manager_sla_status          = db.Column(db.String(20), nullable=True)
    manager_action_at           = db.Column(db.DateTime, nullable=True)
    manager_action_type         = db.Column(db.String(20), nullable=True)
    manager_appeal_review_remarks   = db.Column(db.Text, nullable=True)   # Manager response to Appeal
    manager_reappeal_review_remarks = db.Column(db.Text, nullable=True)   # Manager response to Re-Appeal
    manager_review_remarks          = db.Column(db.Text, nullable=True)   # legacy / current step
    manager_rejection_remarks       = db.Column(db.Text, nullable=True)   # Manager rejection reason
    # Cycle stage: appeal_pending | appeal_reviewed | reappeal_pending | reappeal_reviewed | closed
    cycle_stage                 = db.Column(db.String(30), nullable=True, default='appeal_pending')
    auditor_6h_notified         = db.Column(db.Boolean, default=False, nullable=True)
    auditor_3h_notified         = db.Column(db.Boolean, default=False, nullable=True)
    manager_6h_notified         = db.Column(db.Boolean, default=False, nullable=True)
    manager_3h_notified         = db.Column(db.Boolean, default=False, nullable=True)
    manager_digest_notified_at  = db.Column(db.DateTime, nullable=True)

    upload = db.relationship('Upload', backref=db.backref('cases', lazy='dynamic'))

    def to_dict(self):
        result = {}
        for c in self.__table__.columns:
            val = getattr(self, c.name)
            # Serialize DateTime objects to ISO strings for JSON
            if hasattr(val, 'isoformat'):
                result[c.name] = val.isoformat()
            else:
                result[c.name] = val
        return result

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


class AuditorManagerHistory(db.Model):
    """Tracks which manager each auditor was assigned to at each upload date."""
    __tablename__ = 'auditor_manager_history'

    id             = db.Column(db.Integer, primary_key=True)
    auditor_login  = db.Column(db.String(64), index=True, nullable=False)
    manager_login  = db.Column(db.String(128), nullable=False)
    effective_date = db.Column(db.String(20), nullable=False)
    upload_id      = db.Column(db.Integer, db.ForeignKey('upload.id'), nullable=False)

    __table_args__ = (
        db.UniqueConstraint(
            'auditor_login', 'manager_login', 'effective_date',
            name='uq_amh_auditor_manager_date'
        ),
    )

    upload = db.relationship('Upload', backref=db.backref('manager_history', lazy='dynamic'))

    def __repr__(self):
        return f'<AuditorManagerHistory {self.auditor_login} → {self.manager_login} @ {self.effective_date}>'


class ColumnConfig(db.Model):
    """Stores admin decisions about whether unknown columns should appear in the auditor dashboard."""
    __tablename__ = 'column_config'

    id                       = db.Column(db.Integer, primary_key=True)
    column_name              = db.Column(db.String(128), unique=True, index=True, nullable=False)
    show_in_auditor_dashboard = db.Column(db.Boolean, default=False, nullable=False)
    decided_by               = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    decided_at               = db.Column(db.DateTime, nullable=True)

    decider = db.relationship('User', foreign_keys=[decided_by])

    def __repr__(self):
        return f'<ColumnConfig {self.column_name} show={self.show_in_auditor_dashboard}>'


class CaseLifecycle(db.Model):
    """Tracks the full lifecycle of each unique case (address_id + audit_date + auditor_login).
    One row per unique case. Updated as the case progresses through phases."""
    __tablename__ = 'case_lifecycle'

    id                  = db.Column(db.Integer, primary_key=True)
    # Unique case identity
    address_id          = db.Column(db.String(64), nullable=False, index=True)
    audit_date          = db.Column(db.String(20), nullable=False)
    auditor_login       = db.Column(db.String(64), nullable=False, index=True)

    # Phase tracking
    current_phase       = db.Column(db.String(20), nullable=False, default='phase1')  # phase1 | phase2
    final_judgement     = db.Column(db.String(50), nullable=True)
    is_closed           = db.Column(db.Boolean, default=False)

    # Phase 1 fields
    phase1_upload_id    = db.Column(db.Integer, db.ForeignKey('upload.id'), nullable=True)
    phase1_sla_deadline = db.Column(db.DateTime, nullable=True)
    phase1_auditor_action = db.Column(db.String(30), nullable=True)  # appeal | no_action | sla_breached
    phase1_auditor_action_at = db.Column(db.DateTime, nullable=True)
    phase1_auditor_remarks = db.Column(db.Text, nullable=True)
    phase1_manager_action = db.Column(db.String(30), nullable=True)  # approve | approve_edit | reject | sla_breached
    phase1_manager_action_at = db.Column(db.DateTime, nullable=True)
    phase1_manager_remarks = db.Column(db.Text, nullable=True)
    phase1_manager_rejection_remarks = db.Column(db.Text, nullable=True)

    # Phase 2 fields (only populated if case enters phase 2)
    phase2_upload_id    = db.Column(db.Integer, db.ForeignKey('upload.id'), nullable=True)
    phase2_sla_deadline = db.Column(db.DateTime, nullable=True)
    phase2_auditor_action = db.Column(db.String(30), nullable=True)  # reappeal | no_action | sla_breached
    phase2_auditor_action_at = db.Column(db.DateTime, nullable=True)
    phase2_auditor_remarks = db.Column(db.Text, nullable=True)
    phase2_manager_action = db.Column(db.String(30), nullable=True)
    phase2_manager_action_at = db.Column(db.DateTime, nullable=True)
    phase2_manager_remarks = db.Column(db.Text, nullable=True)
    phase2_manager_rejection_remarks = db.Column(db.Text, nullable=True)

    created_at          = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at          = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Link to the current active RevertCase row
    revert_case_id      = db.Column(db.Integer, db.ForeignKey('revert_case.id'), nullable=True)

    __table_args__ = (
        db.UniqueConstraint('address_id', 'audit_date', 'auditor_login', name='uq_case_lifecycle'),
    )

    def __repr__(self):
        return f'<CaseLifecycle {self.address_id} {self.audit_date} {self.auditor_login} phase={self.current_phase}>'


class CaseVersionHistory(db.Model):
    """Snapshot of changed fields on every RevertCase update."""
    __tablename__ = 'case_version_history'

    id              = db.Column(db.Integer, primary_key=True)
    revert_case_id  = db.Column(db.Integer, db.ForeignKey('revert_case.id'), nullable=False, index=True)
    upload_id       = db.Column(db.Integer, db.ForeignKey('upload.id'), nullable=False)
    changed_by      = db.Column(db.String(64), nullable=True)  # alias of uploader
    changed_at      = db.Column(db.DateTime, default=datetime.utcnow)
    changed_fields  = db.Column(db.Text, nullable=True)  # JSON: {field: {old: x, new: y}}
    change_type     = db.Column(db.String(20), nullable=True)  # upload_update | sla_action | manager_action

    def __repr__(self):
        return f'<CaseVersionHistory case={self.revert_case_id} upload={self.upload_id}>'


class Holiday(db.Model):
    """Represents a holiday date on which SLA timers are paused."""
    __tablename__ = 'holiday'

    id          = db.Column(db.Integer, primary_key=True)
    date        = db.Column(db.String(10), unique=True, index=True, nullable=False)  # YYYY-MM-DD
    description = db.Column(db.String(255), nullable=True)
    created_by  = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)

    creator = db.relationship('User', foreign_keys=[created_by])

    def __repr__(self):
        return f'<Holiday {self.date}>'
