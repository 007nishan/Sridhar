"""rdr dashboard upgrade tables

Revision ID: 001_rdr_dashboard_upgrade_tables
Revises: e8b0484a4ec1
Create Date: 2026-01-01 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '001_rdr_dashboard_upgrade_tables'
down_revision = 'e8b0484a4ec1'
branch_labels = None
depends_on = None


def upgrade():
    # Add columns_present to upload table
    with op.batch_alter_table('upload', schema=None) as batch_op:
        batch_op.add_column(sa.Column('columns_present', sa.Text(), nullable=True))

    # Create auditor_manager_history table
    op.create_table(
        'auditor_manager_history',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('auditor_login', sa.String(length=64), nullable=False),
        sa.Column('manager_login', sa.String(length=128), nullable=False),
        sa.Column('effective_date', sa.String(length=20), nullable=False),
        sa.Column('upload_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['upload_id'], ['upload.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'auditor_login', 'manager_login', 'effective_date',
            name='uq_amh_auditor_manager_date'
        ),
    )
    op.create_index(
        op.f('ix_auditor_manager_history_auditor_login'),
        'auditor_manager_history',
        ['auditor_login'],
        unique=False,
    )

    # Create column_config table
    op.create_table(
        'column_config',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('column_name', sa.String(length=128), nullable=False),
        sa.Column('show_in_auditor_dashboard', sa.Boolean(), nullable=False),
        sa.Column('decided_by', sa.Integer(), nullable=True),
        sa.Column('decided_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['decided_by'], ['user.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('column_name', name='uq_column_config_column_name'),
    )
    op.create_index(
        op.f('ix_column_config_column_name'),
        'column_config',
        ['column_name'],
        unique=True,
    )


def downgrade():
    # Drop column_config table
    op.drop_index(op.f('ix_column_config_column_name'), table_name='column_config')
    op.drop_table('column_config')

    # Drop auditor_manager_history table
    op.drop_index(
        op.f('ix_auditor_manager_history_auditor_login'),
        table_name='auditor_manager_history',
    )
    op.drop_table('auditor_manager_history')

    # Remove columns_present from upload table
    with op.batch_alter_table('upload', schema=None) as batch_op:
        batch_op.drop_column('columns_present')
