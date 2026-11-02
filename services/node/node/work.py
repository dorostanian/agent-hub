"""hub-work: long work as detached `opencode run` jobs owned by the node (2026-11-02, w4373).

On OpenCode the task tool blocks the main turn, so the main session hands long work to the node
instead: each job is its own `opencode run --format json` process in its own process group (it
survives a node restart), logged to <work dir>/j<n>.jsonl. The node reads the JSON events for the
chips, saves the final answer to j<n>.md and types `[work j<n> done|failed] ...` into the session.
"""

import json
import os
import signal
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from . import agents
from .formatting import one_line

MAX_RUNNING = 3
TIMEOUT = 2 * 3600
TITLE_PREFIX = "[hub-work]"
# jobs kept in jobs.json once ended, and shown as finished chips
KEEP_ENDED = 50
FINISHED_CHIPS = 8
# seconds a stopped job gets after SIGTERM before SIGKILL
STOP_GRACE = 3.0
SUMMARY_CHARS = 300
# the hub-* scripts a job may not run (the node's _hub.py guard refuses them too)
GUARDED = ("hub-notify", "hub-send", "hub-status", "hub-react")
PREAMBLE = (
    "[hub-work job {id}] You are a background worker for the always-on assistant. Research and "
    "draft only. Take an outward action (sending mail or chat, paying, deleting, commit, push, "
    "deploy) only when this prompt says the user approved that exact action. Never message the "
    "user: hub-notify, hub-send, hub-status and hub-react are off for you. Your final answer is "
    "the result: the assistant reads it and tells the user, so make it complete and "
    "self-contained.\n\n"
)
# the hub's effort levels, low to high; a model's variants outside this list are never picked
LEVELS = ("minimal", "low", "medium", "high", "xhigh", "max")


def opencode_bin() -> str:
    return os.path.expanduser(os.environ.get("OPENCODE_BIN") or "opencode")


def stamp(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t, UTC).isoformat(
        timespec="seconds"
    )


def pick_variant(level: str | None, variants: list[str]) -> str | None:
    """The model's highest variant at or below the hub's level; None when it has none."""
    if level not in LEVELS:
        return None
    ok = [v for v in LEVELS[: LEVELS.index(level) + 1] if v in variants]
    return ok[-1] if ok else None


def model_variants(binary: str, model: str, env: dict) -> list[str]:
    """Variant names of `provider/model` from `opencode models <provider> --verbose`."""
    provider = model.split("/", 1)[0]
    try:
        out = subprocess.run(
            [binary, "models", provider, "--verbose"],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    at = out.find(f"{model}\n{{")
    if at < 0:
        return []
    try:
        data, _ = json.JSONDecoder().raw_decode(out, at + len(model) + 1)
    except ValueError:
        return []
    variants = data.get("variants") if isinstance(data, dict) else None
    return list(variants) if isinstance(variants, dict) else []


def recent_model(env: dict) -> str | None:
    """The model last picked in the TUI (opencode's model.json), as provider/model."""
    state = env.get("XDG_STATE_HOME") or str(Path(env.get("HOME") or Path.home()) / ".local/state")
    try:
        first = json.loads((Path(state) / "opencode" / "model.json").read_text())["recent"][0]
        return f"{first['providerID']}/{first['modelID']}"
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


def guarded_permission(value: str | None) -> str:
    """OPENCODE_PERMISSION of the main session with the guarded hub-* scripts denied in bash
    (opencode's last matching rule wins, so the denies go last)."""
    try:
        perm = json.loads(value) if value else {}
    except ValueError:
        perm = {}
    if not isinstance(perm, dict):
        perm = {}
    bash = perm.get("bash")
    if not isinstance(bash, dict):
        bash = {"*": bash if isinstance(bash, str) else perm.get("*", "allow")}
    for name in GUARDED:
        bash.pop(f"*{name}*", None)
        bash[f"*{name}*"] = "deny"
    perm["bash"] = bash
    return json.dumps(perm)


def worker_command(job: dict, model: str | None, variant: str | None) -> list[str]:
    argv = [opencode_bin(), "run", "--format", "json", "--title", title(job)]
    if model:
        argv += ["-m", model]
    if variant:
        argv += ["--variant", variant]
    return [*argv, PREAMBLE.format(id=job["id"]) + job["prompt"]]


def obj(value) -> dict:
    return value if isinstance(value, dict) else {}


def title(job: dict) -> str:
    return f"{TITLE_PREFIX} {job['id']} {job['title']}"


class Jobs:
    """jobs.json in `directory`: {"next": n, "agents_effort": level, "jobs": [...]}. `context`
    gives (cwd, env) of the main session for a new job."""

    def __init__(self, directory: Path, context):
        self.dir = directory
        self.context = context
        self.lock = threading.Lock()
        self.procs: dict[str, subprocess.Popen] = {}
        # per running job: read offset in its .jsonl, recent activity, final text, error
        self.seen: dict[str, dict] = {}
        self.variants: dict[str, list[str]] = {}
        # running jobs whose process is not there after a node restart: ended on the next tick
        self.gone: set[str] = set()
        data = self.load()
        self.next = int(data.get("next") or 1)
        self.agents_effort = data.get("agents_effort") or "xhigh"
        self.jobs: list[dict] = data.get("jobs") or []
        for job in self.jobs:
            if job["state"] == "starting":
                job["state"] = "queued"
            if job["state"] == "running" and not self.adoptable(job):
                self.gone.add(job["id"])

    @property
    def path(self) -> Path:
        return self.dir / "jobs.json"

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        ended = [j for j in self.jobs if j["state"] in ("done", "failed", "stopped")]
        drop = {id(j) for j in ended[:-KEEP_ENDED]}
        self.jobs = [j for j in self.jobs if id(j) not in drop]
        data = {"next": self.next, "agents_effort": self.agents_effort, "jobs": self.jobs}
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=1))
        temp.replace(self.path)

    def file(self, job: dict, ext: str) -> Path:
        return self.dir / f"{job['id']}.{ext}"

    def get(self, jid: str) -> dict | None:
        return next((j for j in self.jobs if j["id"] == jid), None)

    # the API: start, stop, list

    def start(self, job_title: str, prompt: str, reply_to: int | None) -> dict:
        """Queue a job; tick() starts it (at once when a slot is free)."""
        with self.lock:
            busy = sum(j["state"] in ("queued", "starting", "running") for j in self.jobs)
            job = {
                "id": f"j{self.next}",
                "title": one_line(job_title)[:80] or "work",
                "prompt": prompt,
                "reply_to": reply_to,
                "state": "queued",
                "created_at": stamp(),
            }
            self.next += 1
            self.jobs.append(job)
            self.save()
            return {**self.public(job), "queued": busy >= MAX_RUNNING}

    def stop(self, jid: str) -> dict | None:
        with self.lock:
            job = self.get(jid)
            if job is None:
                return None
            if job["state"] in ("queued", "starting", "running"):
                self.kill(job)
                self.end(job, "stopped", "stopped")
                self.save()
            return self.public(job)

    def set_effort(self, level: str) -> None:
        with self.lock:
            if level != self.agents_effort:
                self.agents_effort = level
                self.save()

    def listing(self) -> list[dict]:
        with self.lock:
            return [self.public(j) for j in self.jobs]

    def public(self, job: dict) -> dict:
        out = {k: v for k, v in job.items() if k not in ("prompt", "pid")}
        out["last_activity"] = self.seen.get(job["id"], {}).get("last", "")
        if job["state"] in ("done", "failed"):
            out["result"] = str(self.file(job, "md"))
        return out

    # the watch loop: progress, ends, timeouts, the queue

    def tick(self) -> list[tuple[dict, str]]:
        """Read new events, end the jobs whose process is gone or that ran too long, start
        queued ones while fewer than MAX_RUNNING run. Returns (job, line) per job that ended
        done or failed: the line goes into the session."""
        with self.lock:
            ended = []
            for job in [j for j in self.jobs if j["state"] == "running"]:
                self.read(job)
                if not self.alive(job):
                    self.finish(job)
                    ended.append(job)
                elif time.time() - job["started_ts"] > TIMEOUT:
                    self.kill(job)
                    self.read(job)
                    self.end(job, "failed", f"timed out after {TIMEOUT // 60} min")
                    ended.append(job)
            busy = sum(j["state"] in ("starting", "running") for j in self.jobs)
            starting = [j for j in self.jobs if j["state"] == "queued"][: MAX_RUNNING - busy]
            for job in starting:
                job["state"] = "starting"
            if ended or starting:
                self.save()
        for job in starting:
            self.launch(job)
        return [(job, self.line(job)) for job in ended]

    def launch(self, job: dict) -> None:
        """Start the job's process (the slow parts, the main session's env and the model's
        variants, outside the lock)."""
        try:
            cwd, env = self.context()
            env = {**env, "AGENT_HUB_WORKER": "1"}
            env["OPENCODE_PERMISSION"] = guarded_permission(env.get("OPENCODE_PERMISSION"))
            model = recent_model(env)
            if model and model not in self.variants:
                self.variants[model] = model_variants(opencode_bin(), model, env)
            variant = pick_variant(self.agents_effort, self.variants.get(model or "", []))
            argv = worker_command(job, model, variant)
        except Exception as e:  # noqa: BLE001
            with self.lock:
                if job["state"] == "starting":
                    self.end(job, "failed", f"could not start: {e}")
                    self.save()
            return
        with self.lock:
            if job["state"] != "starting":  # stopped meanwhile
                return
            self.dir.mkdir(parents=True, exist_ok=True)
            log, err_log = self.file(job, "jsonl"), self.file(job, "err")
            try:
                with log.open("ab") as out, err_log.open("ab") as err:
                    proc = subprocess.Popen(
                        argv,
                        cwd=cwd,
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=out,
                        stderr=err,
                        start_new_session=True,
                    )
            except OSError as e:
                self.end(job, "failed", f"could not start {argv[0]}: {e}")
                self.save()
                return
            self.procs[job["id"]] = proc
            job.update(
                state="running",
                pid=proc.pid,
                cwd=cwd,
                variant=variant,
                started_at=stamp(),
                started_ts=time.time(),
            )
            self.save()

    def adoptable(self, job: dict) -> bool:
        """After a node restart: the job's process still runs (and is not a reused pid)."""
        pid = job.get("pid")
        if not pid:
            return False
        ps = ["ps", "-ww", "-o", "args=", "-p", str(pid)]
        args = subprocess.run(ps, capture_output=True, text=True).stdout
        return f"{TITLE_PREFIX} {job['id']} " in args

    def alive(self, job: dict) -> bool:
        if job["id"] in self.gone:
            return False
        proc = self.procs.get(job["id"])
        if proc is not None:
            return proc.poll() is None
        try:
            os.kill(job["pid"], 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def kill(self, job: dict) -> None:
        """SIGTERM to the job's process group, SIGKILL after STOP_GRACE."""
        pid = job.get("pid")
        if job["state"] != "running" or not pid:
            return
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
        deadline = time.monotonic() + STOP_GRACE
        while time.monotonic() < deadline and self.alive(job):
            time.sleep(0.1)
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        if proc := self.procs.get(job["id"]):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass

    def read(self, job: dict) -> None:
        """New complete lines of the job's .jsonl: activity for the chips, the final text."""
        s = self.seen.setdefault(
            job["id"], {"offset": 0, "tail": [], "last": "", "texts": {}, "error": None}
        )
        try:
            with self.file(job, "jsonl").open("rb") as f:
                f.seek(s["offset"])
                data = f.read()
        except OSError:
            return
        end = data.rfind(b"\n") + 1
        s["offset"] += end
        for raw in data[:end].splitlines():
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if isinstance(e, dict):
                self.event(s, e)

    def event(self, s: dict, e: dict) -> None:
        part = obj(e.get("part"))
        at = stamp(e["timestamp"] / 1000) if isinstance(e.get("timestamp"), int) else stamp()
        acts = []
        kind = e.get("type")
        if kind == "text" and (text := str(part.get("text") or "").strip()):
            s["texts"].setdefault(part.get("messageID") or "", []).append(text)
            s["final"] = part.get("messageID") or ""
            acts.append({"at": at, "kind": "text", "text": text[:600]})
        elif kind == "tool_use":
            state = obj(part.get("state"))
            what = state.get("title") or agents.summarize_input(obj(state.get("input")))
            acts.append({"at": at, "kind": "tool", "text": f"{part.get('tool')} {what}".strip()})
            result = state.get("output") or state.get("error")
            if isinstance(result, str) and result.strip():
                acts.append({"at": at, "kind": "result", "text": result.strip()[:300]})
        elif kind == "error":
            err = obj(e.get("error"))
            data = obj(err.get("data"))
            s["error"] = str(data.get("message") or err.get("name") or "error")[:300]
            acts.append({"at": at, "kind": "result", "text": f"error: {s['error']}"})
        s["tail"] = (s["tail"] + acts)[-30:]
        s["last_at"] = at
        if last := next((a for a in reversed(acts) if a["kind"] != "result"), None):
            s["last"] = last["text"][:200]

    def finish(self, job: dict) -> None:
        """The process ended: done with its final text, failed on an error event, a non-zero
        exit or no answer at all."""
        s = self.seen.get(job["id"], {})
        proc = self.procs.get(job["id"])
        code = proc.returncode if proc else None
        text = "\n\n".join(s.get("texts", {}).get(s.get("final", ""), []))
        if s.get("error"):
            self.end(job, "failed", s["error"])
        elif code:
            self.end(job, "failed", f"opencode exited {code}")
        elif not text:
            self.end(job, "failed", "ended without an answer")
        else:
            self.end(job, "done", "")

    def end(self, job: dict, state: str, reason: str) -> None:
        s = self.seen.get(job["id"], {})
        text = "\n\n".join(s.get("texts", {}).get(s.get("final", ""), []))
        job.update(state=state, ended_at=stamp())
        if reason:
            job["reason"] = reason
        self.gone.discard(job["id"])
        if state in ("done", "failed"):
            self.dir.mkdir(parents=True, exist_ok=True)
            body = text if state == "done" else f"Failed: {reason}\n\n{text}".strip()
            self.file(job, "md").write_text(body + "\n")
        self.procs.pop(job["id"], None)

    def line(self, job: dict) -> str:
        """`[work j3 done] [re #w12] <first ~300 chars> (full: <path>)` for the session."""
        summary = one_line(self.file(job, "md").read_text().strip())
        if len(summary) > SUMMARY_CHARS:
            summary = summary[: SUMMARY_CHARS - 1] + "…"
        re_ = f" [re #w{job['reply_to']}]" if job.get("reply_to") else ""
        return f"[work {job['id']} {job['state']}]{re_} {summary} (full: {self.file(job, 'md')})"

    # chips: the same shape as Claude subagents (agents.agent_info)

    def chips(self, pattern=None) -> dict:
        with self.lock:
            active, finished = [], []
            for job in self.jobs:
                if job["state"] == "stopped" and not job.get("started_at"):
                    continue
                s = self.seen.get(job["id"], {})
                ended = job["state"] in ("done", "failed", "stopped")
                last = s.get("last", "") if job["state"] == "running" else "waiting for a free slot"
                if ended:
                    last = job["state"] if job["state"] != "failed" else f"failed: {job['reason']}"
                chip = {
                    "id": job["id"],
                    "type": "hub-work",
                    "description": job["title"],
                    "tool_use_id": None,
                    "depth": None,
                    "shape": "background",
                    "finished": ended,
                    "started_at": job.get("started_at") or job["created_at"],
                    "last_at": job.get("ended_at") if ended else s.get("last_at"),
                    "last_activity": last[:200],
                    "effort": job.get("variant"),
                    "tail": s.get("tail", []),
                    "kind": (
                        "scheduled"
                        if agents.is_scheduled(job["prompt"], job["title"], pattern)
                        else "work"
                    ),
                }
                (finished if ended else active).append(chip)
            # newest first; jobs that ended in the same second: the later job first
            finished = sorted(finished[::-1], key=lambda c: c["last_at"] or "", reverse=True)
            return {"active": active, "finished": finished[:FINISHED_CHIPS]}
