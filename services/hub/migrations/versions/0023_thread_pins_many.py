"""several pins per thread: a thread_pins table; each thread's single pin becomes its pin 1

Revision ID: 0023
Revises: 0022
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "thread_pins",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("thread_id", sa.Integer(), sa.ForeignKey("threads.id"), nullable=False),
        sa.Column("pos", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(80), nullable=False, server_default=""),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("by", sa.String(10), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_thread_pins_thread_id", "thread_pins", ["thread_id"])
    op.execute(
        "INSERT INTO thread_pins"
        " (thread_id, pos, title, text, by, message_id, created_at, updated_at)"
        " SELECT id, 0, '', pin, CASE WHEN pin_by = 'assistant' THEN 'assistant' ELSE 'user' END,"
        " pin_msg, COALESCE(pin_at, created_at), COALESCE(pin_at, created_at)"
        " FROM threads WHERE pin != ''"
    )
    with op.batch_alter_table("threads") as batch:
        for col in ("pin_at", "pin_msg", "pin_by", "pin"):
            batch.drop_column(col)


def downgrade() -> None:
    with op.batch_alter_table("threads") as batch:
        batch.add_column(sa.Column("pin", sa.Text(), nullable=False, server_default=""))
        batch.add_column(sa.Column("pin_by", sa.String(10), nullable=False, server_default=""))
        batch.add_column(sa.Column("pin_msg", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("pin_at", sa.DateTime(), nullable=True))
    # only the first pin fits the old single pin
    op.execute(
        "UPDATE threads SET (pin, pin_by, pin_msg, pin_at) = (SELECT text, by, message_id,"
        " updated_at FROM thread_pins p WHERE p.thread_id = threads.id ORDER BY pos, id LIMIT 1)"
        " WHERE id IN (SELECT thread_id FROM thread_pins)"
    )
    op.drop_index("ix_thread_pins_thread_id", table_name="thread_pins")
    op.drop_table("thread_pins")
