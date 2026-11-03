"""Telegram-style HTML (or plain text with light markdown) to safe HTML."""

import html
import re

import nh3

TAGS = {
    "b",
    "strong",
    "i",
    "em",
    "u",
    "ins",
    "s",
    "strike",
    "del",
    "code",
    "pre",
    "blockquote",
    "a",
    "br",
    "span",
    "mark",
    "tg-spoiler",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
}
HTML_HINT = re.compile(
    r"</?(b|strong|i|em|u|s|code|pre|blockquote|a|br|span|mark|tg-spoiler|table|tr|td|th|ul|ol|li|p)\b"
    r"[^>]*>",
    re.I,
)
# colored highlights: <span> colors the text, <mark> tints the background, a cell gets either;
# a fixed set, so a message can never borrow the app's own classes (overlays, layout rows)
TONES = {"good", "bad", "warn", "info"}
CLASSES = {"span": TONES, "mark": TONES, "td": TONES | {"best", "l"}, "th": TONES | {"best", "l"}}
# whitespace between table tags would show as blank lines under `white-space: pre-wrap`
TABLE_TAG = r"</?(?:table|thead|tbody|tr|th|td)\b"
TABLE_GAP = re.compile(rf"({TABLE_TAG}[^>]*>)\s+(?={TABLE_TAG})", re.I)
# a table is a block, so one newline on each side already breaks the line
TABLE_EDGE = re.compile(r"\n(?=<table\b)|(?<=</table>)\n", re.I)
# lists and paragraphs are not in TAGS: the sanitizer would drop them and run the text together
BLOCK_TAG = re.compile(r"\s*<(/?)(ul|ol|li|p)\b[^>]*>\s*", re.I)
# plain-text views: a block end is a line break and a cell end a space, so words stay apart
BREAK = re.compile(r"<br\s*/?>|</?(?:p|li|tr|table|blockquote|pre|div)\b[^>]*>", re.I)
CELL = re.compile(r"</t[dh]>", re.I)


def markdownish(text: str) -> str:
    out = html.escape(text, quote=False)
    out = re.sub(
        r"```(?:\w+\n)?(.*?)```",
        lambda m: f"<pre>{m.group(1).strip(chr(10))}</pre>",
        out,
        flags=re.S,
    )
    out = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', out)
    return out


def blocks_to_lines(text: str) -> str:
    """<ul>/<ol>/<p> as Telegram-style lines ("• a", "1. b", nested ones indented)."""
    if not BLOCK_TAG.search(text):
        return text
    lists: list[int] = []  # per open list: 0 for <ul>, else the next <ol> number

    def tag(m: re.Match) -> str:
        close, name = m.group(1), m.group(2).lower()
        if name == "p":
            return "\n" if close else ""
        if name == "li":
            if close:
                return ""
            indent = "  " * max(len(lists) - 1, 0)
            if lists and lists[-1]:
                n = lists[-1]
                lists[-1] += 1
                return f"\n{indent}{n}. "
            return f"\n{indent}• "
        if close:
            if lists:
                lists.pop()
            return "" if lists else "\n"
        lists.append(1 if name == "ol" else 0)
        return ""

    return BLOCK_TAG.sub(tag, text).strip()


def render(text: str) -> str:
    raw = (
        TABLE_EDGE.sub("", TABLE_GAP.sub(r"\1", blocks_to_lines(text)))
        if HTML_HINT.search(text)
        else markdownish(text)
    )
    return nh3.clean(
        raw,
        tags=TAGS,
        attributes={"a": {"href"}},
        allowed_classes=CLASSES,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer nofollow",
        set_tag_attribute_values={"a": {"target": "_blank"}},
    )


def plain(html_text: str) -> str:
    text = CELL.sub(" ", BREAK.sub("\n", html_text))
    return html.unescape(re.sub(r"<[^>]+>", "", text))


SOURCE_PRE = re.compile(r"<pre\b[^>]*>(?:\s*<code\b[^>]*>)?(.*?)(?:</code>\s*)?</pre>", re.S | re.I)
SOURCE_CODE = re.compile(r"<code\b[^>]*>(.*?)</code>", re.S | re.I)
SOURCE_BOLD = re.compile(r"<(b|strong)\b[^>]*>(.*?)</\1>", re.S | re.I)
SOURCE_LINK = re.compile(r'<a\b[^>]*\bhref="(https?://[^"]+)"[^>]*>(.*?)</a>', re.S | re.I)


def source(html_text: str) -> str:
    """Message HTML as light markdown that render() turns back into the same look: <pre> as a
    ``` block, <code> as `x`, bold as **x**, a link as [text](url) (a bare url when the text is
    the url), line breaks kept; other tags go. A pinned message stays easy to edit."""

    def link(m: re.Match) -> str:
        url, text = html.unescape(m.group(1)), plain(m.group(2)).strip()
        return url if text in ("", url) else f"[{text}]({url})"

    def bold(m: re.Match) -> str:
        # ** only works within a line
        inner = plain(m.group(2))
        return f"**{m.group(2)}**" if inner.strip() and "\n" not in inner else m.group(2)

    out = SOURCE_PRE.sub(lambda m: "```\n" + m.group(1).strip("\n") + "\n```", html_text)
    out = SOURCE_CODE.sub(r"`\1`", out)
    out = SOURCE_LINK.sub(link, out)
    out = SOURCE_BOLD.sub(bold, out)
    return plain(out)


def push_text(html_text: str) -> str:
    """Plain text for a push body, without quoted parts (the user's own words)."""
    text = re.sub(r"<blockquote\b.*?</blockquote>", " ", html_text, flags=re.S | re.I)
    return " ".join(plain(text).split())
