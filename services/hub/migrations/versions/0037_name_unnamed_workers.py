"""messages.worker: progress rows without a name (shown as `worker w<id>`) get one from the
first reply to their request, else the request itself

Revision ID: 0037
Revises: 0036
"""

import sqlalchemy as sa
from alembic import op

from app.pickup import ID_NAME, title

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    rows = c.execute(
        sa.text(
            "SELECT id, reply_to, worker FROM messages WHERE kind = 'notice' "
            "AND text LIKE '⏳%' AND reply_to IS NOT NULL"
        )
    ).all()
    names: dict[int, str | None] = {}
    for mid, req, worker in rows:
        if worker and not ID_NAME.fullmatch(worker.strip()):
            continue
        if req not in names:
            reply = c.execute(
                sa.text(
                    "SELECT text FROM messages WHERE reply_to = :r AND direction = 'out' "
                    "AND kind != 'notice' ORDER BY id LIMIT 1"
                ),
                {"r": req},
            ).scalar()
            asked = c.execute(sa.text("SELECT text FROM messages WHERE id = :r"), {"r": req})
            text = asked.scalar()
            names[req] = (reply and title(reply)) or title(text or "")
        if names[req]:
            c.execute(
                sa.text("UPDATE messages SET worker = :w WHERE id = :i"),
                {"w": names[req], "i": mid},
            )


def downgrade() -> None:
    pass
