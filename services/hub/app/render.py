"""Telegram-style HTML (or plain text with light markdown) to safe HTML."""

import html
import json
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
CLASSES = {
    "span": TONES,
    "mark": TONES,
    "td": TONES | {"best", "l"},
    "th": TONES | {"best", "l"},
    # an OpenUI Lang program the UI may draw as components (plain text, never run)
    "pre": {"openui"},
}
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
# markdown pipe tables: a header row, a |---|:--:| separator row, then body rows
PRE_PART = re.compile(r"(<pre\b.*?</pre>)", re.S | re.I)
LINE_END = re.compile(r"(\n|<br\s*/?>)", re.I)
PIPE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
NUMBER = re.compile(r"^[~≈<>±+\-−$€£]*\s*[\d.,]+\s*[%kKmMbBx×hds]?$|^[-–—]$|^$")
# an agent's "a\nb" in a double-quoted shell argument arrives as a backslash and an n, not a
# line break; code (<pre>, <code>, backticks) keeps it, since there it may be meant literally
CODE_PART = re.compile(r"(<pre\b.*?</pre>|<code\b.*?</code>|```.*?```|`[^`\n]*`)", re.S | re.I)
ESCAPED_NL = re.compile(r"(?<!\\)\\n")


def real_newlines(text: str) -> str:
    """Literal "\\n" outside code as a real line break."""
    if "\\n" not in text:
        return text
    parts = CODE_PART.split(text)
    for k in range(0, len(parts), 2):
        parts[k] = ESCAPED_NL.sub("\n", parts[k])
    return "".join(parts)


def markdownish(text: str) -> str:
    out = html.escape(text, quote=False)
    out = re.sub(
        r"```(\w+\n)?(.*?)```",
        lambda m: ('<pre class="openui">' if m.group(1) == "openui\n" else "<pre>")
        + f"{m.group(2).strip(chr(10))}</pre>",
        out,
        flags=re.S,
    )
    out = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', out)
    return out


def pipe_cells(line: str) -> list[str]:
    line = line.strip()
    line = line[1:] if line.startswith("|") else line
    line = line[:-1] if line.endswith("|") and not line.endswith("\\|") else line
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)]


def pipe_table(head: str, sep: str, body: list[str]) -> str:
    """One markdown pipe table as <table>: the label column and text columns align left
    (class "l"), number columns right; `:--` / `--:` in the separator row decide when given."""
    names = pipe_cells(head)
    n = len(names)
    rows = [(pipe_cells(r) + [""] * n)[:n] for r in body]
    left = []
    for i, spec in enumerate((pipe_cells(sep) + ["---"] * n)[:n]):
        if spec.endswith(":") and not spec.startswith(":"):
            left.append(False)
        elif spec.startswith(":") and not spec.endswith(":"):
            left.append(True)
        else:
            left.append(any(not NUMBER.match(re.sub(r"<[^>]+>", "", r[i])) for r in rows))

    def tr(cells: list[str], tag: str) -> str:
        return (
            "<tr>"
            + "".join(
                f'<{tag} class="l">{c}</{tag}>' if i and left[i] else f"<{tag}>{c}</{tag}>"
                for i, c in enumerate(cells)
            )
            + "</tr>"
        )

    body_html = "".join(tr(r, "td") for r in rows)
    return f"<table><thead>{tr(names, 'th')}</thead><tbody>{body_html}</tbody></table>"


def pipe_tables(text: str) -> str:
    """Markdown pipe tables outside <pre> as <table>."""
    if "|" not in text:
        return text
    parts = PRE_PART.split(text)
    for k in range(0, len(parts), 2):
        # rows may end in <br> too (an HTML question written on one line)
        pieces = LINE_END.split(parts[k])
        lines, ends = pieces[::2], pieces[1::2] + [""]
        out: list[str] = []
        i = 0
        while i < len(lines):
            if "|" in lines[i] and i + 1 < len(lines) and PIPE_SEP.match(lines[i + 1]):
                j = i + 2
                while j < len(lines) and "|" in lines[j] and lines[j].strip():
                    j += 1
                if out:
                    out[-1] = "\n"
                out += [pipe_table(lines[i], lines[i + 1], lines[i + 2 : j]), ends[j - 1] and "\n"]
                i = j
            else:
                out += [lines[i], ends[i]]
                i += 1
        parts[k] = "".join(out)
    return "".join(parts)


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
    raw = blocks_to_lines(text) if HTML_HINT.search(text) else markdownish(text)
    raw = TABLE_EDGE.sub("", TABLE_GAP.sub(r"\1", pipe_tables(raw)))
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


OPENUI_PRE = re.compile(r'<pre class="openui">(.*?)</pre>', re.S)
OPENUI_STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
TAP_MAX = 200


def tap_text(text: str) -> str:
    """An OpenUI tap's action as sent: whitespace collapsed, at most TAP_MAX chars."""
    return " ".join(text.split())[:TAP_MAX]


def openui_strings(safe_html: str) -> set[str]:
    """Every string literal of the message's OpenUI blocks, as tap texts: a tap on a card or
    Button can only send text the message itself holds."""
    found = set()
    for block in OPENUI_PRE.findall(safe_html or ""):
        for lit in OPENUI_STRING.findall(html.unescape(block)):
            try:
                found.add(tap_text(json.loads(f'"{lit}"')))
            except ValueError:
                continue
    return found
