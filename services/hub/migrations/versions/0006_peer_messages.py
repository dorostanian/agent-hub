"""peer messages and host description

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("messages") as batch:
        batch.add_column(sa.Column("peer", sa.String(length=100), nullable=True))
        batch.add_column(sa.Column("peer_ref", sa.Integer(), nullable=True))
    with op.batch_alter_table("hosts") as batch:
        batch.add_column(
            sa.Column("description", sa.String(length=300), nullable=False, server_default="")
        )


def downgrade() -> None:
    with op.batch_alter_table("hosts") as batch:
        batch.drop_column("description")
    with op.batch_alter_table("messages") as batch:
        batch.drop_column("peer_ref")
        batch.drop_column("peer")
