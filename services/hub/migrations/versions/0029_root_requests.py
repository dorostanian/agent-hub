"""root helper: commands the assistant asked to run as root, waiting for the user's yes

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "root_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("host_id", sa.Integer(), sa.ForeignKey("hosts.id"), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("argv", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("reply_to", sa.Integer()),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime()),
        sa.Column("result", sa.JSON()),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_root_requests_host_id", "root_requests", ["host_id"])


def downgrade() -> None:
    op.drop_index("ix_root_requests_host_id", "root_requests")
    op.drop_table("root_requests")
