"""links

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

BASE = "https://amins-macbook-pro.taild6e995.ts.net"
SEED = [
    ("Home Assistant", f"{BASE}:8123", "home"),
    ("Dashboard", f"{BASE}:8445", "chart"),
    ("bunqer", BASE, "bank"),
    ("Tasks", f"{BASE}:8443", "check"),
    ("Gist", f"{BASE}:10000", "book"),
]


def upgrade() -> None:
    links = op.create_table(
        "links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("icon", sa.String(length=32), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.bulk_insert(
        links,
        [{"name": n, "url": u, "icon": i, "position": p} for p, (n, u, i) in enumerate(SEED)],
    )


def downgrade() -> None:
    op.drop_table("links")
