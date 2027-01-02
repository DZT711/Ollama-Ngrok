"""Update only the marked runtime block in standalone notebook shells."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEGIN = '# Generated runtime core v1'
END = '# End generated core'
NAMES = ('agent-ready-ollama', 'agent-server', 'ollamaNgrokDemo')


def bundle(server=False, playground=False):
    modules = {name: (ROOT / 'src/ollama_ngrok' / (name + '.py')).read_text(encoding='utf8')
               for name in ('config', 'backend', 'resources', 'lifecycle')}
    if playground:
        for name in ('agent_tools', 'agent_context', 'agent', 'benchmark', 'evaluation'):
            modules[name] = (ROOT / 'src/ollama_ngrok' / (name + '.py')).read_text(encoding='utf8')
    optional = {}
    if server:
        optional = {name: (ROOT / 'src/ollama_ngrok' / (name + '.py')).read_text(encoding='utf8')
                    for name in ('protocols', 'budgets', 'leases', 'gateway')}
    digest = hashlib.sha256(json.dumps({**modules, **optional}, sort_keys=True).encode()).hexdigest()
    runtime_binding = "_module.Runtime"
    if playground:
        runtime_binding = "sys.modules[_package + '.lifecycle'].Runtime\n    ManagedSession = sys.modules[_package + '.agent'].ManagedSession\n    evaluate_installed = _module.measure"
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
    Runtime = {runtime_binding}
    Ollama = sys.modules[_package + '.backend'].Ollama
    hardware = sys.modules[_package + '.resources'].hardware
    install_ollama = sys.modules[_package + '.config'].install
    _optional = {optional!r}
    def gateway_module():
        for name, source in _optional.items():
            key = _package + '.' + name
            if key not in sys.modules:
                module = ModuleType(key)
                module.__package__ = _package
                exec(compile(source, key, "exec"), vars(module))
                sys.modules[key] = module
        return sys.modules[_package + '.gateway']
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
    block = bundle(server=cell.get("id") == "setup" and any(c.get("id") == "gateway" for c in nb["cells"]),
                   playground=cell.get("id") == "b92b5f66")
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
    from gateway_notebook import render_gateway
    path = ROOT / "gateway.ipynb"
    result = render_gateway(ROOT, bundle(server=True)).encode()
    if not path.exists() or result != path.read_bytes():
        if args.check:
            raise SystemExit("gateway has drifted")
        path.write_bytes(result)
