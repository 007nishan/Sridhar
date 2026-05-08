"""Create holiday table

Revision ID: 009_holiday_table
Revises: 008_archive_warned_at
Create Date: 2026-01-07 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '009_holiday_table'
down_revision = '008_archive_warned_at'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'holiday',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('date', sa.String(10), nullable=False),
        sa.Column('description', sa.String(255), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['user.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('date', name='uq_holiday_date'),
    )
    op.create_index('ix_holiday_date', 'holiday', ['date'])


def downgrade():
    op.drop_index('ix_holiday_date', table_name='holiday')
    op.drop_table('holiday')
