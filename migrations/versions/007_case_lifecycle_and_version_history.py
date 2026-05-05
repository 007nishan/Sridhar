"""case_lifecycle and case_version_history tables, upload_type column

Revision ID: 007_case_lifecycle_and_version_history
Revises: 006_sla_48h_rejection_remarks
Create Date: 2026-01-06 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '007_case_lifecycle_and_version_history'
down_revision = '006_sla_48h_rejection_remarks'
branch_labels = None
depends_on = None


def upgrade():
    # ── case_lifecycle table ─────────────────────────────────────────────────
    op.create_table(
        'case_lifecycle',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('address_id', sa.String(64), nullable=False),
        sa.Column('audit_date', sa.String(20), nullable=False),
        sa.Column('auditor_login', sa.String(64), nullable=False),
        sa.Column('current_phase', sa.String(20), nullable=False, server_default='phase1'),
        sa.Column('final_judgement', sa.String(50), nullable=True),
        sa.Column('is_closed', sa.Boolean(), nullable=True, server_default='0'),
        # Phase 1
        sa.Column('phase1_upload_id', sa.Integer(), nullable=True),
        sa.Column('phase1_sla_deadline', sa.DateTime(), nullable=True),
        sa.Column('phase1_auditor_action', sa.String(30), nullable=True),
        sa.Column('phase1_auditor_action_at', sa.DateTime(), nullable=True),
        sa.Column('phase1_auditor_remarks', sa.Text(), nullable=True),
        sa.Column('phase1_manager_action', sa.String(30), nullable=True),
        sa.Column('phase1_manager_action_at', sa.DateTime(), nullable=True),
        sa.Column('phase1_manager_remarks', sa.Text(), nullable=True),
        sa.Column('phase1_manager_rejection_remarks', sa.Text(), nullable=True),
        # Phase 2
        sa.Column('phase2_upload_id', sa.Integer(), nullable=True),
        sa.Column('phase2_sla_deadline', sa.DateTime(), nullable=True),
        sa.Column('phase2_auditor_action', sa.String(30), nullable=True),
        sa.Column('phase2_auditor_action_at', sa.DateTime(), nullable=True),
        sa.Column('phase2_auditor_remarks', sa.Text(), nullable=True),
        sa.Column('phase2_manager_action', sa.String(30), nullable=True),
        sa.Column('phase2_manager_action_at', sa.DateTime(), nullable=True),
        sa.Column('phase2_manager_remarks', sa.Text(), nullable=True),
        sa.Column('phase2_manager_rejection_remarks', sa.Text(), nullable=True),
        # Timestamps
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('revert_case_id', sa.Integer(), nullable=True),
        # Constraints
        sa.ForeignKeyConstraint(['phase1_upload_id'], ['upload.id']),
        sa.ForeignKeyConstraint(['phase2_upload_id'], ['upload.id']),
        sa.ForeignKeyConstraint(['revert_case_id'], ['revert_case.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('address_id', 'audit_date', 'auditor_login', name='uq_case_lifecycle'),
    )
    op.create_index('ix_case_lifecycle_address_id', 'case_lifecycle', ['address_id'])
    op.create_index('ix_case_lifecycle_auditor_login', 'case_lifecycle', ['auditor_login'])

    # ── case_version_history table ───────────────────────────────────────────
    op.create_table(
        'case_version_history',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('revert_case_id', sa.Integer(), nullable=False),
        sa.Column('upload_id', sa.Integer(), nullable=False),
        sa.Column('changed_by', sa.String(64), nullable=True),
        sa.Column('changed_at', sa.DateTime(), nullable=True),
        sa.Column('changed_fields', sa.Text(), nullable=True),
        sa.Column('change_type', sa.String(20), nullable=True),
        sa.ForeignKeyConstraint(['revert_case_id'], ['revert_case.id']),
        sa.ForeignKeyConstraint(['upload_id'], ['upload.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_case_version_history_revert_case_id', 'case_version_history', ['revert_case_id'])

    # ── upload_type column on upload table ───────────────────────────────────
    with op.batch_alter_table('upload', schema=None) as batch_op:
        batch_op.add_column(sa.Column('upload_type', sa.String(20), nullable=True))


def downgrade():
    with op.batch_alter_table('upload', schema=None) as batch_op:
        batch_op.drop_column('upload_type')

    op.drop_index('ix_case_version_history_revert_case_id', table_name='case_version_history')
    op.drop_table('case_version_history')

    op.drop_index('ix_case_lifecycle_auditor_login', table_name='case_lifecycle')
    op.drop_index('ix_case_lifecycle_address_id', table_name='case_lifecycle')
    op.drop_table('case_lifecycle')
