"""Clear the PIN and sign out every device, straight in the database (not over HTTP), so it
only works on the hub machine: `task pin:reset`. The next open of the app asks for a new PIN."""

import os
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv


def main() -> None:
    load_dotenv(os.getenv("HUB_ENV_FILE") or None)
    data = Path(os.getenv("HUB_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
    db = data.resolve() / "hub.db"
    if not db.is_file():
        sys.exit(f"no hub database at {db}")
    with sqlite3.connect(db) as c:
        c.execute("DELETE FROM settings WHERE key IN ('pin', 'pin_lockout')")
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        ended = c.execute("DELETE FROM sessions").rowcount if "sessions" in tables else 0
        if "device_requests" in tables:  # trusted devices stay trusted
            c.execute("DELETE FROM device_requests")
    print(f"{db}: PIN cleared, {ended} device(s) signed out. Open the app to set a new PIN.")


if __name__ == "__main__":
    main()
