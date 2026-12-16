"""Offline detect-secrets audit. Never print matching text, hashes or paths."""
import collections
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from detect_secrets.core.scan import scan_file
from detect_secrets.settings import default_settings


def git(*args):
    return subprocess.check_output(['git', *args])


def inputs(history):
    if history:
        for entry in git('rev-list', '--objects', '--all').splitlines():
            oid, _, path = entry.partition(b' ')
            if git('cat-file', '-t', oid) == b'blob\n':
                yield path.decode(), git('cat-file', 'blob', oid)
        yield 'messages.txt', git('log', '--all', '--format=%B')
    else:
        for name in git('ls-files', '-z').decode().split('\0'):
            if name and Path(name).is_file():
                yield name, Path(name).read_bytes()


def sections(name, data):
    yield 'raw', data
    if name.endswith('.ipynb'):
        nb = json.loads(data)
        yield 'metadata', json.dumps(nb['metadata'], indent=1).encode()
        for cell in nb['cells']:
            yield 'source', ''.join(cell.pop('source')).encode()
            yield 'outputs and state', json.dumps(cell, indent=1).encode()


def verified_lock_values(data):
    """Accept only reviewed Find Skills metadata, verified again offline."""
    # Recheck the public source before changing either pin.
    source = "https://github.com/vercel-labs/skills/commit/aa68c188ed117887708f51c7cc051a837e2f955f"
    digest = "sha256:eef1286b68248a1e06278bc21833a44f61d0bc9bea17a3191cc2a254b15313c7"
    commit = source.rsplit("/", 1)[1]
    expected = digest.split(":")[1]

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate lock key")
        return result

    try:
        lock = json.loads(data, object_pairs_hook=unique)
        entry = lock["skills"]["find-skills"]
        if (lock["version"] != 2 or entry["source"] != "vercel-labs/skills"
                or entry["sourceType"] != "github" or entry["skillPath"] != "skills/find-skills/SKILL.md"
                or entry["commit"] != commit or entry["computedHash"] != expected):
            return set()
        path = Path(".agents/skills/find-skills/SKILL.md")
        if path.is_symlink():
            return set()
        content = path.read_bytes().replace(b"\r\n", b"\n")
    except (OSError, ValueError, KeyError, TypeError):
        return set()
    # Vercel Skills v2 single-file hash uses path, NUL, byte count, NUL, contents.
    actual = hashlib.sha256(b"SKILL.md\0" + str(len(content)).encode() + b"\0" + content).hexdigest()
    if actual != expected:
        return set()
    return {v for v in (commit, expected) if data.count(v.encode()) == 1}


def findings(path, name, body):
    verified = verified_lock_values(body) if name == "skills-lock.json" else set()
    path.write_bytes(body)
    for finding in scan_file(str(path)):
        if finding.type == "Hex High Entropy String" and finding.secret_value in verified:
            continue
        yield finding


if __name__ == '__main__':
    from build_notebook import bundle
    # Only deterministic core and cell digests regenerated from this checkout.
    digests = set()
    for block in (bundle(), bundle(server=True), bundle(playground=True)):
        digests.add(hashlib.sha256(block.encode()).hexdigest())
        digests.add(block.split('_core_hash = "', 1)[1].split('"', 1)[0])
    hits = collections.Counter()
    with tempfile.TemporaryDirectory() as root, default_settings():
        for count, (name, data) in enumerate(inputs('--history' in sys.argv), 1):
            for kind, body in sections(name, data):
                path = Path(root, 'audit.txt')
                for finding in findings(path, name, body):
                    if name.endswith('.ipynb') and finding.secret_value in digests:
                        continue
                    hits[kind, finding.type] += 1
    print(count, 'inputs', dict(hits))
    sys.exit(bool(hits))
