"""user org fields — job_level, org_manager, job_title, location

Revision ID: 005_user_org_fields
Revises: 004_sla_cycle_fields
Create Date: 2026-01-04 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '005_user_org_fields'
down_revision = '004_sla_cycle_fields'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.add_column(sa.Column('job_level',   sa.Integer(),     nullable=True))
        batch_op.add_column(sa.Column('org_manager', sa.String(64),    nullable=True))
        batch_op.add_column(sa.Column('job_title',   sa.String(128),   nullable=True))
        batch_op.add_column(sa.Column('location',    sa.String(128),   nullable=True))


def downgrade():
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.drop_column('location')
        batch_op.drop_column('job_title')
        batch_op.drop_column('org_manager')
        batch_op.drop_column('job_level')
