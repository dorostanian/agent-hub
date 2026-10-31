"""PIN lockout per client (trusted device or IP) instead of one hub-wide count in settings

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pin_lockouts",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("until", sa.DateTime(), nullable=True),
    )
    op.execute("DELETE FROM settings WHERE key = 'pin_lockout'")


def downgrade() -> None:
    op.drop_table("pin_lockouts")
