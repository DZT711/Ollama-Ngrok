"""Local snapshots. None means unobserved. Memory and disk units are bytes."""
import os
from pathlib import Path
import shutil
import subprocess


def hardware(path="."):
    memory = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            if key in ("MemTotal", "MemAvailable"):
                memory[key] = int(rest.split()[0]) * 1024
    except (OSError, ValueError):
        pass
    disk = shutil.disk_usage(path)
    gpu = None
    try:
        raw = subprocess.check_output(["nvidia-smi",
            "--query-gpu=index,name,memory.total,memory.free,memory.used",
            "--format=csv,noheader,nounits"], text=True, timeout=3, stderr=subprocess.DEVNULL)
        devices = []
        for row in raw.splitlines():
            index, name, total, free, used = map(str.strip, row.split(","))
            devices.append(dict(index=int(index), name=name, total=int(total)<<20,
                                available=int(free)<<20, used=int(used)<<20))
        gpu = devices
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return dict(cpu=os.cpu_count(), ram=dict(total=memory.get("MemTotal"),
                available=memory.get("MemAvailable")), gpu=gpu,
                disk=dict(total=disk.total, available=disk.free, used=disk.used))


def admit(snapshot, estimate, resource="ram", reserve=0):
    """Preflight one allocation without pooling GPUs or reserving resources."""
    if resource not in ("ram", "disk", "gpu") or type(estimate) is not int or estimate <= 0:
        return False
    if type(reserve) is not int or reserve < 0:
        return False
    pools = snapshot.get("gpu") or [] if resource == "gpu" else [snapshot.get(resource, {})]
    return any((pool.get("available") or 0) >= estimate + reserve for pool in pools)
