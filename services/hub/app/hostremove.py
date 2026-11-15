"""Removing a host (node) from the hub: its rows go, its token stops working, and its name is
refused by the node API until a new enroll for that name is approved."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import (
    ChecklistItem,
    Delivery,
    DeviceRequest,
    Host,
    HostSecret,
    Message,
    NodeToken,
    PushSub,
    RootRequest,
    SecretDrop,
    Setting,
    Thread,
    ThreadPin,
)

REMOVED = "removed_hosts"


def removed_hosts(s: Session) -> list[str]:
    row = s.get(Setting, REMOVED)
    return row.value["hosts"] if row else []


def set_removed(s: Session, name: str, removed: bool) -> None:
    names = set(removed_hosts(s)) - {name}
    if removed:
        names.add(name)
    row = s.get(Setting, REMOVED)
    value = {"hosts": sorted(names)}
    if row:
        row.value = value
    else:
        s.add(Setting(key=REMOVED, value=value))


def drop_name(s: Session, key: str, name: str) -> None:
    """Take the name out of a hub-wide {"hosts": [...]} setting (hidden)."""
    row = s.get(Setting, key)
    if row and name in row.value.get("hosts", []):
        row.value = {**row.value, "hosts": [n for n in row.value["hosts"] if n != name]}


def remove_host(s: Session, h: Host) -> dict:
    """Delete the host and everything that hangs off it. Threads are per host and lose their
    messages with it, so they go too. Returns counts for the log."""
    tids = list(s.scalars(select(Thread.id).where(Thread.host_id == h.id)))
    counts = {
        "messages": s.execute(delete(Message).where(Message.host_id == h.id)).rowcount,
        "threads": len(tids),
    }
    if tids:
        s.execute(delete(ThreadPin).where(ThreadPin.thread_id.in_(tids)))
        s.execute(delete(ChecklistItem).where(ChecklistItem.thread_id.in_(tids)))
        s.execute(delete(Thread).where(Thread.id.in_(tids)))
    for model in (Delivery, HostSecret, RootRequest, SecretDrop):
        s.execute(delete(model).where(model.host_id == h.id))
    s.execute(delete(NodeToken).where(NodeToken.name == h.name))
    s.execute(
        delete(DeviceRequest).where(DeviceRequest.kind == "node", DeviceRequest.name == h.name)
    )
    for sub in s.scalars(select(PushSub)):
        if h.name in (sub.settings or {}):
            sub.settings = {k: v for k, v in sub.settings.items() if k != h.name}
    drop_name(s, "hidden", h.name)
    set_removed(s, h.name, True)
    s.delete(h)
    s.commit()
    return counts
