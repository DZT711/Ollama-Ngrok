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
    container = cgroup()
    try:
        affinity = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        affinity = None
    def smallest(*items):
        return min((x for x in items if x is not None), default=None)
    effective = dict(cpu=smallest(affinity, container["cpu_limit"]),
                     ram=smallest(memory.get("MemAvailable"), container["headroom"]))
    return dict(container=container, affinity=affinity, effective_upper_bounds=effective, cpu=os.cpu_count(), ram=dict(total=memory.get("MemTotal"),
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
    result = dict(version=None, memory_limit=None, current=None, headroom=None, cpu_limit=None)
    try:
        base = root or Path("/sys/fs/cgroup")
        if root is None:
            line = Path("/proc/self/cgroup").read_text().strip()
            if not line.startswith("0::/"):
                return legacy_groups(line.splitlines(), base)
            if ".." in Path(line[3:]).parts:
                return result
            root = base / line[4:]
        result["version"] = 2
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


def legacy_groups(lines, base=Path("/sys/fs/cgroup")):
    """Standard Linux v1 controller mounts. Walk visible parent constraints."""
    result = dict(version=1, memory_limit=None, current=None, headroom=None, cpu_limit=None)
    for line in lines:
        _, controllers, path = line.split(":", 2)
        if ".." in Path(path).parts:
            continue
        for kind in ("memory", "cpu"):
            if kind not in controllers.split(","):
                continue
            mount = base / controllers
            if not mount.exists():
                mount = base / kind
            node = mount / path.lstrip("/")
            def number(name):
                return int((node / name).read_text())
            limits, remaining = [], []
            try:
                if kind == "memory":
                    result["current"] = number("memory.usage_in_bytes")
                while True:
                    if kind == "memory":
                        limit = number("memory.limit_in_bytes")
                        if limit < 2**63 - 65536:
                            limits.append(limit)
                            remaining.append(max(0, limit - number("memory.usage_in_bytes")))
                    else:
                        quota = number("cpu.cfs_quota_us")
                        if quota > 0:
                            limits.append(quota / number("cpu.cfs_period_us"))
                    if node == mount:
                        break
                    node = node.parent
                if kind == "memory":
                    result.update(memory_limit=min(limits, default=None), headroom=min(remaining, default=None))
                else:
                    result["cpu_limit"] = min(limits, default=None)
            except (OSError, ValueError, ZeroDivisionError):
                continue
    return result
