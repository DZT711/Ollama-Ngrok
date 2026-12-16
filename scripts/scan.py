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


if __name__ == '__main__':
    from build_notebook import bundle
    # Only deterministic core and cell digests regenerated from this checkout.
    digests = set()
    for block in (bundle(), bundle(server=True)):
        digests.add(hashlib.sha256(block.encode()).hexdigest())
        digests.add(block.split('_core_hash = "', 1)[1].split('"', 1)[0])
    hits = collections.Counter()
    with tempfile.TemporaryDirectory() as root, default_settings():
        for count, (name, data) in enumerate(inputs('--history' in sys.argv), 1):
            for kind, body in sections(name, data):
                path = Path(root, 'audit.txt')
                path.write_bytes(body)
                for finding in scan_file(str(path)):
                    if name.endswith('.ipynb') and finding.secret_value in digests:
                        continue
                    hits[kind, finding.type] += 1
    print(count, 'inputs', dict(hits))
    sys.exit(bool(hits))
