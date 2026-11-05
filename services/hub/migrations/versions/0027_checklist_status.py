"""checklist items get a status (open, done, dismissed, working) in place of done

Revision ID: 0027
Revises: 0026
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("thread_checklist") as b:
        b.add_column(sa.Column("status", sa.String(10), nullable=False, server_default="open"))
    op.execute("UPDATE thread_checklist SET status = 'done' WHERE done")
    with op.batch_alter_table("thread_checklist") as b:
        b.drop_column("done")


def downgrade() -> None:
    # dismissed and working items open again (the old table knew open and done only)
    with op.batch_alter_table("thread_checklist") as b:
        b.add_column(sa.Column("done", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE thread_checklist SET done = 1 WHERE status = 'done'")
    with op.batch_alter_table("thread_checklist") as b:
        b.drop_column("status")
