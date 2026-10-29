"""action messages (hub-notify --action [--due]): shown in the "Needs you" bell until done

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("messages") as batch:
        batch.add_column(sa.Column("action", sa.Boolean(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("due", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("done_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("messages") as batch:
        batch.drop_column("done_at")
        batch.drop_column("due")
        batch.drop_column("action")
