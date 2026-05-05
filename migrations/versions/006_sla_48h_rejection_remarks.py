"""sla 48h and manager_rejection_remarks

Revision ID: 006_sla_48h_rejection_remarks
Revises: 005_user_org_fields
Create Date: 2026-01-05 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '006_sla_48h_rejection_remarks'
down_revision = '005_user_org_fields'
branch_labels = None
depends_on = None


def upgrade():
    # Add manager_rejection_remarks field
    with op.batch_alter_table('revert_case', schema=None) as batch_op:
        batch_op.add_column(sa.Column('manager_rejection_remarks', sa.Text(), nullable=True))

    # Update all existing sla_deadline values from 24h to 48h
    op.execute("""
        UPDATE revert_case
        SET sla_deadline = datetime(
            (SELECT uploaded_at FROM upload WHERE upload.id = revert_case.upload_id),
            '+48 hours'
        )
        WHERE sla_deadline IS NOT NULL
    """)


def downgrade():
    with op.batch_alter_table('revert_case', schema=None) as batch_op:
        batch_op.drop_column('manager_rejection_remarks')
