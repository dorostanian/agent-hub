"""CPU, memory and battery of this machine for the hub's sidebar (macOS and Linux)."""

import os

import psutil

GB = 1024**3


def battery() -> dict | None:
    """Charge %, plugged in, seconds left on battery (None when unknown or charging); None
    without a battery (desktops, servers)."""
    try:
        b = psutil.sensors_battery()
    except (AttributeError, NotImplementedError, OSError):
        return None
    if b is None:
        return None
    left = b.secsleft if isinstance(b.secsleft, int) and b.secsleft >= 0 else None
    return {"percent": round(b.percent), "plugged": bool(b.power_plugged), "secs_left": left}


def collect() -> dict:
    """CPU % since the previous call (the first call primes the counter and reports 0),
    memory % used (total minus available), load average, memory in GB and the battery (left
    out without one)."""
    mem = psutil.virtual_memory()
    out = {
        "cpu": round(psutil.cpu_percent(interval=None), 1),
        "mem": round(mem.percent, 1),
        "load": [round(x, 2) for x in os.getloadavg()],
        "cores": psutil.cpu_count() or 0,
        "mem_used_gb": round((mem.total - mem.available) / GB, 1),
        "mem_total_gb": round(mem.total / GB, 1),
    }
    if bat := battery():
        out["battery"] = bat
    return out
