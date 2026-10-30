"""Lines injected into the assistant, and text prepared for speech."""

import html
import re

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


def one_line(text: str) -> str:
    """The prompt submits on newline, so multi-line input is joined with a visible marker.

    Control characters (Escape, Ctrl-C, Ctrl-U, ...) are dropped: tmux send-keys -l would deliver
    them as key presses. Tabs become spaces."""
    lines = (CONTROL.sub("", line.replace("\t", " ")).strip() for line in text.splitlines())
    return " ↵ ".join(line for line in lines if line)


def thread_tag(p: dict) -> str:
    """`[thread t3: Tax return] ` for a message in a thread; for an unsorted one the assistant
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


def format_inbound(p: dict) -> str:
    """`[#w<id>] [thread ...] [kind] text [reply to #w<N>: ...]` (without the `[web] ` prefix)."""
    kind = TAGS.get(p.get("kind", "text"), "")
    line = f"[#w{p['id']}] {thread_tag(p)}{kind}{one_line(p.get('text') or '')}"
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
