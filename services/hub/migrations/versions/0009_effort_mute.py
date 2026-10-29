"""hub-wide settings (reasoning effort), the levels last sent to each host, and a global
per-host mute (replaces the per-device mutes table; any host muted on any device stays muted)

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    with op.batch_alter_table("hosts") as b:
        b.add_column(sa.Column("effort_applied", sa.JSON(), nullable=True))
        b.add_column(sa.Column("muted", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE hosts SET muted = 1 WHERE name IN (SELECT host FROM mutes)")
    op.drop_index("ix_mutes_device_id", table_name="mutes")
    op.drop_table("mutes")


def downgrade() -> None:
    # per-device rows cannot be rebuilt: the mutes table comes back empty
    op.create_table(
        "mutes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("host", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id", "host"),
    )
    op.create_index("ix_mutes_device_id", "mutes", ["device_id"])
    with op.batch_alter_table("hosts") as b:
        b.drop_column("muted")
        b.drop_column("effort_applied")
    op.drop_table("settings")
