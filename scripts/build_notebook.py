"""Update only the marked runtime block in standalone notebook shells."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEGIN = '# Generated runtime core v1'
END = '# End generated core'
NAMES = ('agent-ready-ollama', 'agent-server', 'ollamaNgrokDemo')


def bundle():
    modules = {name: (ROOT / 'src/ollama_ngrok' / (name + '.py')).read_text(encoding='utf8')
               for name in ('config', 'backend', 'resources', 'lifecycle')}
    digest = hashlib.sha256(json.dumps(modules, sort_keys=True).encode()).hexdigest()
    return f'''{BEGIN}
import sys
from types import ModuleType
_core_hash = "{digest}"
if globals().get('_loaded_core', _core_hash) != _core_hash:
    raise RuntimeError("Stop the old owner and restart this kernel before upgrading.")
if '_loaded_core' not in globals():
    _package = '_ollama_embedded_' + _core_hash
    sys.modules[_package] = ModuleType(_package)
    sys.modules[_package].__path__ = []
    for _name, _source in {modules!r}.items():
        _key = _package + '.' + _name
        _module = ModuleType(_key)
        _module.__package__ = _package
        sys.modules[_key] = _module
        exec(compile(_source, _key, "exec"), vars(_module))
    Runtime = _module.Runtime
    Ollama = sys.modules[_package + '.backend'].Ollama
    hardware = sys.modules[_package + '.resources'].hardware
    install_ollama = sys.modules[_package + '.config'].install
    _loaded_core = _core_hash
{END}'''


def render(raw):
    nb = json.loads(raw)
    cell, = [c for c in nb['cells'] if 'runtime-core' in c['metadata'].get('tags', [])]
    source = ''.join(cell['source'])
    prefix, sep, rest = source.partition(BEGIN)
    body, end, suffix = rest.partition(END)
    old = sep + body + end
    meta = cell['metadata']
    if not sep or not end or meta.get('core_hash') != hashlib.sha256(old.encode()).hexdigest():
        raise ValueError('Generated region edited. Review changes before rebuilding.')
    block = bundle()
    meta['core_hash'] = hashlib.sha256(block.encode()).hexdigest()
    cell['source'] = (prefix + block + suffix).splitlines(True)
    return json.dumps(nb, indent=2 if nb["nbformat_minor"] == 0 else 1, ensure_ascii=False) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    for name in NAMES:
        path = ROOT / (name + '.ipynb')
        raw = path.read_bytes()
        result = render(raw).encode()
        if args.check and result != raw:
            raise SystemExit(f'{name} has drifted')
        if result != raw:
            path.write_bytes(result)
