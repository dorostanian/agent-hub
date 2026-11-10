"""secret_drops.fields: named fields for one secret link (hub-secret request --fields A,B)

Revision ID: 0031
Revises: 0030
"""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("secret_drops", sa.Column("fields", sa.JSON()))


def downgrade() -> None:
    with op.batch_alter_table("secret_drops") as b:
        b.drop_column("fields")
