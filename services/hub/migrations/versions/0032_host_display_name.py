"""hosts.display_name: name shown in the app (rename an assistant), routing keeps hosts.name

Revision ID: 0032
Revises: 0031
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("hosts", sa.Column("display_name", sa.String(100)))


def downgrade() -> None:
    with op.batch_alter_table("hosts") as b:
        b.drop_column("display_name")
