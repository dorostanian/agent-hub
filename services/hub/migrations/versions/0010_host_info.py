"""host capabilities (what the node reports it can show) and the settings snapshot it pushes
(account, connectors, host, schedules, rules; per section with its time)

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("hosts") as b:
        b.add_column(sa.Column("capabilities", sa.JSON(), nullable=True))
        b.add_column(sa.Column("info", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("hosts") as b:
        b.drop_column("info")
        b.drop_column("capabilities")
