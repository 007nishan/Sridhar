"""sla revert cycle fields

Revision ID: 003_sla_revert_cycle_fields
Revises: 002_revert_case_extended_columns
Create Date: 2026-01-02 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '003_sla_revert_cycle_fields'
down_revision = '002_revert_case_extended_columns'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('revert_case', schema=None) as batch_op:
        batch_op.add_column(sa.Column('sla_deadline', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('sla_status', sa.String(length=20), nullable=True, server_default='pending'))
        batch_op.add_column(sa.Column('auditor_action_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('auditor_action_type', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('auditor_submitted_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('manager_sla_deadline', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('manager_sla_status', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('manager_action_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('manager_action_type', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('manager_review_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('auditor_6h_notified', sa.Boolean(), nullable=True, server_default='0'))
        batch_op.add_column(sa.Column('auditor_3h_notified', sa.Boolean(), nullable=True, server_default='0'))
        batch_op.add_column(sa.Column('manager_6h_notified', sa.Boolean(), nullable=True, server_default='0'))
        batch_op.add_column(sa.Column('manager_3h_notified', sa.Boolean(), nullable=True, server_default='0'))
        batch_op.add_column(sa.Column('manager_digest_notified_at', sa.DateTime(), nullable=True))

    # Back-fill existing rows: sla_deadline = upload.uploaded_at + 24h, sla_status = 'pending'
    op.execute("""
        UPDATE revert_case
        SET sla_deadline = datetime(
            (SELECT uploaded_at FROM upload WHERE upload.id = revert_case.upload_id),
            '+24 hours'
        ),
        sla_status = 'pending'
        WHERE sla_deadline IS NULL
    """)


def downgrade():
    with op.batch_alter_table('revert_case', schema=None) as batch_op:
        batch_op.drop_column('manager_digest_notified_at')
        batch_op.drop_column('manager_3h_notified')
        batch_op.drop_column('manager_6h_notified')
        batch_op.drop_column('auditor_3h_notified')
        batch_op.drop_column('auditor_6h_notified')
        batch_op.drop_column('manager_review_remarks')
        batch_op.drop_column('manager_action_type')
        batch_op.drop_column('manager_action_at')
        batch_op.drop_column('manager_sla_status')
        batch_op.drop_column('manager_sla_deadline')
        batch_op.drop_column('auditor_submitted_remarks')
        batch_op.drop_column('auditor_action_type')
        batch_op.drop_column('auditor_action_at')
        batch_op.drop_column('sla_status')
        batch_op.drop_column('sla_deadline')
