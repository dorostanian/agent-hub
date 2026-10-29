"""The assistant's knowledge: its memory directory, one markdown file per fact (frontmatter
`name`, `description`, `metadata.type`) plus a `MEMORY.md` index with one line per fact
(`- [Title](file.md) — hook`).

Only this host reads and writes these files. Changes come two ways:
- the user asks the assistant in chat: `hub-knowledge set|rm` applies them right away;
- the app's Settings tab: the change is kept here as a proposal and applied only after the
  user confirms it in chat (`hub-knowledge apply <id>`).

Every write keeps the index in sync. A delete moves the file to `.trash/` in the memory dir.
"""

import difflib
import hashlib
import json
import os
import re
import secrets
import tempfile
from datetime import UTC, datetime
from pathlib import Path

INDEX = "MEMORY.md"
TRASH = ".trash"
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.md$")
TYPE = re.compile(r"^[a-z][a-z0-9_-]{0,30}$")
PROPOSAL = re.compile(r"^k[0-9a-f]{6}$")
MAX_FACT_BYTES = 32 * 1024
# fact texts in one listing; past it a fact is listed without its text
TEXT_BUDGET = 768 * 1024
MAX_FACTS = 500
# one-line fields and their max length
LIMITS = {"name": 100, "description": 1000, "title": 100, "hook": 300, "section": 100}
KEY = re.compile(r"^(?P<indent> *)(?P<key>[A-Za-z_][\w-]*):(?:\s+(?P<value>.*))?$")
INDEX_LINE = re.compile(
    r"^- \[(?P<title>[^\]]*)\]\((?P<file>[^)\s]+)\)(?:\s+[—–-]+\s+(?P<hook>.*?))?\s*$"
)
PLAIN = re.compile(r"^[A-Za-z][A-Za-z0-9._-]*$")
YAML_WORDS = {"true", "false", "yes", "no", "on", "off", "null"}


class KnowledgeError(ValueError):
    """A change that cannot be made; the message says why."""


def project_key(cwd: str) -> str:
    """How the agent CLI names a project's folder: every non-alphanumeric char becomes '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def default_dir(cwd: str) -> Path:
    """The agent CLI's memory directory for a session started in `cwd`."""
    cwd = os.path.abspath(os.path.expanduser(cwd))
    return Path.home() / ".claude" / "projects" / project_key(cwd) / "memory"


def stamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def digest(text: str | None) -> str | None:
    return hashlib.sha256(text.encode()).hexdigest()[:16] if text is not None else None


def read(path: Path) -> str | None:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return None


def write(path: Path, text: str, mode: int = 0o644) -> None:
    """Atomic: a temp file in the same folder, then rename. An existing file keeps its mode."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".kn-", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, path.stat().st_mode & 0o777 if path.exists() else mode)
    os.replace(tmp, path)


def fact_path(d: Path, file) -> Path:
    """A fact file directly inside the memory dir: `name.md`, no paths, never the index."""
    if not isinstance(file, str) or not FILE.match(file) or file == INDEX:
        raise KnowledgeError(f"invalid fact file {file!r}: use a name like some-fact.md")
    path = d / file
    if path.is_symlink() or path.resolve().parent != d.resolve():
        raise KnowledgeError(f"{file} is not a plain file in the memory directory")
    return path


# frontmatter: a few keys edited line by line, everything else kept as is


def split(text: str) -> tuple[list[str], str]:
    """(frontmatter lines without the --- fences, body)."""
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return lines[1:i], "\n".join(lines[i + 1 :]).strip("\n")
    return [], text.strip("\n")


def indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def span(lines: list[str], key: str, start=0, end=None, at=0) -> tuple[int, int] | None:
    """Lines [i, j) of `key:` at indent `at`, with its continuation lines."""
    end = len(lines) if end is None else end
    for i in range(start, end):
        m = KEY.match(lines[i])
        if m and len(m["indent"]) == at and m["key"] == key:
            j = i + 1
            while j < end and (not lines[j].strip() or indent(lines[j]) > at):
                j += 1
            return i, j
    return None


def scalar(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith('"'):
        try:
            return str(json.loads(raw))
        except ValueError:
            return raw.strip('"')
    if len(raw) >= 2 and raw[0] == raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    return raw


def value(lines: list[str], sp: tuple[int, int]) -> str:
    v = (KEY.match(lines[sp[0]])["value"] or "").strip()
    rest = [ln.strip() for ln in lines[sp[0] + 1 : sp[1]] if ln.strip()]
    if v in ("", "|", "|-", ">", ">-") and rest:
        return ("\n" if v.startswith("|") else " ").join(rest)
    return scalar(" ".join([v, *rest]))


def child_at(lines: list[str], sp: tuple[int, int]) -> int:
    return next((indent(ln) for ln in lines[sp[0] + 1 : sp[1]] if ln.strip()), 2)


def meta(lines: list[str]) -> dict:
    out = {k: value(lines, sp) for k in ("name", "description", "type") if (sp := span(lines, k))}
    if md := span(lines, "metadata"):
        at = child_at(lines, md)
        for k in ("type", "modified"):
            if sp := span(lines, k, md[0] + 1, md[1], at):
                out[k] = value(lines, sp)
    return out


def put(lines: list[str], key: str, text: str, start=0, end=None, at=0) -> None:
    line = f"{' ' * at}{key}: {text}"
    if sp := span(lines, key, start, end, at):
        lines[sp[0] : sp[1]] = [line]
    else:
        lines.insert(len(lines) if end is None else end, line)


def put_meta(lines: list[str], key: str, text: str) -> None:
    md = span(lines, "metadata")
    if md is None:
        lines.append("metadata:")
        md = (len(lines) - 1, len(lines))
    put(lines, key, text, md[0] + 1, md[1], child_at(lines, md))


def quote(s: str) -> str:
    if PLAIN.match(s) and s.lower() not in YAML_WORDS:
        return s
    return json.dumps(s, ensure_ascii=False)


def render(fm: list[str], name: str, description: str, kind: str | None, body: str) -> str:
    """The fact file; frontmatter lines whose value did not change stay as they were."""
    lines, new, cur = list(fm), not fm, meta(fm)
    if new or cur.get("name") != name:
        put(lines, "name", quote(name))
    if new or (cur.get("description") or "") != description:
        put(lines, "description", json.dumps(description, ensure_ascii=False))
    if new:
        put_meta(lines, "node_type", "memory")
    if kind and kind != cur.get("type"):
        # an older file with a top-level type keeps it there
        if span(lines, "type") and not span(lines, "metadata"):
            put(lines, "type", kind)
        else:
            put_meta(lines, "type", kind)
    if span(lines, "metadata"):
        put_meta(lines, "modified", stamp())
    return "---\n" + "\n".join(lines) + "\n---\n\n" + body.strip("\n") + "\n"


# index (MEMORY.md)


def index_lines(d: Path) -> list[str]:
    text = read(d / INDEX)
    return text.rstrip("\n").split("\n") if text and text.strip() else []


def index_entries(lines: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    section = None
    for ln in lines:
        if ln.startswith("## "):
            section = ln[3:].strip()
        elif m := INDEX_LINE.match(ln):
            out.setdefault(
                m["file"],
                {"title": m["title"], "hook": m["hook"], "section": section, "pos": len(out)},
            )
    return out


def sections(lines: list[str]) -> list[str]:
    return list(dict.fromkeys(ln[3:].strip() for ln in lines if ln.startswith("## ")))


def index_line(file: str, title: str, hook: str) -> str:
    title = " ".join(title.replace("[", "(").replace("]", ")").split())
    hook = " ".join(hook.split())
    return f"- [{title}]({file})" + (f" — {hook}" if hook else "")


def last_text(lines: list[str], start: int, end: int) -> int:
    """Insert position after the last non-blank line in lines[start:end]."""
    while end > start and not lines[end - 1].strip():
        end -= 1
    return end


def index_set(lines: list[str], file: str, line: str, section: str | None) -> list[str]:
    """Replace the fact's line, or add it at the end of `section` (new heading if missing)
    or of the file."""
    lines = list(lines)
    for i, ln in enumerate(lines):
        if (m := INDEX_LINE.match(ln)) and m["file"] == file:
            lines[i] = line
            return lines
    heads = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    head = next((i for i in heads if section and lines[i][3:].strip() == section), None)
    if head is not None:
        nxt = next((i for i in heads if i > head), len(lines))
        lines.insert(last_text(lines, head + 1, nxt), line)
    elif section:
        lines = lines[: last_text(lines, 0, len(lines))]
        lines += ["", f"## {section}", line] if lines else [f"## {section}", line]
    else:
        lines.insert(last_text(lines, 0, len(lines)), line)
    return lines


def index_remove(lines: list[str], file: str) -> list[str]:
    return [ln for ln in lines if not ((m := INDEX_LINE.match(ln)) and m["file"] == file)]


# listing


def default_title(stem: str) -> str:
    words = stem.replace("_", "-").split("-")
    return " ".join(w for w in words if w).capitalize() or stem


def listing(d: Path, pdir: Path | None) -> dict:
    """Facts in index order (others after, by name), with their text while it fits."""
    lines = index_lines(d)
    idx = index_entries(lines)
    paths = [p for p in sorted(d.glob("*.md")) if p.name != INDEX and not p.is_symlink()]
    paths.sort(key=lambda p: idx.get(p.name, {}).get("pos", len(idx)))
    facts, budget = [], TEXT_BUDGET
    for path in paths[:MAX_FACTS]:
        raw = read(path) if path.is_file() else None
        if raw is None:
            continue
        fm, body = split(raw)
        m, e = meta(fm), idx.get(path.name, {})
        size = len(raw.encode())
        keep = size <= MAX_FACT_BYTES and size <= budget
        budget -= size if keep else 0
        facts.append(
            {
                "file": path.name,
                "name": m.get("name") or path.stem,
                "description": m.get("description") or "",
                "type": m.get("type"),
                "title": e.get("title"),
                "hook": e.get("hook"),
                "section": e.get("section"),
                "body": body if keep else None,
                "bytes": size,
                "modified": datetime.fromtimestamp(path.stat().st_mtime, UTC)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z"),
            }
        )
    return {
        "dir": str(d),
        "count": len(facts),
        "facts": facts,
        "sections": sections(lines),
        "proposals": proposals(pdir),
    }


def signature(d: Path, pdir: Path | None) -> tuple:
    """Cheap change check: names, sizes and mtimes of the facts, the index and proposals."""
    out = []
    for folder, pattern in ((d, "*.md"), (pdir, "*.json")):
        for p in sorted(folder.glob(pattern)) if folder and folder.is_dir() else []:
            try:
                st = p.stat()
            except OSError:
                continue
            out.append((p.name, st.st_size, st.st_mtime_ns))
    return tuple(out)


# changes


def check(d: Path, change: dict) -> dict:
    """The change normalized: op add|edit|delete (`set` = edit or add), the file, and only
    the fields given (one-line text, limited length). Raises KnowledgeError."""
    op, file = change.get("op"), change.get("file")
    path = fact_path(d, file)
    exists = path.exists()
    if op == "set":
        op = "edit" if exists else "add"
    if op not in ("add", "edit", "delete"):
        raise KnowledgeError(f"unknown change {op!r}")
    if op == "add" and exists:
        raise KnowledgeError(f"{file} already exists")
    if op != "add" and not exists:
        raise KnowledgeError(f"no fact {file}")
    out = {"op": op, "file": file}
    if op == "delete":
        return out
    for key, limit in LIMITS.items():
        v = change.get(key)
        if v is None:
            continue
        if not isinstance(v, str):
            raise KnowledgeError(f"{key} must be text")
        v = " ".join(v.split())
        if len(v) > limit:
            raise KnowledgeError(f"{key} is longer than {limit} characters")
        out[key] = v
    kind = change.get("type")
    if kind is not None:
        if not isinstance(kind, str) or not TYPE.match(kind):
            raise KnowledgeError(f"invalid type {kind!r} (user, feedback, project, reference)")
        out["type"] = kind
    body = change.get("body")
    if body is not None:
        if not isinstance(body, str):
            raise KnowledgeError("body must be text")
        out["body"] = body.replace("\r\n", "\n").strip("\n")
    if op == "add":
        for key in ("type", "description", "body"):
            if not out.get(key):
                raise KnowledgeError(f"a new fact needs a {key}")
    return out


def plan(d: Path, c: dict) -> dict:
    """What a checked change writes: the fact's old and new text (None = moved to the
    trash) and the index lines before and after."""
    path = d / c["file"]
    old = read(path)
    lines = index_lines(d)
    if c["op"] == "delete":
        after = index_remove(lines, c["file"])
        return {"path": path, "old": old, "new": None, "index": (lines, after)}
    fm, body = split(old) if old is not None else ([], "")
    m = meta(fm)
    e = index_entries(lines).get(c["file"], {})
    name = c.get("name") or m.get("name") or path.stem
    description = c["description"] if "description" in c else m.get("description") or ""
    new = render(fm, name, description, c.get("type") or m.get("type"), c.get("body", body))
    if len(new.encode()) > MAX_FACT_BYTES:
        raise KnowledgeError(f"fact is larger than {MAX_FACT_BYTES // 1024} KB")
    title = c.get("title") or e.get("title") or default_title(path.stem)
    hook = c["hook"] if "hook" in c else e.get("hook") or description
    line = index_line(c["file"], title, hook)
    return {
        "path": path,
        "old": old,
        "new": new,
        "index": (lines, index_set(lines, c["file"], line, c.get("section"))),
    }


def apply(d: Path, change: dict) -> str:
    """Make the change now (a chat request, or a proposal the user confirmed)."""
    c = check(d, change)
    p = plan(d, c)
    if p["new"] is None:
        trash = d / TRASH
        trash.mkdir(exist_ok=True)
        dest = trash / c["file"]
        if dest.exists():
            dest = trash / f"{dest.stem}.{datetime.now(UTC):%Y%m%dT%H%M%S}.md"
        os.replace(p["path"], dest)
        done = f"moved {c['file']} to {TRASH}/"
    else:
        write(p["path"], p["new"])
        done = f"{'added' if p['old'] is None else 'updated'} {c['file']}"
    before, after = p["index"]
    if after != before:
        write(d / INDEX, "\n".join(after) + "\n")
        done += f", {INDEX} updated"
    return done


def summary(d: Path, c: dict) -> str:
    """One line for the proposal: which fact and what changes."""
    old = read(d / c["file"])
    m = meta(split(old)[0]) if old else {}
    e = index_entries(index_lines(d)).get(c["file"], {})
    label = c.get("title") or e.get("title") or m.get("name") or c["file"]
    if c["op"] == "add":
        text = f"new \"{label}\" ({c['type']}): {c['description']}"
    elif c["op"] == "delete":
        text = f'"{label}" to trash'
    else:
        body = split(old)[1] if old else ""
        cur = {**m, "title": e.get("title"), "hook": e.get("hook"), "body": body}
        changed = [k for k in (*LIMITS, "type", "body") if k in c and c[k] != (cur.get(k) or "")]
        text = f"\"{label}\": {', '.join(changed) or 'nothing'} changed"
    return text[:200]


# proposals (Settings tab changes waiting for the user's yes in chat)


def proposal_path(pdir: Path, pid: str) -> Path:
    if not isinstance(pid, str) or not PROPOSAL.match(pid):
        raise KnowledgeError(f"invalid proposal id {pid!r}")
    path = pdir / f"{pid}.json"
    if not path.is_file():
        raise KnowledgeError(f"no pending proposal {pid}")
    return path


def propose(d: Path, pdir: Path, change: dict) -> dict:
    c = check(d, change)
    plan(d, c)  # refuse now what could not be applied later
    pdir.mkdir(parents=True, exist_ok=True)
    p = {
        "id": f"k{secrets.token_hex(3)}",
        **c,
        "summary": summary(d, c),
        "base": digest(read(d / c["file"])),
        "created": stamp(),
    }
    write(pdir / f"{p['id']}.json", json.dumps(p, ensure_ascii=False, indent=1), mode=0o600)
    return p


def load_proposal(pdir: Path, pid: str) -> dict:
    try:
        return json.loads(proposal_path(pdir, pid).read_text())
    except (OSError, ValueError) as e:
        raise KnowledgeError(f"proposal {pid} is unreadable: {e}") from None


def proposals(pdir: Path | None) -> list[dict]:
    out = []
    for path in sorted(pdir.glob("k*.json")) if pdir and pdir.is_dir() else []:
        try:
            p = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        out.append({k: p.get(k) for k in ("id", "op", "file", "summary", "created")})
    return sorted(out, key=lambda p: p.get("created") or "")


def change_of(p: dict) -> dict:
    return {k: v for k, v in p.items() if k not in ("id", "summary", "base", "created")}


def show(d: Path, pdir: Path, pid: str) -> dict:
    """The exact change: a diff of the fact file and of the index."""
    p = load_proposal(pdir, pid)
    c = check(d, change_of(p))
    pl = plan(d, c)
    diff = "".join(
        difflib.unified_diff(
            (pl["old"] or "").splitlines(True),
            (pl["new"] or "").splitlines(True),
            f"a/{c['file']}",
            f"b/{c['file']}" if pl["new"] is not None else f"{TRASH}/{c['file']}",
        )
    )
    before, after = pl["index"]
    index = "".join(
        difflib.unified_diff(
            [f"{ln}\n" for ln in before], [f"{ln}\n" for ln in after], f"a/{INDEX}", f"b/{INDEX}"
        )
    )
    stale = digest(pl["old"]) != p.get("base")
    return {
        "proposal": change_of(p) | {"id": pid, "summary": p.get("summary")},
        "diff": diff,
        "index_diff": index,
        "stale": stale,
    }


def apply_proposal(d: Path, pdir: Path, pid: str) -> str:
    p = load_proposal(pdir, pid)
    if digest(read(d / str(p.get("file")))) != p.get("base"):
        raise KnowledgeError(
            f"{p.get('file')} changed since proposal {pid}; discard it and send the change again"
        )
    done = apply(d, change_of(p))
    proposal_path(pdir, pid).unlink()
    return done


def discard(pdir: Path, pid: str) -> str:
    proposal_path(pdir, pid).unlink()
    return f"discarded proposal {pid}"
