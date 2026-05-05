"""revert case extended columns

Revision ID: 002_revert_case_extended_columns
Revises: 001_rdr_dashboard_upgrade_tables
Create Date: 2026-01-01 00:01:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '002_revert_case_extended_columns'
down_revision = '001_rdr_dashboard_upgrade_tables'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('revert_case', schema=None) as batch_op:
        batch_op.add_column(sa.Column('critical_score', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('disagreement_type', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('qc1_audit_date', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('qc2_audit_date', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('qc2_auditor_login', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('auditresolutionsource1p', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('auditresolutionsource3p', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('auditresolutionsource3', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('auditor_appeal_date', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('auditor_appeal_remarks', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('month', sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column('podcheck', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('qc1_podcheck', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('q_geofence', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('deviation', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('re_deviation', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('sacomment', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('level', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('source', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('zip_identifier', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('post_source', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('type', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('scope', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('version', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('confidence', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('tolerance', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('latitude', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('longitude', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('qc1_dhdecoded', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('pdldecoded', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('qc1_pdldecoded', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('dhtype', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('qc1_dhtype', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('auditor_suggested_dp', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('auditor_suggested_re', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('qc1_suggested_dp', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('qc1_suggested_re', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('qc2_queueid', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('a_appeal_timestamp', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('qcincorrectreason', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('qcincorrectsubreason', sa.String(length=255), nullable=True))


def downgrade():
    with op.batch_alter_table('revert_case', schema=None) as batch_op:
        batch_op.drop_column('qcincorrectsubreason')
        batch_op.drop_column('qcincorrectreason')
        batch_op.drop_column('a_appeal_timestamp')
        batch_op.drop_column('qc2_queueid')
        batch_op.drop_column('qc1_suggested_re')
        batch_op.drop_column('qc1_suggested_dp')
        batch_op.drop_column('auditor_suggested_re')
        batch_op.drop_column('auditor_suggested_dp')
        batch_op.drop_column('qc1_dhtype')
        batch_op.drop_column('dhtype')
        batch_op.drop_column('qc1_pdldecoded')
        batch_op.drop_column('pdldecoded')
        batch_op.drop_column('qc1_dhdecoded')
        batch_op.drop_column('longitude')
        batch_op.drop_column('latitude')
        batch_op.drop_column('tolerance')
        batch_op.drop_column('confidence')
        batch_op.drop_column('version')
        batch_op.drop_column('scope')
        batch_op.drop_column('type')
        batch_op.drop_column('post_source')
        batch_op.drop_column('zip_identifier')
        batch_op.drop_column('source')
        batch_op.drop_column('level')
        batch_op.drop_column('sacomment')
        batch_op.drop_column('re_deviation')
        batch_op.drop_column('deviation')
        batch_op.drop_column('q_geofence')
        batch_op.drop_column('qc1_podcheck')
        batch_op.drop_column('podcheck')
        batch_op.drop_column('month')
        batch_op.drop_column('auditor_appeal_remarks')
        batch_op.drop_column('auditor_appeal_date')
        batch_op.drop_column('auditresolutionsource3')
        batch_op.drop_column('auditresolutionsource3p')
        batch_op.drop_column('auditresolutionsource1p')
        batch_op.drop_column('remarks')
        batch_op.drop_column('qc2_auditor_login')
        batch_op.drop_column('qc2_audit_date')
        batch_op.drop_column('qc1_audit_date')
        batch_op.drop_column('disagreement_type')
        batch_op.drop_column('critical_score')
