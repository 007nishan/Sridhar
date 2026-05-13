"""Restore auditor_reappeal_final_judgement as a metrics-only input for Post-Appeal Quality

Revision ID: 011_restore_reappeal_final_judgement
Revises: 010_rdr_replan
Create Date: 2026-01-20 00:00:00.000000

Context
-------
The rdr-replan migration (010) dropped several re-appeal columns from
revert_case because re-appeal as a workflow was removed from the UI.
However, the Auditor-Week Excel "Correct appeal" column (I) and, by
extension, the Post-Appeal Quality KPI formula, depend on
``auditor_reappeal_final_judgement`` (Table Data column BT).

Without it the correct-appeal count is effectively always zero, which
makes Post-Appeal Quality identical to Pre-Appeal Quality.

This migration re-adds the column as a nullable, read-only metric input.
It is populated by the upload ingestion pipeline but is not surfaced in
the SLA cycle UI or tables.
"""
from alembic import op
import sqlalchemy as sa

revision = '011_restore_reappeal_final_judgement'
down_revision = '010_rdr_replan'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('revert_case') as batch_op:
        batch_op.add_column(
            sa.Column('auditor_reappeal_final_judgement', sa.String(64), nullable=True)
        )


def downgrade():
    with op.batch_alter_table('revert_case') as batch_op:
        batch_op.drop_column('auditor_reappeal_final_judgement')
