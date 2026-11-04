"""a thread's summary for the user: summary text and when the assistant last wrote it

Revision ID: 0025
Revises: 0024
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("threads") as b:
        b.add_column(sa.Column("summary", sa.Text(), nullable=False, server_default=""))
        b.add_column(sa.Column("summary_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("threads") as b:
        b.drop_column("summary_at")
        b.drop_column("summary")
