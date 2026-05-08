"""Add archive_warned_at column to upload table

Revision ID: 008_archive_warned_at
Revises: 007_case_lifecycle_and_version_history
Create Date: 2026-01-07 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '008_archive_warned_at'
down_revision = '007_case_lifecycle_and_version_history'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('upload', schema=None) as batch_op:
        batch_op.add_column(sa.Column('archive_warned_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('upload', schema=None) as batch_op:
        batch_op.drop_column('archive_warned_at')
