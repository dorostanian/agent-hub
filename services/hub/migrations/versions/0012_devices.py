"""device approval: trusted devices (hash of a long-lived device cookie), node tokens (hash),
pending requests from new devices and nodes, and the device each session belongs to. Devices
signed in now become trusted: their session token hash is their device hash, so the hub can
hand them a device cookie with the same token on their next request.

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trusted_devices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "node_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "device_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("origin", sa.String(200), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sqlite_autoincrement=True,  # a stale Approve button must not hit a newer request
    )
    with op.batch_alter_table("sessions") as b:
        b.add_column(sa.Column("device_id", sa.Integer(), nullable=True))
        b.create_index("ix_sessions_device_id", ["device_id"])
    op.execute(
        "INSERT INTO trusted_devices (token_hash, name, created_at, last_seen)"
        " SELECT token_hash, 'Earlier device', created_at, last_used"
        " FROM sessions"
    )
    op.execute(
        "UPDATE sessions SET device_id = (SELECT id FROM trusted_devices"
        " WHERE trusted_devices.token_hash = sessions.token_hash)"
    )


def downgrade() -> None:
    with op.batch_alter_table("sessions") as b:
        b.drop_index("ix_sessions_device_id")
        b.drop_column("device_id")
    op.drop_table("device_requests")
    op.drop_table("node_tokens")
    op.drop_table("trusted_devices")
