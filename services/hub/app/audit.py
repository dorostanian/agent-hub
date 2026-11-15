"""Assistant audit: scores each host from hub.db (read-only), or this node with --local.

python -m app.audit [--hours 24] [--json] [--local] [--notify [--dry-run]]
Exit 1 on any failure. --notify sends one OpenUI card to t4 for failures not seen last run.
"""

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DB = REPO / "services/hub/data/hub.db"
STATE = Path.home() / ".local/state/agent-hub/audit-state.json"
SHA_GRACE = timedelta(hours=2)  # nodes get time to pull a fresh origin/main
RESTART_AT = 150_000  # real restart threshold; the hub shows compact_at 120000
EMOJI = re.compile(r"^[^\x00-\x7F]")
BARE = re.compile(r"(?<![\w/-])#\d{2,5}\b")
CODE = re.compile(r"<pre.*?</pre>|<code.*?</code>|```.*?```|`[^`]*`", re.S)
ROBOT_HUMAN = re.compile(r"\b(amin|approve|prd|merge|pay)\b", re.I)
FORBIDDEN = {
    "phone": re.compile(r"\+\d{2}[\d ]{8,}\d"),
    "iban": re.compile(r"\b[A-Z]{2}\d{2}[A-Z]{4}\d{8,}\b"),
    "slack_id": re.compile(r"\b[CUD]0[A-Z0-9]{8,}\b"),
    "token": re.compile(r"\b(xox[bp]-|ghp_|sk-[A-Za-z0-9]{20}|AKIA[A-Z0-9]{12})"),
}


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s[:19].replace("T", " "))


def pct(n: int, d: int) -> int:
    return 100 if d == 0 else 100 * n // d


def p90(xs: list[float]) -> float:
    return sorted(xs)[int(0.9 * len(xs))] if xs else 0


def check(name: str, ok: bool, value) -> dict:
    return {"check": name, "ok": bool(ok), "value": str(value)}


def message_checks(ms: list[sqlite3.Row], now: datetime) -> list[dict]:
    outs = [m for m in ms if m["direction"] == "out" and m["kind"] == "text"]
    struct = oui = title = 0
    bare = []
    for m in outs:
        text, both = m["text"] or "", (m["text"] or "") + (m["html"] or "")
        is_oui = "openui" in both
        if is_oui or both.count("•") + both.count("<li") >= 2 or len(re.findall(r"\d+", text)) >= 4:
            struct += 1
            oui += is_oui
        first = text.split("\n")[0]
        title += bool(EMOJI.match(first) and "<b>" in first)
        if BARE.search(CODE.sub("", text)):
            bare.append(m["id"])
    lat, unans, slow = [], [], []
    for m in ms:
        if m["direction"] != "in" or m["kind"] not in ("text", "voice", "photo"):
            continue
        rep = [o for o in outs if o["reply_to"] == m["id"]] or [
            o
            for o in outs
            if o["id"] > m["id"]
            and (ts(o["created_at"]) - ts(m["created_at"])).total_seconds() < 1800
        ][:1]
        if not rep:
            if (now - ts(m["created_at"])).total_seconds() > 1800:
                unans.append(m["id"])
            continue
        d = (ts(rep[0]["created_at"]) - ts(m["created_at"])).total_seconds()
        lat.append(d)
        if d > 180:
            slow.append(f"{m['id']}:{int(d)}s")
    return [
        check("openui_rate", pct(oui, struct) >= 80, f"{pct(oui, struct)}% of {struct}"),
        check("title_ok", pct(title, len(outs)) >= 95, f"{pct(title, len(outs))}% of {len(outs)}"),
        check("bare_ref", not bare, bare[-3:] or 0),
        check("unanswered", not unans, unans[-3:] or 0),
        check("reply_p90", p90(lat) <= 60, f"{int(p90(lat))}s slow={slow[-3:]}"),
    ]


def host_checks(h: sqlite3.Row, origin: str | None, now: datetime) -> list[dict]:
    info = json.loads(h["info"] or "{}")
    hi = info.get("host") or {}
    online = h["last_seen"] and now - ts(h["last_seen"]) < timedelta(minutes=10)
    off_h = (now - ts(h["last_seen"])).total_seconds() / 3600 if h["last_seen"] else 999
    sha = ((info.get("rules") or {}).get("shared") or {}).get("sha")
    want = json.loads(h["effort"] or "{}")
    applied = json.loads(h["effort_applied"] or "{}")
    agent = hi.get("agent", "claude")
    want_model = (want.get(agent) or {}).get("main", "default")
    bad = []
    if want.get("main") not in (None, "default") and want.get("main") != hi.get(
        "effort", want["main"]
    ):
        bad.append(f"effort {hi.get('effort')}!={want['main']}")
    if want_model != "default" and hi.get("model") and hi["model"] != want_model:
        bad.append(f"model {hi['model']}!={want_model}")
    if want != applied:
        bad.append("not applied")
    ctx = hi.get("context_tokens") or 0
    kb = (info.get("knowledge") or {}).get("at")
    kb_age = (now - ts(kb)).total_seconds() / 86400 if kb else None
    return [
        check("sha", not (online and origin and sha and not origin.startswith(sha[:7])), sha),
        check("effort_model", not bad, "; ".join(bad) or "ok"),
        check("context", ctx <= 1.2 * RESTART_AT, ctx),
        check("offline", off_h <= 12, f"{off_h:.1f}h"),
        check("kb_sync", kb_age is None or kb_age <= 1, f"{kb_age:.1f}d" if kb_age else "-"),
    ]


def thread_checks(db: sqlite3.Connection, host_id: int, now: datetime) -> list[dict]:
    q = lambda sql: db.execute(sql, (host_id,)).fetchall()  # noqa: E731
    day, two = str(now - timedelta(days=1)), str(now - timedelta(days=2))
    inbox = q(
        "select m.id from messages m join threads t on t.id=m.thread_id where t.host_id=? "
        f"and t.title='Inbox' and m.text not like 'Moved to%' and m.created_at<'{day}'"
    )
    trail = q(
        "select t.id,count(*) from messages m join threads t on t.id=m.thread_id where t.host_id=? "
        f"and m.text like 'Moved to%' and m.created_at<'{two}' group by t.id having count(*)>20"
    )
    big = q(
        "select t.id from threads t join messages m on m.thread_id=t.id where t.host_id=? "
        "and t.note='' and t.title!='Inbox' group by t.id having count(*)>50"
    )
    stale_sum = q(
        "select t.id from threads t join messages m on m.thread_id=t.id where t.host_id=? "
        "and m.created_at>coalesce(t.summary_at,'') "
        f"and coalesce(t.summary_at,'')<'{now - timedelta(days=3)}' "
        "group by t.id having count(*)>20"
    )
    pins = q(
        "select p.thread_id,count(*),min(p.updated_at) from thread_pins p join threads t "
        "on t.id=p.thread_id where t.host_id=? group by p.thread_id"
    )
    items = q(
        "select c.id,c.text,c.kind,c.created_at from thread_checklist c join threads t "
        "on t.id=c.thread_id where t.host_id=? and c.status in ('open','doing')"
    )
    old_items = [i["id"] for i in items if i["created_at"] < two]
    robot = [i["id"] for i in items if i["kind"] == "robot" and ROBOT_HUMAN.search(i["text"])]
    many = [f"t{p[0]}:{p[1]}" for p in pins if p[1] > 4]
    old_pins = [f"t{p[0]}" for p in pins if p[2] < str(now - timedelta(days=14))]
    return [
        check("inbox_old", not inbox, len(inbox)),
        check("moved_trail", not trail, [f"t{t[0]}:{t[1]}" for t in trail]),
        check("thread_no_note", not big, [f"t{t[0]}" for t in big]),
        check("summary_stale", not stale_sum, [f"t{t[0]}" for t in stale_sum]),
        check("pins_many", not many, many),
        check("pins_old", not old_pins, old_pins),
        check("checklist_old", not old_items, len(old_items)),
        check("robot_needs_human", not robot, [f"c{i}" for i in robot]),
    ]


def hub_audit(db_path: Path, hours: int, now: datetime, origin: str | None) -> dict[str, list]:
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    since = str(now - timedelta(hours=hours))
    out = {}
    for h in db.execute("select * from hosts order by name"):
        ms = db.execute(
            "select * from messages where host_id=? and created_at>? order by id", (h["id"], since)
        ).fetchall()
        out[h["name"]] = (
            message_checks(ms, now) + host_checks(h, origin, now) + thread_checks(db, h["id"], now)
        )
    return out


def local_audit(home: Path, now: datetime, hours: int) -> dict[str, list]:
    res = []
    for mem in sorted(p.parent for p in (home / ".claude/projects").glob("*/memory/MEMORY.md")):
        index = mem / "MEMORY.md"
        linked = (
            set(re.findall(r"\]\(([^)]+\.md)\)", index.read_text())) if index.exists() else set()
        )
        files = {p.name for p in mem.glob("*.md")} - {"MEMORY.md"}
        diff = sorted(files ^ linked)
        res.append(check(f"kb_index:{mem.parent.name[-20:]}", not diff, diff[:3] or "ok"))
        hits = [
            f"{p.name}:{k}"
            for p in mem.glob("*.md")
            for k, rx in FORBIDDEN.items()
            if rx.search(p.read_text(errors="ignore"))
        ]
        res.append(check(f"kb_forbidden:{mem.parent.name[-20:]}", not hits, hits[:3] or "ok"))
    log = home / "Library/Logs/agent-hub-assistant/compact.err"
    if log.exists():
        lines = [
            ln for ln in log.read_text(errors="ignore").splitlines()[-2000:] if ln[:4].isdigit()
        ]
        per_hour: dict[str, list[int]] = {}
        for ln in lines:
            if m := re.search(r" compacted: context (\d+)k", ln):
                per_hour.setdefault(ln[:13], []).append(int(m[1]))
        # loop = more than 3 compacts in an hour and context never dropped 30%
        loops = [h for h, c in per_hour.items() if len(c) > 3 and min(c[1:]) > 0.7 * c[0]]
        res.append(check("compact_loop", not loops, loops[-3:] or "ok"))
        last = ts(lines[-1][:19]) if lines else None
        res.append(check("compact_log_fresh", last and now - last < timedelta(minutes=15), last))
    res.append(tool_calls_check(home / ".claude/projects", now - timedelta(hours=hours)))
    return {"local": res}


def tool_calls_check(projects: Path, since: datetime) -> dict:
    """Tool calls the main session made per [web] turn (subagent transcripts skipped)."""
    counts = []
    for f in projects.glob("*/*.jsonl"):
        if datetime.fromtimestamp(f.stat().st_mtime) < since:
            continue
        n = None
        for line in f.open(errors="ignore"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            content = (e.get("message") or {}).get("content")
            if e.get("type") == "user":
                text = content if isinstance(content, str) else ""
                if isinstance(content, list):
                    text = " ".join(c.get("text", "") for c in content if c.get("type") == "text")
                if text:
                    if n is not None:
                        counts.append(n)
                    n = 0 if text.lstrip().startswith("[web]") else None
            elif e.get("type") == "assistant" and n is not None and isinstance(content, list):
                n += sum(c.get("type") == "tool_use" for c in content)
        if n is not None:
            counts.append(n)
    big = sum(c > 6 for c in counts)
    return check(
        "tools_per_turn_p90", p90(counts) <= 2, f"p90={p90(counts)} turns={len(counts)} >6={big}"
    )


def table(results: dict[str, list]) -> str:
    rows = []
    for host, checks in results.items():
        fails = [c for c in checks if not c["ok"]]
        rows.append(f"## {host}: {'PASS' if not fails else f'FAIL ({len(fails)})'}\n")
        rows.append("| check | ok | value |\n|---|---|---|")
        rows += [
            f"| {c['check']} | {'pass' if c['ok'] else 'FAIL'} | {c['value']} |" for c in checks
        ]
        rows.append("")
    return "\n".join(rows)


def failures(results: dict[str, list]) -> set[str]:
    return {f"{h}:{c['check']}" for h, cs in results.items() for c in cs if not c["ok"]}


def card(new: list[str], results: dict[str, list]) -> str:
    vals = {f"{h}:{c['check']}": c["value"] for h, cs in results.items() for c in cs}
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    cell = lambda k: esc(vals[k]).replace('"', "'")[:80]  # noqa: E731
    cells = ", ".join(f'["{k.split(":", 1)[0]}", "{k.split(":", 1)[1]}", "{cell(k)}"]' for k in new)
    return (
        f"🩺 <b>Assistant audit: {len(new)} new failure{'s' * (len(new) != 1)}</b>\n"
        f"{esc(', '.join(new[:5]))}\n"
        '<pre class="openui">root = Card("Assistant audit", [tbl])\n'
        f'tbl = Table(["Host", "Check", "Value"], [{cells}])</pre>'
    )


def notify(results: dict[str, list], state: Path, dry_run: bool) -> str | None:
    prev = set(json.loads(state.read_text())) if state.exists() else set()
    now_fail = failures(results)
    new = sorted(now_fail - prev)
    state.parent.mkdir(parents=True, exist_ok=True)
    if not dry_run:
        state.write_text(json.dumps(sorted(now_fail)))
    if not new:
        return None
    msg = card(new, results)
    if not dry_run:
        subprocess.run(["hub-notify", msg, "--thread", "t4"], check=True)
    return msg


def origin_sha(git_out: str, now: datetime) -> str | None:
    """`git log -1 --format='%H %ct'` output -> sha, or None while inside SHA_GRACE."""
    if not git_out.strip():
        return None
    sha, ct = git_out.split()
    if now - datetime.fromtimestamp(int(ct), UTC).replace(tzinfo=None) < SHA_GRACE:
        return None
    return sha


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="with --notify: print the card only")
    ap.add_argument("--db", type=Path, default=Path(os.environ.get("HUB_DB", DB)))
    a = ap.parse_args(argv)
    now = datetime.now(UTC).replace(tzinfo=None)
    if a.local:
        results = local_audit(Path.home(), datetime.now(), a.hours)
    else:
        r = subprocess.run(
            ["git", "-C", str(REPO), "log", "-1", "--format=%H %ct", "origin/main"],
            capture_output=True,
            text=True,
        )
        results = hub_audit(a.db, a.hours, now, origin_sha(r.stdout, now))
    print(json.dumps(results, indent=1) if a.json else table(results))
    if a.notify:
        msg = notify(results, STATE.with_suffix(".local.json") if a.local else STATE, a.dry_run)
        if a.dry_run:
            print(msg or "no new failures")
    return 1 if failures(results) else 0


if __name__ == "__main__":
    sys.exit(main())
