"""Public inbound webhooks: a POST from outside the tailnet becomes a hub message.

POST /hooks/lead?token=<HUB_LEAD_HOOK_TOKEN> (or Authorization: Bearer): the leanline landing
page's LEAD_WEBHOOK_URL. The body is only {lead_id, kind, source}, never contact details; the
message lands in thread HUB_LEAD_HOOK_THREAD (default "leanline") of host HUB_LEAD_HOOK_HOST
(default "personal"). Without HUB_LEAD_HOOK_TOKEN set the route answers 404.
"""

import hmac
import html
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .auth import bearer
from .core import get_db, get_host, now, publish_host, publish_msg, thread_by_title
from .models import Message
from .render import push_text, render

router = APIRouter(prefix="/hooks")


class LeadIn(BaseModel):
    lead_id: int
    kind: str = Field(max_length=40)
    source: str | None = Field(default=None, max_length=200)


@router.post("/lead")
async def lead(body: LeadIn, request: Request, s: Session = Depends(get_db)):
    want = os.getenv("HUB_LEAD_HOOK_TOKEN", "")
    if not want:
        raise HTTPException(404, "not found")
    got = request.query_params.get("token") or bearer(request.headers) or ""
    if not hmac.compare_digest(got.encode(), want.encode()):
        raise HTTPException(401, "bad token")
    h = get_host(s, os.getenv("HUB_LEAD_HOOK_HOST", "personal"), create=True)
    thread, _ = thread_by_title(s, h, os.getenv("HUB_LEAD_HOOK_THREAD", "leanline"))
    text = (
        f"📥 <b>New leanline lead</b> #{body.lead_id}: {html.escape(body.kind)}"
        + (f" from <code>{html.escape(body.source)}</code>" if body.source else "")
        + ". Details in the CRM."
    )
    m = Message(
        host_id=h.id,
        direction="out",
        kind="text",
        text=text,
        html=render(text),
        reactions=[],
        created_at=now(),
        thread_id=thread.id,
    )
    s.add(m)
    s.commit()
    publish_msg(request, m, h)
    publish_host(request, s, h)
    request.app.state.pusher.notify(h.name, "message", "New leanline lead", push_text(m.html), m.id)
    return {"ok": True}
