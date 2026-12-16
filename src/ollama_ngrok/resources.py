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
    return dict(container=cgroup(), cpu=os.cpu_count(), ram=dict(total=memory.get("MemTotal"),
                available=memory.get("MemAvailable")), gpu=gpu,
                disk=dict(total=disk.total, available=disk.free, used=disk.used))


def admit(snapshot, estimate, resource="ram", reserve=0):
    """Preflight one allocation without pooling GPUs or reserving resources."""
    if resource not in ("ram", "disk", "gpu") or type(estimate) is not int or estimate <= 0:
        return False
    if type(reserve) is not int or reserve < 0:
        return False
    remaining = snapshot.get("container", {}).get("headroom")
    if resource == "ram" and remaining is not None and estimate + reserve > remaining:
        return False
    pools = snapshot.get("gpu") or [] if resource == "gpu" else [snapshot.get(resource, {})]
    return any((pool.get("available") or 0) >= estimate + reserve for pool in pools)


def cgroup(root=None):
    """Visible Linux v2 hierarchy. Headroom excludes reclaimable cache."""
    result = dict(memory_limit=None, current=None, headroom=None, cpu_limit=None)
    try:
        base = root or Path("/sys/fs/cgroup")
        if root is None:
            line = Path("/proc/self/cgroup").read_text().strip()
            if not line.startswith("0::/") or ".." in Path(line[3:]).parts:
                return result
            root = base / line[4:]
        def read(name):
            try:
                return (root / name).read_text().strip()
            except OSError:
                return ""
        limits, remaining, quotas = [], [], []
        result["current"] = int(read("memory.current"))
        while True:
            limit = read("memory.max")
            if limit.isdecimal():
                limits.append(int(limit))
                remaining.append(max(0, int(limit) - int(read("memory.current"))))
            cpu = read("cpu.max").split()
            if len(cpu) == 2 and cpu[0].isdecimal() and int(cpu[1]) > 0:
                quotas.append(int(cpu[0]) / int(cpu[1]))
            if root == base:
                break
            root = root.parent
        result.update(memory_limit=min(limits, default=None), headroom=min(remaining, default=None),
                      cpu_limit=min(quotas, default=None))
    except (OSError, ValueError):
        pass
    return result
