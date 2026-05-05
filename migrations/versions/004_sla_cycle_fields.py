"""sla cycle fields — separate remark columns per cycle stage

Revision ID: 004_sla_cycle_fields
Revises: 003_sla_revert_cycle_fields
Create Date: 2026-01-03 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '004_sla_cycle_fields'
down_revision = '003_sla_revert_cycle_fields'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('revert_case', schema=None) as batch_op:
        batch_op.add_column(sa.Column('auditor_appeal_submitted_remarks',   sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('auditor_reappeal_submitted_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('manager_appeal_review_remarks',      sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('manager_reappeal_review_remarks',    sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('cycle_stage', sa.String(length=30),  nullable=True, server_default='appeal_pending'))


def downgrade():
    with op.batch_alter_table('revert_case', schema=None) as batch_op:
        batch_op.drop_column('cycle_stage')
        batch_op.drop_column('manager_reappeal_review_remarks')
        batch_op.drop_column('manager_appeal_review_remarks')
        batch_op.drop_column('auditor_reappeal_submitted_remarks')
        batch_op.drop_column('auditor_appeal_submitted_remarks')
