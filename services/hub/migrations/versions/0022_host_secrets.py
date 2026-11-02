"""secrets per assistant: a host_secrets table (name and value per host, masked in the API)

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "host_secrets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("host_id", sa.Integer(), sa.ForeignKey("hosts.id"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("host_id", "name"),
    )
    op.create_index("ix_host_secrets_host_id", "host_secrets", ["host_id"])


def downgrade() -> None:
    op.drop_index("ix_host_secrets_host_id", table_name="host_secrets")
    op.drop_table("host_secrets")
