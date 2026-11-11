"""thread_checklist.blocked: an open item flagged as waiting on something, with the reason

Revision ID: 0033
Revises: 0032
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("thread_checklist", sa.Column("blocked", sa.String(200)))


def downgrade() -> None:
    with op.batch_alter_table("thread_checklist") as b:
        b.drop_column("blocked")
