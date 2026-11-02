"""reasoning effort per host instead of one hub-wide setting: the saved hub-wide levels (and
Codex models) are copied to every existing host, then the settings row is dropped

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("hosts") as b:
        b.add_column(sa.Column("effort", sa.JSON(), nullable=True))
    op.execute("UPDATE hosts SET effort = (SELECT value FROM settings WHERE key = 'effort')")
    op.execute("DELETE FROM settings WHERE key = 'effort'")


def downgrade() -> None:
    # the first host's levels become the hub-wide setting again
    op.execute(
        "INSERT OR REPLACE INTO settings (key, value) SELECT 'effort', effort FROM hosts"
        " WHERE effort IS NOT NULL ORDER BY id LIMIT 1"
    )
    with op.batch_alter_table("hosts") as b:
        b.drop_column("effort")
