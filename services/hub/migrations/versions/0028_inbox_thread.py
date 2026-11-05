"""every message is in a named thread: the messages in no thread (or in one that is gone) move
to their host's Inbox thread (created when missing); the assistant sorts them on from there

Revision ID: 0028
Revises: 0027
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    db = op.get_bind()
    created = datetime.now(UTC).replace(tzinfo=None)
    loose = (
        "SELECT DISTINCT host_id FROM messages WHERE thread_id IS NULL"
        " OR thread_id NOT IN (SELECT id FROM threads)"
    )
    for (host_id,) in db.execute(sa.text(loose)).all():
        box = db.execute(
            sa.text("SELECT id FROM threads WHERE host_id = :h AND lower(title) = 'inbox'"),
            {"h": host_id},
        ).scalar()
        if box is None:
            db.execute(
                sa.text(
                    "INSERT INTO threads (host_id, title, created_at, note, summary)"
                    " VALUES (:h, 'Inbox', :at, '', '')"
                ),
                {"h": host_id, "at": created},
            )
            box = db.execute(
                sa.text("SELECT id FROM threads WHERE host_id = :h AND title = 'Inbox'"),
                {"h": host_id},
            ).scalar()
        db.execute(
            sa.text(
                "UPDATE messages SET thread_id = :t WHERE host_id = :h AND (thread_id IS NULL"
                " OR thread_id NOT IN (SELECT id FROM threads WHERE host_id = :h))"
            ),
            {"t": box, "h": host_id},
        )


def downgrade() -> None:
    # the Inbox's messages go back to no thread, the Inbox goes (with its pins and checklist)
    boxes = "SELECT id FROM threads WHERE lower(title) = 'inbox'"
    op.execute(f"UPDATE messages SET thread_id = NULL WHERE thread_id IN ({boxes})")
    op.execute(f"DELETE FROM thread_pins WHERE thread_id IN ({boxes})")
    op.execute(f"DELETE FROM thread_checklist WHERE thread_id IN ({boxes})")
    op.execute("DELETE FROM threads WHERE lower(title) = 'inbox'")
