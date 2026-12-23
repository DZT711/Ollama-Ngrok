"""Independent ledger fixture verifier. Run in the trusted evaluator checkout only."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

if __package__:
    from . import sql_public as public
else:
    import sql_public as public

SUITE = "ledger-v1"
TASKS = ("repair", "refactor", "handoff")
EDITS = {"balances.sql", "report.sql", "map.json", "regression.json"}
HIDDEN = [
    {"records": [[9, 89, "paid"]], "minimum": 80, "expected": [[9, 89]]},
    {
        "records": [[1, 100, "paid"], [3, 100, "paid"], [1, 250, "pending"]],
        "minimum": 100,
        "expected": [[1, 100], [3, 100]],
    },
    {
        "records": [[2, 110, "paid"], [2, 110, "paid"], [1, 50, "paid"]],
        "minimum": 210,
        "expected": [[2, 220]],
    },
    {"records": [], "minimum": 0, "expected": []},
]


def handoff():
    return [f"{i} {hashlib.sha256(f'{SUITE}-{i}'.encode()).hexdigest()[:12]}" for i in range(2049)]


def baseline(task="repair"):
    if task not in TASKS:
        raise ValueError("task")
    files = {
        "public.py": Path(public.__file__).read_bytes(),
        "balances.sql": public.BALANCES[5].encode(),
        "report.sql": public.REPORTS[3].encode(),
        "TASK.md": f"""# {SUITE} {task}

Map the data flow as a JSON array of the table, view and output SQL filename
in map.json. Repair the two queries in the public dialect. Aggregate paid
cents per account and return totals at or above a supplied minimum, largest
first, breaking ties by ascending account. Add one new failing baseline case
in regression.json using the public format. Run python -I public.py, diagnose
each failure and rerun. Edit only the two SQL files and these two new files.

For refactor, preserve balances.sql verbatim and replace the fixed minimum
while preserving all behavior at 100.
For handoff, read the incident ledger and append the codes at rows 0, 1024
and 2048 to the array. Stop after the first diagnostic and resume from the
workspace without relying on prior chat.
""".encode(),
    }
    if task == "refactor":
        files["balances.sql"] = public.BALANCES[0].encode()
        files["report.sql"] = public.REPORTS[2].encode()
    if task == "handoff":
        files["incident.txt"] = "\n".join(handoff()).encode()
    return files


def mapping(task):
    result = ["ledger", "balances", "report.sql"]
    if task == "handoff":
        result.extend(row.split()[1] for row in handoff()[::1024])
    return result


def write(root, files):
    for name, data in files.items():
        path = root / name
        path.write_bytes(data)
        path.chmod(0o644)


def prepare(root, task="repair"):
    root.mkdir(mode=0o700, exist_ok=False)
    write(root, baseline(task))


def snapshot(root, task):
    """Require a frozen, flat export from a stopped, disposable candidate."""
    original = baseline(task)
    required = original.keys() | EDITS
    files = {}
    directory = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name not in required:
                    raise ValueError("scope")
                info = entry.stat(follow_symlinks=False)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or stat.S_IMODE(info.st_mode) != 0o644
                    or info.st_nlink != 1
                    or info.st_size > 65536
                ):
                    raise ValueError("file type, size or mode")
                fd = os.open(entry.name, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK, dir_fd=directory)
                with os.fdopen(fd, "rb") as stream:
                    if not os.path.samestat(info, os.fstat(fd)):
                        raise ValueError("changed during read")
                    raw = stream.read(65537)
                    if len(raw) != info.st_size:
                        raise ValueError("size")
                    files[entry.name] = raw
    finally:
        os.close(directory)
    if files.keys() != required or any(
        files[name] != original[name] for name in original.keys() - EDITS
    ):
        raise ValueError("missing or protected")
    return files


def git_scope(original, candidate):
    """Build an independent index. Never invoke Git in the candidate directory."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = {"PATH": os.defpath, "HOME": tmp, "GIT_CONFIG_NOSYSTEM": "1"}

        def git(*args):
            return (
                subprocess.check_output(
                    ["git", *args], cwd=root, env=env, timeout=10, stderr=subprocess.DEVNULL
                )
                .decode()
                .strip()
            )

        git("init", "-q", "--template=")
        write(root, original)
        git("add", "-A")
        tree = git("write-tree")
        write(root, candidate)
        git("add", "-A")
        return git("diff", "--cached", "--no-renames", "--name-only", tree).splitlines()


def fingerprint(task):
    original = baseline(task)
    return hashlib.sha256(
        json.dumps(
            {k: hashlib.sha256(v).hexdigest() for k, v in original.items()}, sort_keys=True
        ).encode()
    ).hexdigest()


def verify(root, task="repair"):
    original = baseline(task)
    report = {
        "suite": SUITE,
        "task": task,
        "status": "FAIL",
        "recovery": "UNTESTED",
        "baseline": fingerprint(task),
    }

    def failed(category):
        return dict(report, category=category)

    if public.check(original, public.PUBLIC) or public.check(original, HIDDEN):
        return failed("invalid baseline")
    try:
        files = snapshot(root, task)
        if json.loads(files["map.json"]) != mapping(task):
            return failed("map")
        case = public.regression(files["regression.json"])
        if case in public.PUBLIC or public.check(original, [case]):
            return failed("ineffective regression")
        if not public.check(files, public.PUBLIC):
            return failed("public")
        if not public.check(files, HIDDEN):
            return failed("hidden")
        if not public.check(files, [case]):
            return failed("regression")
    except (OSError, ValueError, RecursionError):
        return failed("invalid export")
    try:
        report["changed"] = git_scope(original, files)
    except (OSError, subprocess.SubprocessError):
        return dict(report, status="UNTESTED", category="git unavailable")
    required = EDITS - {"balances.sql"} if task == "refactor" else EDITS
    if report["changed"] != sorted(required):
        return failed("scope")
    return dict(report, status="PASS")


def record_verified(report, exports, trace, *, trial, source="fixture"):
    """Run inside the trusted checkout, never import candidate code or a returned PASS."""
    if source not in ("fixture", "live") or set(exports) != set(TASKS):
        raise ValueError("Expected all three frozen exports")
    if source == "live":
        report._capture(trial, trace)
        if not report._passed("router", "alias", trial):
            raise ValueError("Missing same-trial client route")
    identities = set()
    for path in exports.values():
        info = Path(path).lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Expected a frozen directory")
        identities.add((info.st_dev, info.st_ino))
    if len(identities) != len(TASKS) or report._exports & identities:
        raise ValueError("Reused workspace")
    report._exports.update(identities)
    pins = {task: fingerprint(task) for task in TASKS}
    artifacts = {task: verify(Path(exports[task]), task) for task in TASKS}
    report._coding(artifacts, trace, pins, trial, source)
    return artifacts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--task", choices=TASKS, default="repair")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.path, args.task)
    else:
        result = verify(args.path, args.task)
        print(json.dumps(result, sort_keys=True))
        raise SystemExit(0 if result["status"] == "PASS" else 1)
