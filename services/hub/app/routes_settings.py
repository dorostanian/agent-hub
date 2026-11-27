"""Settings API for the UI, in two scopes.

- Agent-hub (hub-wide, one value for every host): /api/settings/... (peers here).
- Assistant (per host): /api/hosts/{name}/settings/... reads the snapshot the node pushed and
  queues refresh or action commands for that host's node (effort in routes_ui).

Commands queued here carry `req` (to match the node's answer) and `ttl` seconds from `at`;
the node ignores them once expired, so a tap is never replayed hours later.
"""

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import enqueue, get_db, get_host, iso, now
from .hostinfo import info_json
from .models import Host, HostSecret, Setting
from .peers import DEFAULT_PEERS, drop_blocked, get_policy, policy_json
from .schemas import (
    ConnectorToggleIn,
    HiddenIn,
    JobIn,
    KnowledgeChangeIn,
    LaterIn,
    PeersIn,
    RefreshIn,
    SecretIn,
    TTSIn,
)
from .tts import VOICES, Speech, get_voice

router = APIRouter(prefix="/api")
COMMAND_TTL = 120
# launchd jobs the UI may start ("Run now"); never the session, compact or caffeinate jobs
RUN_JOBS = ("brief", "checkin", "mailwatch")
PAIR = re.compile(r"^([A-Za-z0-9._-]{1,100})>([A-Za-z0-9._-]{1,100})$")
RULES_RELOAD = "[web] [rules] re-read"
SECRET_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def command(cmd: str, **fields) -> dict:
    req = uuid.uuid4().hex[:12]
    return {"cmd": cmd, **fields, "req": req, "ttl": COMMAND_TTL, "at": iso(now())}


def capable(h: Host, key: str | None = None) -> dict:
    caps = h.capabilities
    if not caps:
        raise HTTPException(409, f"{h.name}: node too old, run task node:update")
    if key and not caps.get(key):
        raise HTTPException(409, f"{h.name} does not report {key}")
    return caps


# Agent-hub scope


@router.get("/settings/peers")
async def get_peers(s: Session = Depends(get_db)):
    return policy_json(s)


@router.put("/settings/peers")
async def put_peers(body: PeersIn, request: Request, s: Session = Depends(get_db)):
    """Patch the policy; the first save starts from the defaults. Peer messages still queued
    for a pair that is now blocked are dropped."""
    for key in body.allow or {}:
        m = PAIR.match(key)
        if not m or m.group(1) == m.group(2):
            raise HTTPException(422, f"invalid pair {key}")
    row = s.get(Setting, "peers")
    policy = dict(row.value if row else DEFAULT_PEERS)
    if body.trusted is not None:
        policy["trusted"] = sorted(set(body.trusted))
    allow = dict(policy.get("allow") or {})
    for key, value in (body.allow or {}).items():
        if value is None:
            allow.pop(key, None)
        else:
            allow[key] = value
    policy["allow"] = allow
    if row:
        row.value = policy
    else:
        s.add(Setting(key="peers", value=policy))
    s.commit()
    dropped = drop_blocked(s, get_policy(s))
    out = policy_json(s)
    request.app.state.broker.publish("peers", out)
    return {**out, "dropped": dropped}


def hidden_hosts(s: Session) -> list[str]:
    row = s.get(Setting, "hidden")
    return row.value["hosts"] if row else []


@router.get("/settings/hidden")
async def get_hidden(s: Session = Depends(get_db)):
    """Hosts left out of the sidebar on every device. Messages and pushes are unchanged."""
    return hidden_hosts(s)


@router.put("/settings/hidden")
async def put_hidden(body: HiddenIn, request: Request, s: Session = Depends(get_db)):
    get_host(s, body.host)
    hosts = set(hidden_hosts(s)) - {body.host}
    if body.hidden:
        hosts.add(body.host)
    value = {"hosts": sorted(hosts)}
    row = s.get(Setting, "hidden")
    if row:
        row.value = value
    else:
        s.add(Setting(key="hidden", value=value))
    s.commit()
    request.app.state.broker.publish("hidden", value)
    return value["hosts"]


def tts_json(s: Session) -> dict:
    return {
        "voice": get_voice(s),
        "voices": [{"name": n, "style": st} for n, st in VOICES.items()],
        "configured": Speech.configured(),
        "model": Speech.model(),
    }


@router.get("/settings/tts")
async def get_tts(s: Session = Depends(get_db)):
    return tts_json(s)


@router.put("/settings/tts")
async def put_tts(body: TTSIn, request: Request, s: Session = Depends(get_db)):
    """The hub-wide Gemini voice for "Read aloud" and spoken replies."""
    if body.voice not in VOICES:
        raise HTTPException(422, f"unknown voice {body.voice}")
    row = s.get(Setting, "tts")
    if row:
        row.value = {"voice": body.voice}
    else:
        s.add(Setting(key="tts", value={"voice": body.voice}))
    s.commit()
    out = tts_json(s)
    request.app.state.broker.publish("tts", out)
    return out


# Assistant scope (per host)


def secret_json(row: HostSecret) -> dict:
    """Name, masked value (last 4 characters once long enough) and its change time. No value."""
    v = row.value
    masked = "•••• " + v[-4:] if len(v) >= 12 else "••••"
    return {"name": row.name, "masked": masked, "updated_at": iso(row.updated_at)}


def secret_name(name: str) -> str:
    if not SECRET_NAME.match(name):
        raise HTTPException(422, "a secret name is an env var style name, e.g. GITHUB_TOKEN")
    return name


@router.get("/hosts/{name}/settings")
async def host_settings(name: str, request: Request, s: Session = Depends(get_db)):
    h = get_host(s, name)
    return {
        "host": h.name,
        "capabilities": h.capabilities,
        "info": info_json(request.app.state.local_rules, h, request.app.state.knowledge),
        "jobs": h.jobs or {},
    }


@router.get("/hosts/{name}/settings/secrets")
async def list_secrets(name: str, s: Session = Depends(get_db)):
    h = get_host(s, name)
    rows = s.scalars(select(HostSecret).where(HostSecret.host_id == h.id).order_by(HostSecret.name))
    return {"items": [secret_json(r) for r in rows]}


@router.put("/hosts/{name}/settings/secrets/{secret}")
async def put_secret(name: str, secret: str, body: SecretIn, s: Session = Depends(get_db)):
    """Add or replace one secret of this assistant. Returns it masked."""
    h = get_host(s, name)
    secret = secret_name(secret)
    t = now()
    row = s.scalar(select(HostSecret).where(HostSecret.host_id == h.id, HostSecret.name == secret))
    if row:
        row.value, row.updated_at = body.value, t
    else:
        row = HostSecret(host_id=h.id, name=secret, value=body.value, created_at=t, updated_at=t)
        s.add(row)
    s.commit()
    return secret_json(row)


@router.delete("/hosts/{name}/settings/secrets/{secret}")
async def delete_secret(name: str, secret: str, s: Session = Depends(get_db)):
    h = get_host(s, name)
    row = s.scalar(
        select(HostSecret).where(HostSecret.host_id == h.id, HostSecret.name == secret_name(secret))
    )
    if not row:
        raise HTTPException(404, f"{name} has no secret {secret}")
    s.delete(row)
    s.commit()
    return {"ok": True}


@router.post("/hosts/{name}/settings/refresh")
async def refresh(name: str, body: RefreshIn, request: Request, s: Session = Depends(get_db)):
    """Ask the node to collect these sections again; it answers with PUT /info (same req)."""
    h = get_host(s, name)
    capable(h)
    payload = command("info", parts=list(dict.fromkeys(body.parts)))
    enqueue(request, s, h, payload)
    return {"req": payload["req"]}


@router.post("/hosts/{name}/settings/schedules/{job}/run")
async def run_job(name: str, job: str, request: Request, s: Session = Depends(get_db)):
    """Start a scheduled job now (launchctl kickstart on the node)."""
    if job not in RUN_JOBS:
        raise HTTPException(400, f"{job} cannot be started from the app")
    h = get_host(s, name)
    capable(h, "schedules")
    jobs = ((h.info or {}).get("schedules") or {}).get("jobs") or []
    if not any(j.get("job") == job for j in jobs):
        raise HTTPException(404, f"{h.name} has no {job} job")
    payload = command("kickstart", job=job)
    enqueue(request, s, h, payload)
    return {"req": payload["req"]}


def later_command(request: Request, s: Session, name: str, lid: str, action: str, **fields):
    """Edit, run now or delete one waiting hub-later prompt; the node answers with PUT /info."""
    h = get_host(s, name)
    capable(h, "later")
    items = ((h.info or {}).get("schedules") or {}).get("later") or []
    if not any(i.get("id") == lid for i in items):
        raise HTTPException(404, f"{h.name} has no hub-later prompt {lid}")
    payload = command("later", action=action, id=lid, **fields)
    enqueue(request, s, h, payload)
    return {"req": payload["req"]}


@router.put("/hosts/{name}/settings/later/{lid}")
async def edit_later(
    name: str, lid: str, body: LaterIn, request: Request, s: Session = Depends(get_db)
):
    if body.when is None and body.prompt is None:
        raise HTTPException(400, "nothing to change")
    return later_command(request, s, name, lid, "edit", when=body.when, prompt=body.prompt)


@router.post("/hosts/{name}/settings/later/{lid}/run")
async def run_later(name: str, lid: str, request: Request, s: Session = Depends(get_db)):
    """Type the prompt now, once; it stays waiting for its own time."""
    return later_command(request, s, name, lid, "run")


@router.delete("/hosts/{name}/settings/later/{lid}")
async def delete_later(name: str, lid: str, request: Request, s: Session = Depends(get_db)):
    return later_command(request, s, name, lid, "delete")


@router.put("/hosts/{name}/settings/connectors")
async def toggle_connector(
    name: str, body: ConnectorToggleIn, request: Request, s: Session = Depends(get_db)
):
    """Switch an MCP server on or off for the assistant's project. The node writes its Claude
    config and sends the checked list back (same req); the session applies it on restart."""
    h = get_host(s, name)
    capable(h, "mcp")
    items = ((h.info or {}).get("connectors") or {}).get("items") or []
    found = next((i for i in items if isinstance(i, dict) and i.get("name") == body.name), None)
    if not found:
        raise HTTPException(404, f"{h.name} has no connector {body.name}")
    if found.get("toggle") is not True:
        raise HTTPException(409, f"{body.name} cannot be switched from the app")
    payload = command("connector", name=body.name, enabled=body.enabled)
    enqueue(request, s, h, payload)
    return {"req": payload["req"]}


@router.get("/hosts/{name}/settings/jobs")
async def get_jobs(name: str, s: Session = Depends(get_db)):
    return {"jobs": get_host(s, name).jobs or {}}


@router.put("/hosts/{name}/settings/jobs/{job}")
async def put_job(name: str, job: str, body: JobIn, request: Request, s: Session = Depends(get_db)):
    """Model, effort and schedule of one scheduled job. The node adds the model and effort to the
    job's `[scheduled] <job>` line (`default` = the host's agents setting, nothing is stored) and
    writes the schedule into the job's launchd plist (`default` = the installed schedule)."""
    if job not in RUN_JOBS:
        raise HTTPException(400, f"{job} has no settings")
    h = get_host(s, name)
    if body.model is not None or body.effort is not None or body.schedule is None:
        capable(h, "job_settings")
    if body.schedule is not None:
        capable(h, "job_schedule")
    before = h.jobs or {}
    entry = {**before.get(job, {})}
    for key in ("model", "effort"):
        if (value := getattr(body, key)) is not None:
            entry[key] = value
    entry = {k: v for k, v in entry.items() if v != "default"}
    if body.schedule == "default":
        entry.pop("schedule", None)
    elif body.schedule is not None:
        entry["schedule"] = body.schedule.stored()
    jobs = {k: v for k, v in before.items() if k != job}
    if entry:
        jobs[job] = entry
    queued = jobs != before
    if queued:
        h.jobs = jobs
        s.commit()
        enqueue(request, s, h, {"cmd": "jobs", "jobs": jobs})
    return {"jobs": jobs, "queued": queued}


@router.post("/hosts/{name}/settings/rules/reload")
async def reload_rules(name: str, request: Request, s: Session = Depends(get_db)):
    """Tell the assistant to re-read rules.md and rules.local.md."""
    h = get_host(s, name)
    capable(h, "rules")
    payload = command("raw", text=RULES_RELOAD)
    enqueue(request, s, h, payload)
    return {"req": payload["req"]}


@router.post("/hosts/{name}/settings/knowledge")
async def knowledge_change(
    name: str, body: KnowledgeChangeIn, request: Request, s: Session = Depends(get_db)
):
    """Propose a fact change. The text waits in hub memory for the node to fetch (the queued
    command carries only its req); the node keeps it as a proposal and the assistant asks
    the user to confirm in chat before anything is written."""
    if body.file == "MEMORY.md":
        raise HTTPException(422, "MEMORY.md is the index, it follows the facts")
    if body.op == "add" and not (body.type and body.description and (body.body or "").strip()):
        raise HTTPException(422, "a new fact needs a type, a description and a body")
    h = get_host(s, name)
    capable(h, "knowledge")
    payload = command("knowledge")
    change = body.model_dump(exclude_none=True)
    if body.op == "delete":
        change = {"op": "delete", "file": body.file}
    request.app.state.knowledge_changes.put(payload["req"], {"host": h.name, "change": change})
    enqueue(request, s, h, payload)
    return {"req": payload["req"]}
