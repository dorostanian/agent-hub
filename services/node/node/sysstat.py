"""CPU and memory of this machine for the hub's sidebar (macOS and Linux)."""

import os

import psutil

GB = 1024**3


def collect() -> dict:
    """CPU % since the previous call (the first call primes the counter and reports 0),
    memory % used (total minus available), load average and memory in GB."""
    mem = psutil.virtual_memory()
    return {
        "cpu": round(psutil.cpu_percent(interval=None), 1),
        "mem": round(mem.percent, 1),
        "load": [round(x, 2) for x in os.getloadavg()],
        "cores": psutil.cpu_count() or 0,
        "mem_used_gb": round((mem.total - mem.available) / GB, 1),
        "mem_total_gb": round(mem.total / GB, 1),
    }
