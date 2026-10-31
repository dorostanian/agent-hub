"""Set a new PIN straight in the database (not over HTTP), so it only works on the hub machine:
`task pin:reset` asks for it twice, `task pin:reset -- 1234` takes it as an argument. Every device
is signed out and all PIN lockouts are cleared; trusted devices stay trusted and unlock with the
new PIN. A PIN is always set, so /api/auth/setup never opens up again."""

import getpass
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv

from .auth import hash_pin

PIN = re.compile(r"^[0-9]{4}$")  # same rule as the API (routes_auth.PIN)


def ask() -> str:
    pin = getpass.getpass("New PIN (4 digits): ")
    if PIN.match(pin) and getpass.getpass("Same PIN again: ") != pin:
        sys.exit("The two PINs differ. Nothing changed.")
    return pin


def main(argv: list[str]) -> None:
    load_dotenv(os.getenv("HUB_ENV_FILE") or None)
    data = Path(os.getenv("HUB_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
    db = data.resolve() / "hub.db"
    if not db.is_file():
        sys.exit(f"no hub database at {db}")
    with sqlite3.connect(db) as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "pin_lockouts" not in tables:
        sys.exit("the hub has not run its database migrations yet (start it once)")
    pin = argv[0] if argv else ask()
    if not PIN.match(pin):
        sys.exit("A PIN is 4 digits (0-9). Nothing changed.")
    with sqlite3.connect(db) as c:
        value = json.dumps(hash_pin(pin))
        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('pin', ?)", (value,))
        c.execute("DELETE FROM pin_lockouts")
        ended = c.execute("DELETE FROM sessions").rowcount
        c.execute("DELETE FROM device_requests")  # trusted devices stay trusted
    print(f"{db}: new PIN set, {ended} device(s) signed out. Unlock with the new PIN.")


if __name__ == "__main__":
    main(sys.argv[1:])
