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
    "tg-spoiler",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
}
HTML_HINT = re.compile(
    r"</?(b|strong|i|em|u|s|code|pre|blockquote|a|br|tg-spoiler|table|tr|td|th)\b[^>]*>", re.I
)
# whitespace between table tags would show as blank lines under `white-space: pre-wrap`
TABLE_TAG = r"</?(?:table|thead|tbody|tr|th|td)\b"
TABLE_GAP = re.compile(rf"({TABLE_TAG}[^>]*>)\s+(?={TABLE_TAG})", re.I)
# a table is a block, so one newline on each side already breaks the line
TABLE_EDGE = re.compile(r"\n(?=<table\b)|(?<=</table>)\n", re.I)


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


def render(text: str) -> str:
    raw = (
        TABLE_EDGE.sub("", TABLE_GAP.sub(r"\1", text))
        if HTML_HINT.search(text)
        else markdownish(text)
    )
    return nh3.clean(
        raw,
        tags=TAGS,
        attributes={
            "a": {"href"},
            "code": {"class"},
            "span": {"class"},
            "td": {"class"},
            "th": {"class"},
        },
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer nofollow",
        set_tag_attribute_values={"a": {"target": "_blank"}},
    )


def plain(html_text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", html_text))


def push_text(html_text: str) -> str:
    """Plain text for a push body, without quoted parts (the user's own words)."""
    text = re.sub(r"<blockquote\b.*?</blockquote>", " ", html_text, flags=re.S | re.I)
    return " ".join(plain(text).split())
