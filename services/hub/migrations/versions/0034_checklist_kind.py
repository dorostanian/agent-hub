"""thread_checklist.kind: human (needs the user) or robot (an agent can do it alone)

Revision ID: 0034
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

# an existing item whose text clearly needs the user
HUMAN_WORDS = (
    "approve",
    "approval",
    "merge",
    "pay",
    "login",
    "log in",
    "decide",
    "decision",
    "ask ",
)


def upgrade() -> None:
    op.add_column(
        "thread_checklist",
        sa.Column("kind", sa.String(10), nullable=False, server_default="robot"),
    )
    likes = " OR ".join(f"lower(text) LIKE '%{w}%'" for w in HUMAN_WORDS)
    op.execute(f"UPDATE thread_checklist SET kind = 'human' WHERE blocked IS NOT NULL OR {likes}")


def downgrade() -> None:
    with op.batch_alter_table("thread_checklist") as b:
        b.drop_column("kind")
