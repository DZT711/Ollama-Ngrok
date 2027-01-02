"""The dedicated three-cell notebook is fully generated. No model or account defaults."""
import json


def render_gateway(root, core):
    sources = {name:(root/"src/ollama_ngrok"/(name+".py")).read_text(encoding="utf8")
               for name in ("warmup","gateway_session","stream_checks")}
    suite = (root/"docs/r01.postman_collection.json").read_text(encoding="utf8")
    lock = (root/"requirements-gateway.lock").read_text(encoding="utf8")
    first = f'''# 1. Local only. Use a mounted model store and a private .env.
import importlib.metadata, importlib.util, os, sys, shutil, subprocess, tempfile, json
from pathlib import Path
from types import ModuleType
if sys.platform != "linux" or sys.version_info < (3,11):
    raise RuntimeError("Use a Linux kernel with Python 3.11 or newer.")
_lock = {lock!r}
def _dependencies():
    for line in _lock.splitlines():
        if "==" in line and not line.startswith("#"):
            name, version = line.split()[0].split("==")
            try:
                if importlib.metadata.version(name) != version:
                    return False
            except importlib.metadata.PackageNotFoundError:
                return False
    return True

if not _dependencies():
    if globals().get("_r01_session") or globals().get("_runtime"):
        raise RuntimeError("Use a fresh kernel for locked dependency setup.")
    if input("Install locked gateway packages in this kernel? Type INSTALL: ") != "INSTALL":
        raise RuntimeError("Locked dependencies required.")
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)/"requirements.lock"
        path.write_text(_lock)
        if subprocess.run([sys.executable,"-m","pip","install","--require-hashes",
                           "--only-binary=:all:","-r",str(path)],capture_output=True).returncode:
            raise RuntimeError("Locked installation failed. Check Python version and wheel availability.")
    raise RuntimeError("Restart kernel and rerun Cell 1 to load the checked versions.")
_server_core = {core!r}
_support = {sources!r}
_collection = {suite!r}
if "_r01_session" not in globals():
    _server = {{}}
    exec(_server_core, _server)
    _server["gateway_module"]()
    for _name, _src in _support.items():
        _key = _server["_package"]+"."+_name
        _mod = ModuleType(_key)
        _mod.__package__ = _server["_package"]
        exec(compile(_src,_key,"exec"),vars(_mod))
        sys.modules[_key] = _mod
    _lifecycle = sys.modules[_server["_package"]+".gateway_session"]
    _checks = sys.modules[_server["_package"]+".stream_checks"]
    _r01_session = _lifecycle.Session()
    _loaded_r01 = (_server_core, _support, _collection)
elif _loaded_r01 != (_server_core, _support, _collection):
    raise RuntimeError("Stop this gateway and restart kernel before upgrading.")
_missing = [name for name in ("curl","tar","zstd") if not shutil.which(name)]
if _missing:
    print("Missing archive installation tools:", ", ".join(_missing), "Existing installations can still run.")
_previous = globals().get("_runtime")
_transfer = bool(_previous and getattr(_previous,"_child",None) and
                 input("Transfer verified idle Playground ownership? Type HANDOFF: ")=="HANDOFF")
if _transfer:
    _panel_token = None
_status = _lifecycle.safe(_r01_session.start, _previous, _transfer)
print("Authenticated local preflight passed", _status)
'''
    second = '''# 2. Explicit action. No publication on Run All without confirmation.
def _run_checks():
    choice = input("LOCAL for local qualification, HTTPS for public qualification, Enter to skip: ")
    if choice not in ("LOCAL","HTTPS"):
        return
    if not shutil.which("newman"):
        raise RuntimeError("Install a reviewed Newman CLI before qualification.")
    if choice == "HTTPS" and not importlib.util.find_spec("pyngrok"):
        raise RuntimeError("Install pyngrok in this kernel before HTTPS qualification.")
    interrupt = input("Dedicated session only. Type CANCEL to run interruption last: ") == "CANCEL"
    try:
        result = _lifecycle.safe(lambda: _checks.qualify(_r01_session, _collection,
                                 public=choice=="HTTPS", cancel=interrupt))
        import time
        output = Path(f"gateway-r01-{time.time_ns()}.json")
        with output.open("x") as file:
            json.dump(result,file,indent=2,allow_nan=False)
        print("Gateway checks", result["state"], "Newman", result["newman"]["state"],
              "Download from Files:", output.name)
    finally:
        if choice == "HTTPS":
            _lifecycle.safe(_r01_session.close_tunnel)
_run_checks()
'''
    last = '''# 3. Stop only this session. Retain model files.
if "_r01_session" in globals():
    _lifecycle.safe(_r01_session.stop)
print("No active services owned by this gateway session.")
'''
    cells = [dict(cell_type="markdown",id="guide",metadata={},source=[
        "# P0.5 manual gateway qualification\n",
        "Upload or mount private .env first. Pin one installed local tag and trusted digest in GATEWAY_ALLOWED_MODELS. ",
        "See docs/p0.5-r01.md. Cell 2 publishes only on HTTPS confirmation and closes the tunnel after testing. ",
        "Always run Cell 3, including after failures. Never paste credentials into cells."
    ])]
    for name,code in zip(("local","qualify","shutdown"),(first,second,last)):
        cells.append(dict(cell_type="code",id=name,source=code.splitlines(True),metadata={},
                          execution_count=None,outputs=[]))
    return json.dumps(dict(nbformat=4,nbformat_minor=5,cells=cells,
                      metadata=dict(kernelspec=dict(display_name="Python 3",name="python3",
                                                    language="python"))),indent=1,ensure_ascii=False)+"\n"
