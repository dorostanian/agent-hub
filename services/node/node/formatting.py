"""Lines injected into the assistant, and text prepared for speech."""

import html
import re
from datetime import date, datetime

TAGS = {
    "button": "[button] ",
    "form": "[form] ",
    "select": "[select] ",
    "voice": "[voice] ",
    "photo": "[photo] ",
    "file": "[file] ",
    "status": "[status] [button] ",  # a button on a pinned-status "Waiting on you" item
    "status_reply": "[status] [reply] ",  # typed reply to such an item
    "item": "[item] [button] ",  # a button on an item inside a message (hub-notify --items)
    "item_reply": "[item] [reply] ",  # typed reply to such an item
    "dismiss": "[status] ",  # "dismissed [re: <item text>] (#ref)": the x on a status item
}


CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f]")
# thread context (2026-10-30): at most this many characters of note plus messages
CONTEXT_CHARS = 1500
# each pin's text in a thread recap, at most (hub-thread pin t<id> prints them in full)
PIN_RECAP = 200
# typed after /compact (node and assistant-compact), so the summary keeps the threads apart
COMPACT_HINT = (
    "Keep one line per active hub thread: t<id> <title>: decisions, open items, next step."
)


def one_line(text: str) -> str:
    """The prompt submits on newline, so multi-line input is joined with a visible marker.

    Control characters (Escape, Ctrl-C, Ctrl-U, ...) are dropped: tmux send-keys -l would deliver
    them as key presses. Tabs become spaces."""
    lines = (CONTROL.sub("", line.replace("\t", " ")).strip() for line in text.splitlines())
    return " ↵ ".join(line for line in lines if line)


def thread_tag(p: dict) -> str:
    """`[thread t3: Tax return] ` for a message in a thread; for one in the Inbox the assistant
    should sort, the threads to pick from: `[unsorted: t5 Hub threads | t3 Tax return] `
    (`[unsorted] ` while there are none). Nothing for taps, commands and older hubs."""
    if t := p.get("thread"):
        return f"[thread t{t['id']}: {one_line(t['title'])}] "
    threads = p.get("threads")
    if threads is None:
        return ""
    if not threads:
        return "[unsorted] "
    picks = " | ".join(f"t{t['id']} {one_line(t['title'])}" for t in threads)
    return f"[unsorted: {picks}] "


def stamp(at: str | None, today: date | None = None) -> str:
    """`09:58` today, `10-28 09:58` before (local time) for a hub UTC time."""
    try:
        t = datetime.fromisoformat((at or "").replace("Z", "+00:00")).astimezone()
    except ValueError:
        return "?"
    return t.strftime("%H:%M" if t.date() == (today or date.today()) else "%m-%d %H:%M")


def pin_line(n: int, pin: dict, limit: int = PIN_RECAP) -> str:
    """`pin 2 (Title): text` on one line, the text cut to `limit` characters."""
    title = f" ({one_line(pin['title'])})" if pin.get("title") else ""
    text = one_line(pin.get("text") or "")
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return f"pin {n}{title}: {text}"


def context_lines(ctx: dict, today: date | None = None) -> list[str]:
    """`pin 1 (Title): ...` per pin, `note: ...`, `todo: c12 a; c15 b` (open checklist items,
    each `c<id> text` from the hub), `doing: c16 a` (items the user asked to work on, not ticked
    yet), then
    `me|you hh:mm: text` per message, oldest first (me = the user, you = the assistant). The
    oldest messages are left out while the lines exceed CONTEXT_CHARS."""
    note = [pin_line(i, p) for i, p in enumerate(ctx.get("pins") or [], 1)]
    note += [f"note: {one_line(ctx['note'])}"] if ctx.get("note") else []
    todo = "; ".join(one_line(x) for x in ctx.get("checklist") or [])
    note += [f"todo: {todo}"] if todo else []
    doing = "; ".join(one_line(x) for x in ctx.get("working") or [])
    note += [f"doing: {doing}"] if doing else []
    msgs = []
    for m in ctx.get("messages") or []:
        who = "me" if m.get("direction") == "in" else "you"
        if m.get("peer"):
            who = f"peer {m['peer']}"
        kind = f"[{m['kind']}] " if m.get("kind") not in ("text", "peer", None) else ""
        msgs.append(f"{who} {stamp(m.get('created_at'), today)}: {kind}{one_line(m['text'])}")
    while msgs and sum(len(x) + 3 for x in note + msgs) > CONTEXT_CHARS:
        msgs.pop(0)
    return note + msgs


def context_tag(tid: int, body: str) -> str:
    """`[context t3: note: ... ↵ me 09:58: ...] `, or with a file: `[context t3: read <path>] `."""
    return f"[context t{tid}: {body}] "


def run_tags(p: dict) -> str:
    """`[model opus] [effort high] ` for a typed message with the composer's picks."""
    run = p.get("run") or {}
    return "".join(f"[{k} {run[k]}] " for k in ("model", "effort") if run.get(k))


def format_inbound(p: dict) -> str:
    """`[#w<id>] [model X] [effort Y] [thread ...] [context ...] [kind] text [reply to #w<N>: ...]`
    (without the `[web] ` prefix). `context`: the thread's context tag, when the node added one.
    The run tags come first so a bracketed title or context never hides them."""
    kind = TAGS.get(p.get("kind", "text"), "")
    text = one_line(p.get("text") or "")
    line = f"[#w{p['id']}] {run_tags(p)}{thread_tag(p)}{p.get('context') or ''}{kind}{text}"
    if p.get("reply_to"):
        line += f" [reply to #w{p['reply_to']}: {one_line(p.get('reply_text') or '')[:300]}]"
    return line


def format_photo(p: dict, paths: list[str], kind: str = "photo") -> str:
    """`[#w<id>] [photo] <abs path> [<abs path> ...] <caption>`: paths first, caption last.
    Files from the composer use the same line with `[file]`."""
    return format_inbound({**p, "kind": kind, "text": " ".join([*paths, p.get("text") or ""])})


def speakable(text: str, limit: int = 3000) -> str:
    text = re.sub(r"<blockquote>.*?</blockquote>", "", text, flags=re.S)
    text = re.sub(r"<pre>.*?</pre>", "", text, flags=re.S)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("•", "\n")
    text = re.sub(r"[\U0001F000-\U0001FFFF☀-➿️‍]", "", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()[:limit]
