"""one-time secret links: secret_drops (token hash, encrypted value, single use)

Revision ID: 0030
Revises: 0029
"""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "secret_drops",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("host_id", sa.Integer(), sa.ForeignKey("hosts.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("thread_id", sa.Integer()),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("filled_at", sa.DateTime()),
        sa.Column("used_at", sa.DateTime()),
        sa.Column("ciphertext", sa.LargeBinary()),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_secret_drops_host_id", "secret_drops", ["host_id"])


def downgrade() -> None:
    op.drop_index("ix_secret_drops_host_id", "secret_drops")
    op.drop_table("secret_drops")
