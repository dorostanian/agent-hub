"""thread pins: a pinned message per thread, kept across compactions

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("threads") as batch:
        batch.add_column(sa.Column("pin", sa.Text(), nullable=False, server_default=""))
        batch.add_column(sa.Column("pin_by", sa.String(10), nullable=False, server_default=""))
        batch.add_column(sa.Column("pin_msg", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("pin_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("threads") as batch:
        for col in ("pin_at", "pin_msg", "pin_by", "pin"):
            batch.drop_column(col)
