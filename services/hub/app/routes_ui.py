"""Browser-facing API."""

import asyncio
import json
import re
import time
import uuid
from html import unescape
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import auth
from .auth import check_session
from .core import (
    NOTICE,
    add_checks,
    add_pin,
    archive_messages,
    clean_title,
    clear_checks,
    clear_pins,
    clear_summarize,
    close_action,
    delete_checks,
    delete_pin,
    drop_checklist,
    drop_pins,
    edit_checks,
    edit_pin,
    enqueue,
    get_db,
    get_effort,
    get_host,
    host_json,
    inbox,
    is_inbox,
    iso,
    merge_thread,
    move_message,
    msg_json,
    now,
    order_pins,
    own_thread,
    pin_json,
    publish_host,
    publish_msg,
    publish_threads,
    queue_effort,
    sse,
    thread_by_title,
    thread_json,
    thread_pins,
    threads_json,
    title_taken,
    user_message,
    work_on_check,
)
from .hostremove import remove_host
from .models import Delivery, Host, Link, Message, Setting, Thread
from .pickup import is_progress, progress_worker
from .render import TAP_MAX, openui_strings, render, tap_text
from .routes_settings import hidden_hosts
from .schemas import (
    AnswerIn,
    CheckAddIn,
    CheckEditIn,
    CheckWorkIn,
    Commands,
    ControlIn,
    EffortIn,
    Links,
    MergeGroupIn,
    MergeIn,
    MessageMenuIn,
    MoveIn,
    PinAddIn,
    PinEditIn,
    PinOrderIn,
    PrefsIn,
    ReadIn,
    RenameIn,
    RunEffort,
    RunIn,
    RunModel,
    SendIn,
    StatusDismissIn,
    StatusReplyIn,
    StatusTapIn,
    ThreadIn,
    ThreadMuteIn,
)
from .similar import similar_threads
from .tts import TTSError, get_voice

router = APIRouter(prefix="/api")
AUDIO_EXT = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-m4a": "m4a",
    "audio/aac": "aac",
}
IMAGE_EXT = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/heic": "heic",
    "image/heif": "heif",
}
MAX_PHOTO_BYTES = 15 * 1024 * 1024
MAX_PHOTOS = 10
# hub-notify --file and the composer's file button. Only these extensions are kept on disk (a
# PDF or image then opens in the app's viewer); anything else (html, scripts) is stored as .bin
# and only downloads. An SVG is kept: /media serves it sandboxed, so it cannot run scripts
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_FILES = 10
FILE_EXT = set(
    "pdf txt csv md json rtf ics eml zip doc docx xls xlsx ppt pptx odt ods odp"
    " png jpg jpeg gif webp svg heic heif avif mp3 m4a wav mp4 mov".split()
)
SESSION_RECHECK = 15  # seconds between session checks on an open event stream


def save_media(request: Request, upload: UploadFile) -> str:
    ctype = (upload.content_type or "").split(";")[0]
    suffix = Path(upload.filename or "").suffix.lstrip(".").lower()
    ext = AUDIO_EXT.get(ctype) or (suffix if suffix in AUDIO_EXT.values() else "bin")
    name = f"{uuid.uuid4().hex}.{ext}"
    media: Path = request.app.state.media_dir
    (media / name).write_bytes(upload.file.read())
    return f"/media/{name}"


def file_name(upload: UploadFile) -> str:
    """The original name without any folder, on one line."""
    return " ".join(Path(upload.filename or "").name.split())[:200] or "file"


def read_file(upload: UploadFile) -> bytes:
    data = upload.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, f"{file_name(upload)} is larger than 25 MB")
    return data


def save_file(request: Request, upload: UploadFile, data: bytes) -> dict:
    """Store under a random name; the message keeps the original name, type and size."""
    name = file_name(upload)
    ext = Path(name).suffix.lstrip(".").lower()
    target = f"{uuid.uuid4().hex}.{ext if ext in FILE_EXT else 'bin'}"
    media: Path = request.app.state.media_dir
    (media / target).write_bytes(data)
    ctype = (upload.content_type or "").split(";")[0].strip()[:100] or "application/octet-stream"
    return {"url": f"/media/{target}", "name": name, "size": len(data), "type": ctype}


@router.get("/me")
async def me(request: Request):
    return {
        "login": request.headers.get("tailscale-user-login"),
        "name": request.headers.get("tailscale-user-name"),
    }


@router.get("/hosts")
async def hosts(request: Request, s: Session = Depends(get_db)):
    broker = request.app.state.broker
    return [host_json(s, broker, h) for h in s.scalars(select(Host).order_by(Host.name))]


@router.get("/hosts/{name}/messages")
async def messages(
    name: str,
    before: int | None = None,
    limit: int = 100,
    thread: str | None = Query(None, pattern=r"^(none|\d+)$"),
    archived: bool = False,
    s: Session = Depends(get_db),
):
    """`thread`: one thread's messages, or "none" for the Unsorted ones (left out: all).
    Archived messages (Clear + summarize) only with `archived`."""
    h = get_host(s, name)
    q = select(Message).where(Message.host_id == h.id)
    if not archived:
        q = q.where(Message.archived_at.is_(None))
    if before:
        q = q.where(Message.id < before)
    if thread == "none":
        q = q.where(Message.thread_id.is_(None))
    elif thread:
        q = q.where(Message.thread_id == int(thread))
    rows = list(s.scalars(q.order_by(Message.id.desc()).limit(min(limit, 500))))
    return [msg_json(m, h.name) for m in reversed(rows)]


TAG = re.compile(r"<[^>]+>")
SNIP = 70  # characters of context on each side of a search hit
SEARCH_COLS = (
    Message.id,
    Message.thread_id,
    Message.direction,
    Message.created_at,
    Message.text,
    Host.name,
)


def plain_text(text: str) -> str:
    """A message as the chat shows it: tags out, entities decoded, one line."""
    return " ".join(unescape(TAG.sub(" ", text)).split())


def search_hits(rows, needle: str, limit: int, titles: dict[int, str]) -> list[dict]:
    """Rows of (id, thread_id, direction, created_at, text, host name), newest first, that
    contain `needle` (lower case, tags ignored) as search hits."""
    hits = []
    for mid, tid, direction, created, text, host in rows:
        plain = plain_text(text or "")
        at = plain.lower().find(needle)
        if at < 0:
            continue
        start = max(0, at - SNIP)
        end = at + len(needle) + SNIP
        tid = tid if tid in titles else None
        snippet = plain[start:end]
        if start:
            snippet = "…" + snippet
        if end < len(plain):
            snippet += "…"
        hits.append(
            {
                "id": mid,
                "host": host,
                "thread_id": tid,
                "thread": titles.get(tid),
                "direction": direction,
                "created_at": iso(created),
                "snippet": snippet,
            }
        )
        if len(hits) == limit:
            break
    return hits


@router.get("/hosts/{name}/search")
async def search(
    name: str,
    q: str = Query(..., max_length=200),
    limit: int = Query(50, ge=1, le=200),
    s: Session = Depends(get_db),
):
    """Messages of one assistant's chat that contain `q` (any case, tags ignored), newest first,
    in every thread and in All. `snippet`: the text around the first match. A thread that is
    gone counts as Unsorted (thread_id None)."""
    h = get_host(s, name)
    needle = " ".join(q.split()).lower()
    if not needle:
        return []
    titles = {t.id: t.title for t in s.scalars(select(Thread).where(Thread.host_id == h.id))}
    rows = s.execute(
        select(*SEARCH_COLS)
        .join(Host, Host.id == Message.host_id)
        .where(Message.host_id == h.id)
        .order_by(Message.id.desc())
    )
    return search_hits(rows, needle, limit, titles)


@router.get("/search")
async def search_all(
    q: str = Query(..., max_length=200),
    limit: int = Query(50, ge=1, le=200),
    s: Session = Depends(get_db),
):
    """Like the per-assistant search, over every assistant's messages except the hidden ones,
    newest first. Each hit names its assistant in `host`."""
    needle = " ".join(q.split()).lower()
    if not needle:
        return []
    titles = {t.id: t.title for t in s.scalars(select(Thread))}
    rows = s.execute(
        select(*SEARCH_COLS)
        .join(Host, Host.id == Message.host_id)
        .where(Host.name.not_in(hidden_hosts(s)))
        .order_by(Message.id.desc())
    )
    return search_hits(rows, needle, limit, titles)


@router.post("/hosts/{name}/messages")
async def send(name: str, body: SendIn, request: Request, s: Session = Depends(get_db)):
    """A typed message; in the Inbox, it asks the assistant to sort it (slash commands never)."""
    h = get_host(s, name)
    worker = (body.worker or "").strip() or None
    sort = not body.text.startswith("/") and not worker
    run = {"model": body.model, "effort": body.effort} if sort else None
    deliver = None
    if worker:
        deliver = (
            f"tell agent {body.agent_id}: {body.text}"
            if body.agent_id
            else f"[about agent {worker}, not running] {body.text}"
        )
    m = user_message(
        request,
        s,
        h,
        "text",
        body.text,
        body.reply_to,
        thread_id=body.thread_id,
        sort=sort,
        deliver=deliver,
        run=run,
        worker=worker,
    )
    return msg_json(m, h.name)


@router.post("/hosts/{name}/voice")
async def voice(
    name: str,
    request: Request,
    file: UploadFile = File(...),
    reply_to: int | None = Form(None),
    thread_id: int | None = Form(None),
    model: RunModel | None = Form(None),
    effort: RunEffort | None = Form(None),
    s: Session = Depends(get_db),
):
    h = get_host(s, name)
    if thread_id is not None:
        own_thread(s, h, thread_id)
    url = save_media(request, file)
    m = user_message(
        request,
        s,
        h,
        "voice",
        "",
        reply_to,
        audio_url=url,
        thread_id=thread_id,
        sort=True,
        run={"model": model, "effort": effort},
    )
    return msg_json(m, h.name)


@router.post("/hosts/{name}/photos")
async def photos(
    name: str,
    request: Request,
    files: list[UploadFile] = File(...),
    text: str = Form(""),
    reply_to: int | None = Form(None),
    thread_id: int | None = Form(None),
    model: RunModel | None = Form(None),
    effort: RunEffort | None = Form(None),
    s: Session = Depends(get_db),
):
    h = get_host(s, name)
    if thread_id is not None:
        own_thread(s, h, thread_id)
    if len(files) > MAX_PHOTOS:
        raise HTTPException(400, f"at most {MAX_PHOTOS} photos per message")
    blobs = []
    for f in files:
        ext = IMAGE_EXT.get((f.content_type or "").split(";")[0])
        if not ext:
            raise HTTPException(415, f"not a supported image: {f.content_type}")
        data = f.file.read(MAX_PHOTO_BYTES + 1)
        if len(data) > MAX_PHOTO_BYTES:
            raise HTTPException(413, "photo larger than 15 MB")
        blobs.append((ext, data))
    media: Path = request.app.state.media_dir
    urls = []
    for ext, data in blobs:
        fname = f"{uuid.uuid4().hex}.{ext}"
        (media / fname).write_bytes(data)
        urls.append(f"/media/{fname}")
    m = user_message(
        request,
        s,
        h,
        "photo",
        text.strip(),
        reply_to,
        images=urls,
        thread_id=thread_id,
        sort=True,
        run={"model": model, "effort": effort},
    )
    return msg_json(m, h.name)


@router.post("/hosts/{name}/files")
async def attach_files(
    name: str,
    request: Request,
    files: list[UploadFile] = File(...),
    text: str = Form(""),
    reply_to: int | None = Form(None),
    thread_id: int | None = Form(None),
    model: RunModel | None = Form(None),
    effort: RunEffort | None = Form(None),
    s: Session = Depends(get_db),
):
    """Files from the composer (any type); the node saves them for the assistant."""
    h = get_host(s, name)
    if thread_id is not None:
        own_thread(s, h, thread_id)
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"at most {MAX_FILES} files per message")
    blobs = [(f, read_file(f)) for f in files]
    saved = [save_file(request, f, data) for f, data in blobs]
    m = user_message(
        request,
        s,
        h,
        "file",
        text.strip(),
        reply_to,
        files=saved,
        thread_id=thread_id,
        sort=True,
        run={"model": model, "effort": effort},
    )
    return msg_json(m, h.name)


@router.get("/hosts/{name}/threads")
async def threads(name: str, s: Session = Depends(get_db)):
    return threads_json(s, get_host(s, name))


@router.post("/hosts/{name}/threads")
async def create_thread(name: str, body: ThreadIn, request: Request, s: Session = Depends(get_db)):
    """A new thread, or the existing one with this title (ignoring case)."""
    h = get_host(s, name)
    t, new = thread_by_title(s, h, body.title)
    s.commit()
    if new:
        publish_threads(request, s, h)
    return thread_json(s, h, t)


@router.put("/threads/{tid}")
async def rename_thread(tid: int, body: ThreadIn, request: Request, s: Session = Depends(get_db)):
    t = s.get(Thread, tid)
    if not t:
        raise HTTPException(404, "thread not found")
    h = s.get(Host, t.host_id)
    title = clean_title(body.title)
    if not title:
        raise HTTPException(422, "empty title")
    if is_inbox(t) and title.casefold() != t.title.casefold():
        raise HTTPException(409, "the Inbox keeps its title: messages with no topic land there")
    other = title_taken(s, h, title)
    if other and other.id != t.id:
        raise HTTPException(409, f"a thread named {other.title} already exists")
    t.title = title
    s.commit()
    publish_threads(request, s, h)
    return thread_json(s, h, t)


@router.put("/threads/{tid}/mute")
async def mute_thread(tid: int, body: ThreadMuteIn, request: Request, s: Session = Depends(get_db)):
    """Mute on every device: no push, toast or sound; messages and unread still show."""
    t = s.get(Thread, tid)
    if not t:
        raise HTTPException(404, "thread not found")
    h = s.get(Host, t.host_id)
    t.muted = body.muted
    s.commit()
    publish_threads(request, s, h)
    return thread_json(s, h, t)


def message_files(request: Request, rows: list[Message]) -> list[Path]:
    """What these messages keep on disk: voice, photos, attachments and read-aloud audio."""
    media: Path = request.app.state.media_dir
    urls = [m.audio_url for m in rows if m.audio_url]
    urls += [u for m in rows for u in m.images or []]
    urls += [f.get("url") or "" for m in rows for f in m.files or []]
    paths = [media / Path(u).name for u in urls if u.startswith("/media/")]
    # the read-aloud cache: <message id>-<voice>-<digest>.wav
    tts: Path = request.app.state.speech.dir
    ids = {str(m.id) for m in rows}
    if tts.is_dir():
        paths += [p for p in tts.iterdir() if p.name.split("-", 1)[0] in ids]
    return paths


def delete_with_messages(
    request: Request, s: Session, h: Host, t: Thread, rows: list[Message]
) -> dict:
    """The thread and its messages go, with their files and their deliveries the node has not
    picked up yet (only message commands carry an "id"). Every device drops them."""
    ids = [m.id for m in rows]
    files = message_files(request, rows)
    pending = select(Delivery).where(Delivery.host_id == h.id, Delivery.acked_at.is_(None))
    for d in s.scalars(pending):
        if d.payload.get("id") in ids:
            s.delete(d)
    for m in rows:
        s.delete(m)
    drop_pins(s, t)
    drop_checklist(s, t)
    s.delete(t)
    s.commit()
    for p in files:
        p.unlink(missing_ok=True)
    request.app.state.broker.publish(
        "messages_deleted", {"host": h.name, "thread_id": t.id, "ids": ids}
    )
    publish_threads(request, s, h)
    publish_host(request, s, h)
    return {"ok": True, "deleted": len(ids)}


@router.delete("/threads/{tid}")
async def delete_thread(
    tid: int, request: Request, messages: bool = False, s: Session = Depends(get_db)
):
    """The thread goes; its messages move to the Inbox, or with `messages=true` they are
    deleted too. The Inbox itself goes only empty or with its messages."""
    t = s.get(Thread, tid)
    if not t:
        raise HTTPException(404, "thread not found")
    h = s.get(Host, t.host_id)
    moved = list(s.scalars(select(Message).where(Message.thread_id == t.id)))
    if messages:
        return delete_with_messages(request, s, h, t, moved)
    if is_inbox(t) and moved:
        raise HTTPException(409, "the Inbox has messages: delete them with it, or move them first")
    box = None if is_inbox(t) else inbox(request, s, h)
    for m in moved:
        m.thread_id = box.id
    drop_pins(s, t)
    drop_checklist(s, t)
    s.delete(t)
    s.commit()
    for m in moved:
        publish_msg(request, m, h)
    publish_threads(request, s, h)
    return {"ok": True, "moved": len(moved)}


def delete_progress(request: Request, s: Session, h: Host, rows: list[Message]) -> dict:
    """Subagent progress rows go for good; every device drops them."""
    ids = [m.id for m in rows]
    for m in rows:
        s.delete(m)
    s.commit()
    request.app.state.broker.publish(
        "messages_deleted",
        {"host": h.name, "thread_id": rows[0].thread_id if rows else None, "ids": ids},
    )
    publish_threads(request, s, h)
    return {"ok": True, "deleted": ids}


@router.delete("/messages/{mid}")
async def delete_message(mid: int, request: Request, s: Session = Depends(get_db)):
    """One subagent progress row goes. The user's and the assistant's messages stay (409)."""
    m = s.get(Message, mid)
    if not m:
        raise HTTPException(404, "message not found")
    if not is_progress(m):
        raise HTTPException(409, "only subagent progress rows can be deleted")
    return delete_progress(request, s, s.get(Host, m.host_id), [m])


@router.delete("/threads/{tid}/workers")
async def delete_worker_rows(
    tid: int, request: Request, name: str = Query(min_length=1), s: Session = Depends(get_db)
):
    """Every progress row of one subagent (named as the agent list shows it) in the thread,
    archived ones too. Messages typed to it and the assistant's replies stay."""
    t = s.get(Thread, tid)
    if not t:
        raise HTTPException(404, "thread not found")
    q = select(Message).where(
        Message.thread_id == t.id, Message.kind == NOTICE, Message.text.startswith("⏳")
    )
    rows = [m for m in s.scalars(q) if progress_worker(m) == name.strip()]
    if not rows:
        raise HTTPException(404, "no rows of this subagent in the thread")
    return delete_progress(request, s, s.get(Host, t.host_id), rows)


@router.post("/threads/{tid}/merge")
async def merge(tid: int, body: MergeIn, request: Request, s: Session = Depends(get_db)):
    """Every message of the thread moves to thread `into`; the thread goes."""
    t = s.get(Thread, tid)
    if not t:
        raise HTTPException(404, "thread not found")
    return merge_thread(request, s, s.get(Host, t.host_id), t, body.into)


@router.get("/hosts/{name}/threads/similar")
async def similar(name: str, s: Session = Depends(get_db)):
    """Groups of the host's threads on one topic, each with a suggested common name."""
    return similar_threads(s, get_host(s, name))


@router.post("/hosts/{name}/threads/merge")
async def merge_group(
    name: str, body: MergeGroupIn, request: Request, s: Session = Depends(get_db)
):
    """Merge the picked threads into the thread named `title`: the host's thread with that title
    (one of them or another), else a new one. Every thread is checked before any moves; the
    biggest goes first, so a new thread takes its pin and note."""
    h = get_host(s, name)
    picked = [own_thread(s, h, i) for i in dict.fromkeys(body.ids)]
    target, created = thread_by_title(s, h, body.title)
    sources = [t for t in picked if t.id != target.id]
    if not sources:
        raise HTTPException(400, "nothing to merge")
    counts = dict(
        s.execute(
            select(Message.thread_id, func.count(Message.id))
            .where(Message.thread_id.in_([t.id for t in sources]))
            .group_by(Message.thread_id)
        ).all()
    )
    sources.sort(key=lambda t: (-counts.get(t.id, 0), t.id))
    merged = [t.id for t in sources]
    for t in sources:
        merge_thread(request, s, h, t, target.id)
    return {
        **thread_json(s, h, target),
        "moved": sum(counts.values()),
        "merged": merged,
        "created": created,
    }


def pin_thread_host(s: Session, tid: int) -> tuple[Host, Thread]:
    t = s.get(Thread, tid)
    if not t:
        raise HTTPException(404, "thread not found")
    return s.get(Host, t.host_id), t


@router.get("/threads/{tid}/pins")
async def pins(tid: int, s: Session = Depends(get_db)):
    """The thread's pins, in order."""
    _, t = pin_thread_host(s, tid)
    return [pin_json(p) for p in thread_pins(s, t)]


@router.post("/threads/{tid}/pins")
async def pin_add(tid: int, body: PinAddIn, request: Request, s: Session = Depends(get_db)):
    """The user pins a message of the thread or a text of their own, after the other pins."""
    h, t = pin_thread_host(s, tid)
    return add_pin(request, s, h, t, body.text, body.title, body.message_id, "user")


@router.put("/threads/{tid}/pins")
async def pin_order(tid: int, body: PinOrderIn, request: Request, s: Session = Depends(get_db)):
    """The user reorders the thread's pins."""
    h, t = pin_thread_host(s, tid)
    return order_pins(request, s, h, t, body.ids)


@router.delete("/threads/{tid}/pins")
async def pin_clear(tid: int, request: Request, s: Session = Depends(get_db)):
    h, t = pin_thread_host(s, tid)
    return clear_pins(request, s, h, t)


@router.put("/threads/{tid}/pins/{pid}")
async def pin_edit(
    tid: int, pid: int, body: PinEditIn, request: Request, s: Session = Depends(get_db)
):
    h, t = pin_thread_host(s, tid)
    return edit_pin(request, s, h, t, pid, body.text, body.title, "user")


@router.delete("/threads/{tid}/pins/{pid}")
async def pin_delete(tid: int, pid: int, request: Request, s: Session = Depends(get_db)):
    h, t = pin_thread_host(s, tid)
    return delete_pin(request, s, h, t, pid)


@router.post("/threads/{tid}/clear-summarize")
async def thread_clear_summarize(tid: int, request: Request, s: Session = Depends(get_db)):
    """Clear + summarize: the assistant writes a summary pin, then archives the older
    messages."""
    h, t = pin_thread_host(s, tid)
    return clear_summarize(request, s, h, t)


@router.post("/threads/{tid}/unarchive")
async def thread_unarchive(tid: int, request: Request, s: Session = Depends(get_db)):
    """Show the thread's archived messages again."""
    h, t = pin_thread_host(s, tid)
    return archive_messages(request, s, h, t, restore=True)


@router.post("/threads/{tid}/checklist")
async def check_add(tid: int, body: CheckAddIn, request: Request, s: Session = Depends(get_db)):
    """The user adds items to the thread's checklist; the thread comes back with it."""
    h, t = pin_thread_host(s, tid)
    return add_checks(request, s, h, t, body.texts, body.message_id, "user", body.kind)


@router.put("/threads/{tid}/checklist/{cid}")
async def check_edit(
    tid: int, cid: int, body: CheckEditIn, request: Request, s: Session = Depends(get_db)
):
    """The user ticks, unticks, dismisses, restores or rewords a checklist item."""
    h, t = pin_thread_host(s, tid)
    return edit_checks(
        request, s, h, t, [cid], body.text, body.new_status(), body.blocked, body.kind
    )


@router.post("/threads/{tid}/checklist/{cid}/work")
async def check_work(
    tid: int,
    cid: int,
    request: Request,
    body: CheckWorkIn | None = None,
    s: Session = Depends(get_db),
):
    """Work on this: the item goes in progress and the assistant gets a message in the thread,
    like one the user typed there, with the user's optional comment."""
    h, t = pin_thread_host(s, tid)
    return work_on_check(request, s, h, t, cid, body.comment if body else "")


@router.delete("/threads/{tid}/checklist")
async def check_clear(
    tid: int,
    request: Request,
    status: Literal["dismissed"] = Query(),
    s: Session = Depends(get_db),
):
    """Clear dismissed: every dismissed item of the thread goes."""
    h, t = pin_thread_host(s, tid)
    return clear_checks(request, s, h, t, status)


@router.delete("/threads/{tid}/checklist/{cid}")
async def check_delete(tid: int, cid: int, request: Request, s: Session = Depends(get_db)):
    h, t = pin_thread_host(s, tid)
    return delete_checks(request, s, h, t, [cid])


@router.put("/messages/{mid}/thread")
async def move(mid: int, body: MoveIn, request: Request, s: Session = Depends(get_db)):
    """The user moves a message with the replies in its thread (null: to the Inbox)."""
    m = s.get(Message, mid)
    if not m:
        raise HTTPException(404, "message not found")
    h = s.get(Host, m.host_id)
    t = own_thread(s, h, body.thread_id) if body.thread_id is not None else inbox(request, s, h)
    moved = move_message(s, m, t.id)
    s.commit()
    for x in moved:
        publish_msg(request, x, h)
    publish_threads(request, s, h)
    return {"moved": [x.id for x in moved]}


@router.get("/messages/{mid}/thread")
async def message_thread(mid: int, s: Session = Depends(get_db)):
    """The thread a message is in, so a link to it opens that tab."""
    m = s.get(Message, mid)
    if not m:
        raise HTTPException(404, "message not found")
    return {"thread_id": m.thread_id, "archived": m.archived_at is not None}


@router.get("/messages/{mid}/replies")
async def replies(mid: int, s: Session = Depends(get_db)):
    """The assistant's replies to a message, oldest first, with the thread each sits in ("Go to
    answer"). The node's own "may not have reached the assistant" alert is no answer."""
    m = s.get(Message, mid)
    if not m:
        raise HTTPException(404, "message not found")
    q = select(Message).where(
        Message.host_id == m.host_id,
        Message.reply_to == m.id,
        Message.direction == "out",
        Message.kind.not_in(("peer", NOTICE)),
    )
    rows = s.scalars(q.order_by(Message.id))
    alert = " may not have reached the assistant"
    return [{"id": r.id, "thread_id": r.thread_id} for r in rows if not r.text.endswith(alert)]


@router.post("/hosts/{name}/read")
async def read(name: str, body: ReadIn, request: Request, s: Session = Depends(get_db)):
    h = get_host(s, name)
    if body.last_id > h.last_read_id:
        h.last_read_id = body.last_id
        s.commit()
        publish_host(request, s, h)
    return {"ok": True}


RESTART_TTL = 120


@router.post("/hosts/{name}/control")
async def control(name: str, body: ControlIn, request: Request, s: Session = Depends(get_db)):
    h = get_host(s, name)
    if body.action in ("stop_agent", "tell_agent") and not body.agent_id:
        raise HTTPException(400, "agent_id required")
    if body.action == "stop_process" and not body.process_id:
        raise HTTPException(400, "process_id required")
    if body.action == "provider" and not body.provider:
        raise HTTPException(400, "provider required")
    payload = {
        "provider": lambda: {
            "cmd": "provider",
            "provider": body.provider,
            "ttl": RESTART_TTL,
            "at": iso(now()),
        },
        "interrupt": lambda: {"cmd": "interrupt"},
        # a node offline for longer must not restart the session when it comes back
        "restart": lambda: {"cmd": "restart", "ttl": RESTART_TTL, "at": iso(now())},
        "compact": lambda: {"cmd": "raw", "text": "/compact"},
        "stop_agent": lambda: {"cmd": "raw", "text": f"[web] stop agent {body.agent_id}"},
        "tell_agent": lambda: {
            "cmd": "raw",
            "text": f"[web] tell agent {body.agent_id}: {body.text or ''}",
        },
        "stop_process": lambda: {"cmd": "raw", "text": f"[web] stop process {body.process_id}"},
        "raw": lambda: {"cmd": "raw", "text": body.text or ""},
    }[body.action]()
    d = enqueue(request, s, h, payload)
    return {"ok": True, "delivery": d.id}


@router.put("/hosts/{name}/commands")
async def put_commands(name: str, body: Commands, request: Request, s: Session = Depends(get_db)):
    """Saved on the hub right away and sent to the node, which writes its commands file."""
    h = get_host(s, name)
    cmds = [c.model_dump() for c in body.commands]
    h.commands = cmds
    s.commit()
    enqueue(request, s, h, {"cmd": "set_commands", "commands": cmds})
    publish_host(request, s, h)
    return {"commands": cmds}


@router.post("/hosts/{name}/commands/{cmd}/run")
async def run_command(
    name: str, cmd: str, body: RunIn, request: Request, s: Session = Depends(get_db)
):
    h = get_host(s, name)
    c = next((c for c in h.commands or [] if c["name"] == cmd), None)
    if not c:
        raise HTTPException(404, f"unknown command {cmd}")
    if c.get("action") == "interrupt":
        enqueue(request, s, h, {"cmd": "interrupt"})
        return {"ok": True}
    if c.get("action") == "compact":
        enqueue(request, s, h, {"cmd": "raw", "text": "/compact"})
        return {"ok": True}
    text = (c.get("text") or f"/{cmd}") + (f" {body.args.strip()}" if body.args else "")
    return msg_json(user_message(request, s, h, "text", text), h.name)


def status_item(h: Host, index: int, text: str) -> tuple[list, dict]:
    """The waiting item the user saw: still in the current status."""
    items = list(h.status_waiting or [])
    item = items[index] if index < len(items) else None
    if not item or item["text"] != text:
        raise HTTPException(409, "status changed, reload")
    return items, item


def open_item(h: Host, index: int, text: str) -> tuple[list, dict]:
    """The waiting item the user saw: still in the current status and not answered yet."""
    items, item = status_item(h, index, text)
    if item.get("answer") or item.get("reply"):
        raise HTTPException(409, "already answered")
    return items, item


@router.post("/hosts/{name}/status/tap")
async def status_tap(name: str, body: StatusTapIn, request: Request, s: Session = Depends(get_db)):
    """A button on a "Waiting on you" item: sent to the assistant like a message button,
    with the item text so it knows which item the tap is about."""
    h = get_host(s, name)
    items, item = open_item(h, body.item, body.text)
    if body.label not in item["buttons"]:
        raise HTTPException(400, "invalid choice")
    items[body.item] = {**item, "answer": body.label}
    h.status_waiting = items
    s.commit()
    publish_host(request, s, h)
    sent = user_message(request, s, h, "status", f"{body.label} [re: {item['text']}]")
    return msg_json(sent, h.name)


@router.post("/hosts/{name}/status/reply")
async def status_reply(
    name: str, body: StatusReplyIn, request: Request, s: Session = Depends(get_db)
):
    """A typed reply to a "Waiting on you" item: free text, locks the item like a tap."""
    h = get_host(s, name)
    items, item = open_item(h, body.item, body.text)
    reply = " ".join(body.reply.split())
    if not reply:
        raise HTTPException(422, "empty reply")
    items[body.item] = {**item, "reply": reply}
    h.status_waiting = items
    s.commit()
    publish_host(request, s, h)
    sent = user_message(request, s, h, "status_reply", f"{reply} [re: {item['text']}]")
    return msg_json(sent, h.name)


@router.post("/hosts/{name}/status/dismiss")
async def status_dismiss(
    name: str, body: StatusDismissIn, request: Request, s: Session = Depends(get_db)
):
    """The x on a "Waiting on you" item: hidden on every device, also when the assistant resends
    it, and the assistant is told so it drops the item from its status."""
    h = get_host(s, name)
    items, item = status_item(h, body.item, body.text)
    if item.get("dismissed"):
        raise HTTPException(409, "already dismissed")
    items[body.item] = {**item, "dismissed": True}
    h.status_waiting = items
    s.commit()
    publish_host(request, s, h)
    ref = f" (#{item['ref']})" if item.get("ref") else ""
    sent = user_message(request, s, h, "dismiss", f"dismissed [re: {item['text']}]{ref}")
    return msg_json(sent, h.name)


def open_msg_item(s: Session, mid: int, index: int, text: str) -> tuple[Message, list, dict]:
    """An item inside an assistant message, still open, as the user saw it."""
    m = s.get(Message, mid)
    if not m or m.direction != "out":
        raise HTTPException(404, "message not found")
    items = list(m.items or [])
    item = items[index] if index < len(items) else None
    if not item or item["text"] != text:
        raise HTTPException(409, "item not found, reload")
    if item.get("answer") or item.get("reply"):
        raise HTTPException(409, "already answered")
    return m, items, item


def close_when_all_answered(request: Request, s: Session, m: Message, h: Host) -> None:
    if all(i.get("answer") or i.get("reply") for i in m.items or []):
        close_action(request, s, m, h)


@router.post("/messages/{mid}/items/tap")
async def item_tap(mid: int, body: StatusTapIn, request: Request, s: Session = Depends(get_db)):
    """A button on an item inside a message: a reply to the message showing the label; the
    assistant also gets the item text, like a status tap."""
    m, items, item = open_msg_item(s, mid, body.item, body.text)
    if body.label not in item["buttons"]:
        raise HTTPException(400, "invalid choice")
    items[body.item] = {**item, "answer": body.label}
    m.items = items
    h = s.get(Host, m.host_id)
    s.commit()
    publish_msg(request, m, h)
    line = f"{body.label} [re: {item['text']}]"
    sent = user_message(
        request, s, h, "item", body.label, m.id, thread_id=m.thread_id, deliver=line
    )
    close_when_all_answered(request, s, m, h)
    return {"message": msg_json(m, h.name), "sent": msg_json(sent, h.name)}


@router.post("/messages/{mid}/items/reply")
async def item_reply(mid: int, body: StatusReplyIn, request: Request, s: Session = Depends(get_db)):
    """A typed reply to an item with a text box: locks the item like a tap."""
    m, items, item = open_msg_item(s, mid, body.item, body.text)
    if not item.get("input"):
        raise HTTPException(400, "item takes no reply")
    reply = " ".join(body.reply.split())
    if not reply:
        raise HTTPException(422, "empty reply")
    items[body.item] = {**item, "reply": reply}
    m.items = items
    h = s.get(Host, m.host_id)
    s.commit()
    publish_msg(request, m, h)
    line = f"{reply} [re: {item['text']}]"
    sent = user_message(
        request, s, h, "item_reply", reply, m.id, thread_id=m.thread_id, deliver=line
    )
    close_when_all_answered(request, s, m, h)
    return {"message": msg_json(m, h.name), "sent": msg_json(sent, h.name)}


@router.put("/hosts/{name}/prefs")
async def put_prefs(name: str, body: PrefsIn, request: Request, s: Session = Depends(get_db)):
    h = get_host(s, name)
    h.prefs = {**(h.prefs or {}), **body.model_dump(exclude_none=True)}
    s.commit()
    enqueue(request, s, h, {"cmd": "prefs", "prefs": h.prefs})
    publish_host(request, s, h)
    return h.prefs


@router.put("/hosts/{name}/display-name")
async def put_display_name(
    name: str, body: RenameIn, request: Request, s: Session = Depends(get_db)
):
    """Rename an assistant in the app only; the name (routing, hub-send, peers) stays. Empty
    resets to the name."""
    h = get_host(s, name)
    h.display_name = body.display_name.strip() or None
    s.commit()
    publish_host(request, s, h)
    return {"display_name": h.display_name}


@router.delete("/hosts/{name}")
async def delete_host(
    name: str, request: Request, force: bool = False, s: Session = Depends(get_db)
):
    """Remove an assistant from the hub: its messages, threads, pins, checklists, secrets and
    queued commands go, its node token is revoked and the node API refuses the name until a new
    enroll for it is approved. An online host needs force (the app asks twice)."""
    h = get_host(s, name)
    broker = request.app.state.broker
    if host_json(s, broker, h)["online"] and not force:
        raise HTTPException(409, f"{name} is online: confirm again to remove it")
    counts = remove_host(s, h)
    auth.log.warning(
        "host %s removed by %s: %s", name, auth.who(request.headers, request.client), counts
    )
    broker.wake(name)
    broker.publish("host_removed", {"host": name})
    broker.publish("hidden", {"hosts": hidden_hosts(s)})
    return {"ok": True, **counts}


@router.post("/messages/{mid}/answer")
async def answer(mid: int, body: AnswerIn, request: Request, s: Session = Depends(get_db)):
    m = s.get(Message, mid)
    if not m or m.direction != "out":
        raise HTTPException(404, "message not found")
    if m.answer:
        raise HTTPException(409, "already answered")
    if body.type == "button":
        labels = [b for row in m.buttons or [] for b in row]
        if body.value not in labels:
            raise HTTPException(400, "unknown button")
        text = str(body.value)
    elif body.type == "form":
        if not m.form or not isinstance(body.value, dict):
            raise HTTPException(400, "not a form")
        text = json.dumps(body.value, ensure_ascii=False, separators=(",", ":"))
    elif body.type == "openui":
        # a tap on an OpenUI card or Button: its action text, reaching the assistant as a button
        text = tap_text(body.value) if isinstance(body.value, str) else ""
        if not text or len(body.value) > TAP_MAX * 2:
            raise HTTPException(400, "invalid action")
        if text not in openui_strings(m.html or render(m.text or "")):
            raise HTTPException(400, "unknown action")
    else:
        if not m.select or not isinstance(body.value, list):
            raise HTTPException(400, "not a selection")
        text = ", ".join(map(str, body.value))
    h = s.get(Host, m.host_id)
    m.answer = {"type": body.type, "value": text if body.type == "openui" else body.value}
    s.commit()
    publish_msg(request, m, h)
    kind = "button" if body.type == "openui" else body.type
    sent = user_message(request, s, h, kind, text, reply_to=m.id, thread_id=m.thread_id)
    return {"message": msg_json(m, h.name), "sent": msg_json(sent, h.name)}


@router.post("/messages/{mid}/done")
async def action_done(mid: int, request: Request, s: Session = Depends(get_db)):
    """An action message opened (alerts without buttons) or dismissed in the "Needs you" bell:
    it leaves the bell on every device. Its buttons stay answerable in the chat."""
    m = s.get(Message, mid)
    if not m or m.direction != "out" or not m.action:
        raise HTTPException(404, "action not found")
    h = s.get(Host, m.host_id)
    close_action(request, s, m, h)
    return msg_json(m, h.name)


@router.post("/messages/{mid}/speech")
async def speech(mid: int, request: Request, s: Session = Depends(get_db)):
    """The message read aloud by Gemini in the hub-wide voice, as WAV (cached on disk).
    409: no key (the app falls back to the browser's voice), 422: nothing to read."""
    m = s.get(Message, mid)
    if not m:
        raise HTTPException(404, "message not found")
    try:
        path = await request.app.state.speech.audio(m.id, m.html or m.text, get_voice(s))
    except TTSError as e:
        raise HTTPException(e.status, e.detail) from None
    return FileResponse(path, media_type="audio/wav")


def links_json(s: Session) -> list[dict]:
    rows = s.scalars(select(Link).order_by(Link.position, Link.id))
    return [{"name": r.name, "url": r.url, "icon": r.icon} for r in rows]


@router.get("/links")
async def get_links(s: Session = Depends(get_db)):
    return links_json(s)


@router.put("/links")
async def put_links(body: Links, request: Request, s: Session = Depends(get_db)):
    """Replace the whole list; order in the body is the display order."""
    s.query(Link).delete()
    for i, link in enumerate(body.links):
        s.add(Link(name=link.name.strip(), url=link.url, icon=link.icon or "globe", position=i))
    s.commit()
    links = links_json(s)
    request.app.state.broker.publish("links", {"links": links})
    return links


@router.get("/hosts/{name}/settings/effort")
async def get_effort_levels(name: str, s: Session = Depends(get_db)):
    return get_effort(get_host(s, name))


@router.put("/hosts/{name}/settings/effort")
async def put_effort(name: str, body: EffortIn, request: Request, s: Session = Depends(get_db)):
    """This host's levels: stored, then queued to its node unless it already has them."""
    h = get_host(s, name)
    current = get_effort(h)
    levels = {k: getattr(body, k) or current[k] for k in ("main", "agents", "max_agents")}
    for key in ("codex", "claude", "copilot"):
        if (models := getattr(body, key)) is not None:
            levels[key] = models.model_dump()
        elif current.get(key):
            levels[key] = current[key]
    h.effort = levels
    s.commit()
    effort = get_effort(h)
    queued = queue_effort(request, s, h, effort, drift=True)
    publish_host(request, s, h)
    return {**effort, "queued": queued}


@router.get("/settings/msgmenu")
async def get_msgmenu(s: Session = Depends(get_db)):
    row = s.get(Setting, "msgmenu")
    return row.value if row else {"items": []}


@router.put("/settings/msgmenu")
async def put_msgmenu(body: MessageMenuIn, request: Request, s: Session = Depends(get_db)):
    """Hub-wide, so every device shows the same menu; later duplicates of an action are dropped."""
    items: dict[str, bool] = {}
    for item in body.items:
        items.setdefault(item.action, item.on)
    value = {"items": [{"action": a, "on": on} for a, on in items.items()]}
    row = s.get(Setting, "msgmenu")
    if row:
        row.value = value
    else:
        s.add(Setting(key="msgmenu", value=value))
    s.commit()
    request.app.state.broker.publish("msgmenu", value)
    return value


@router.get("/events")
async def events(request: Request):
    broker = request.app.state.broker
    session = request.state.session  # token hash, set by the PIN lock

    async def stream():
        q = broker.subscribe()
        checked = time.monotonic()
        try:
            yield "retry: 2000\n\n"
            while True:
                try:
                    event, data = await asyncio.wait_for(q.get(), timeout=15)
                    yield sse(event, data)
                except TimeoutError:
                    yield ": ping\n\n"
                if await request.is_disconnected():
                    break
                # a locked, expired or signed-out device stops getting events
                if time.monotonic() - checked > SESSION_RECHECK:
                    checked = time.monotonic()
                    with request.app.state.Session() as s:
                        if not check_session(s, session)[0]:
                            break
        finally:
            broker.unsubscribe(q)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
