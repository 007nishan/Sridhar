"""rdr-replan: drop re-appeal and phase2 columns, add remarks_excel_posted_at

Revision ID: 010_rdr_replan
Revises: 009_holiday_table
Create Date: 2026-01-08 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '010_rdr_replan'
down_revision = '009_holiday_table'
branch_labels = None
depends_on = None


def upgrade():
    # Drop re-appeal columns from revert_case (Requirements 7.1, 11.2)
    with op.batch_alter_table('revert_case') as batch_op:
        batch_op.drop_column('auditor_reappeal_judgement')
        batch_op.drop_column('auditor_reappeal_final_judgement')
        batch_op.drop_column('auditor_reappeal_call_remarks')
        batch_op.drop_column('auditor_reappeal_submitted_remarks')
        batch_op.drop_column('manager_reappeal_review_remarks')

    # Drop phase 2 columns from case_lifecycle (Requirements 7.2, 11.3)
    with op.batch_alter_table('case_lifecycle') as batch_op:
        batch_op.drop_column('phase2_upload_id')
        batch_op.drop_column('phase2_sla_deadline')
        batch_op.drop_column('phase2_auditor_action')
        batch_op.drop_column('phase2_auditor_action_at')
        batch_op.drop_column('phase2_auditor_remarks')
        batch_op.drop_column('phase2_manager_action')
        batch_op.drop_column('phase2_manager_action_at')
        batch_op.drop_column('phase2_manager_remarks')
        batch_op.drop_column('phase2_manager_rejection_remarks')

    # Add remarks_excel_posted_at to upload (Requirements 6.9, 11.4)
    with op.batch_alter_table('upload') as batch_op:
        batch_op.add_column(sa.Column('remarks_excel_posted_at', sa.DateTime(), nullable=True))


def downgrade():
    # Remove remarks_excel_posted_at from upload
    with op.batch_alter_table('upload') as batch_op:
        batch_op.drop_column('remarks_excel_posted_at')

    # Restore phase 2 columns to case_lifecycle
    with op.batch_alter_table('case_lifecycle') as batch_op:
        batch_op.add_column(sa.Column('phase2_manager_rejection_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('phase2_manager_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('phase2_manager_action_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('phase2_manager_action', sa.String(30), nullable=True))
        batch_op.add_column(sa.Column('phase2_auditor_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('phase2_auditor_action_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('phase2_auditor_action', sa.String(30), nullable=True))
        batch_op.add_column(sa.Column('phase2_sla_deadline', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('phase2_upload_id', sa.Integer(), nullable=True))

    # Restore re-appeal columns to revert_case
    with op.batch_alter_table('revert_case') as batch_op:
        batch_op.add_column(sa.Column('manager_reappeal_review_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('auditor_reappeal_submitted_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('auditor_reappeal_call_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('auditor_reappeal_final_judgement', sa.String(64), nullable=True))
        batch_op.add_column(sa.Column('auditor_reappeal_judgement', sa.String(20), nullable=True))
