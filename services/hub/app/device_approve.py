"""Approve a new device or node straight in the database, for when no trusted device is around:
`task device:approve` lists the waiting requests and approves the only one (after a y/N), or
`task device:approve -- <id>` approves that one. Only works on the hub machine."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from . import auth


def main(argv: list[str]) -> None:
    load_dotenv(os.getenv("HUB_ENV_FILE") or None)
    data = Path(os.getenv("HUB_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
    db = data.resolve() / "hub.db"
    if not db.is_file():
        sys.exit(f"no hub database at {db}")
    engine = create_engine(f"sqlite:///{db}")
    if not inspect(engine).has_table("device_requests"):
        sys.exit("the hub has not run its database migrations yet (start it once)")
    with Session(engine) as s:
        waiting = auth.pending(s)
        if not waiting:
            sys.exit("Nothing is waiting. Enter the PIN on the new device first.")
        for r in waiting:
            left = (r.created_at + auth.REQUEST_TTL[r.kind] - auth.now()).total_seconds()
            print(f"#{r.id}  {r.kind} {r.name}  {r.origin}  ({left // 60 + 1:.0f} min left)")
        if argv:
            req = next((r for r in waiting if str(r.id) == argv[0].lstrip("#")), None)
            if not req:
                sys.exit(f"nothing waiting as #{argv[0]}")
        elif len(waiting) == 1:
            req = waiting[0]
            if input(f"Approve #{req.id} ({req.name})? [y/N] ").strip().lower() != "y":
                sys.exit("Not approved.")
        else:
            sys.exit("Several are waiting: task device:approve -- <id>")
        rid, kind, name = req.id, req.kind, req.name
        auth.approve(s, req)
        then = "It signs in within a few seconds." if kind == "device" else "Its token works now."
        print(f"#{rid} {kind} {name} approved. {then}")


if __name__ == "__main__":
    main(sys.argv[1:])
