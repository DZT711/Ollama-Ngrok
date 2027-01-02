"""One Linux Ollama child per loopback port and model store, across local kernels."""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import selectors
import socket
import subprocess
import threading
import time

from .config import binary_path, local_environment, install, settings


managed_inventory = ContextVar("managed_inventory", default=None)
managed_settings = ContextVar("managed_settings", default=None)
abandoned = ContextVar("abandoned", default=None)


def _check_transition():
    flag = abandoned.get()
    if flag is not None and flag.is_set():
        raise RuntimeError("Request retired")


def identity(pid):
    proc = Path(f"/proc/{pid}")
    # stat field 22 follows the parenthesized command, which may contain spaces.
    ticks = (proc / "stat").read_text().rsplit(")", 1)[1].split()[19]
    return [ticks, os.readlink(proc / "exe")]


def owns_listener(pid, port):
    nodes = set()
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            nodes.add(os.readlink(fd))
        except FileNotFoundError:
            continue
    for row in Path("/proc/net/tcp").read_text().splitlines()[1:]:
        fields = row.split()
        if fields[1] == f"0100007F:{port:04X}" and fields[3] == "0A":
            return f"socket:[{fields[9]}]" in nodes
    return False


class Runtime:
    def __init__(self, port=11434, store=None, executable=None):
        self.port = port
        self.store = Path(store or os.getenv("OLLAMA_MODELS") or "~/.ollama/models").expanduser().resolve()
        self.env = local_environment(port, self.store)
        self._configure(settings())
        self.executable = executable or binary_path()
        self.root = Path(f"/tmp/ollama-ngrok-{os.getuid()}")
        self.root.mkdir(mode=0o700, exist_ok=True)
        stat = self.root.lstat()
        if self.root.is_symlink() or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
            raise RuntimeError("Unsafe runtime directory")
        self.record = self.root / f"{port}.json"
        self._locks = []
        self._child = self._state = None
        self._guard = threading.RLock()
        self._stopping = False
        self._recovery = None

        self.active = self.queued = 0
        self._inventory_revision = 0
        self._mutating = False
        self.quarantined = False
        self._adapter = None
        self._portable_registry = None
        self._events = deque(maxlen=32)
        self._event_lock = threading.Lock()
        self._reader = None
        self._done = threading.Event()

    def adapter(self):
        from .backend import Ollama
        with self._guard:
            if self._adapter is None:
                self._adapter = Ollama(self)
                if self._portable_registry is not None:
                    self._adapter.registry = self._portable_registry
                self._portable_registry = self._adapter.registry
            return self._adapter

    def generation(self):
        with self._guard:
            self.require_owner()
            return self._state["generation"]

    def reserve(self, generation):
        with self._guard:
            if self.quarantined or generation != self.generation():
                raise RuntimeError("Retired runtime")
            _check_transition()
            self.queued += 1

    def inventory_revision(self):
        with self._guard:
            if self._mutating:
                raise RuntimeError("Model inventory is changing")
            return self._inventory_revision

    @contextmanager
    def model_mutation(self):
        """Hold the same exclusive lease for notebook CLI pulls and removals."""
        generation = self.generation()
        self.reserve(generation)
        try:
            self.activate(generation, mutation=True)
        except BaseException:
            self.release(queued=True)
            raise
        try:
            yield
        finally:
            self.release()

    def activate(self, generation, *, mutation=False):
        with self._guard:
            if self.quarantined or generation != self.generation():
                raise RuntimeError("Stale request")
            _check_transition()
            expected = managed_settings.get()
            if expected is not None and expected != self.settings:
                raise RuntimeError("Managed settings changed")
            if self._mutating or (mutation and self.active):
                raise RuntimeError("Model mutation requires exclusive access")
            if self.active >= self.settings["OLLAMA_NUM_PARALLEL"]:
                raise RuntimeError("Runtime busy")
            revision = managed_inventory.get()
            if revision is not None and revision != self._inventory_revision:
                raise RuntimeError("Inventory changed since model inspection")
            if self.queued <= 0:
                raise RuntimeError("No queued reservation")
            if mutation:
                self._mutating = True
                self._inventory_revision += 1
            self.queued -= 1
            self.active += 1

    def release_gateway(self, gateway, generation, uncertain, queued):
        """Only a cancelled inference on our registered gateway can request a restart."""
        with self._guard:
            if not self._state or self._state["generation"] != generation:
                raise RuntimeError("Stale lease")
            if (uncertain and not queued and not self.quarantined
                    and getattr(getattr(self, "_gateway", None), "gateway", None) is gateway):
                self._recovery = gateway
                gateway.recovering = True
            self.release(uncertain, queued=queued)

    def release(self, uncertain=False, *, queued=False):
        with self._guard:
            if (self.queued if queued else self.active) <= 0:
                raise RuntimeError("No reservation to release")
            if queued:
                self.queued -= 1
            else:
                self.active -= 1
                self._mutating = False  # A mutation is always the only active lease.
            self.quarantined |= uncertain
            if self.quarantined and not (self.active or self.queued):
                self._log("uncertain completion, retiring owner")
                gateway, self._recovery = self._recovery, None
                if gateway is None:
                    self.stop()
                else:
                    gateway.retire_and_recover()

    def _idle(self):
        if self.active or self.queued:
            raise RuntimeError("Requests outstanding. Drain before changing runtime.")

    def _configure(self, values):
        self.settings = values
        self.env.update({k: str(v) for k, v in values.items() if k.startswith("OLLAMA_")})

    def apply(self, changes):
        """Apply to an idle owned runtime. Roll back and re-probe on failure."""
        with self._guard:
            self._idle()
            previous = self.settings.copy()
            candidate = settings({**previous, **changes}, {}, None)
            self.require_owner()
            if all(candidate[k] == previous[k] for k in previous if k.startswith("OLLAMA_")):
                self._configure(candidate)
                return
            self.stop()
            self._configure(candidate)
            try:
                self.start()
            except BaseException:
                self._configure(previous)
                self.start()
                raise

    def _log(self, event):
        with self._event_lock:
            self._events.append((round(time.monotonic(), 3), event))

    def diagnostics(self):
        """Local monotonic timestamps and bounded event codes, never child output."""
        with self._event_lock:
            return tuple(self._events)

    def _drain(self, pipe):
        # Fixed chunks handle long unterminated lines without retaining prompts or secrets.
        markers = (b"permission denied", b"address already in use", b"out of memory",
                   b"no space left on device", b"failed to load", b"cuda error")
        carry = b""
        with selectors.DefaultSelector() as selector:
            selector.register(pipe, selectors.EVENT_READ)
            while not self._done.is_set():
                if not selector.select(.1):
                    continue
                chunk = os.read(pipe.fileno(), 4096)
                if not chunk:
                    return
                data = carry + chunk.lower()
                for marker in markers:
                    if marker in data:
                        self._log(marker.decode())
                carry = data[-24:]

    def _finish_reader(self):
        if self._reader and self._reader.ident is not None:
            # Normally the pipe reaches EOF. Descendants may retain its write end.
            self._reader.join(.2)
            self._done.set()
            self._reader.join(1)
            if self._reader.is_alive():
                raise RuntimeError("Diagnostic reader still active. Retry Stop.")
        self._reader = None
        if self._child.stdout:
            self._child.stdout.close()

    def _acquire(self):
        store_id = hashlib.sha256(os.fsencode(self.store)).hexdigest()
        for key in (self.port, store_id):
            lock = (self.root / f"{key}.lock").open("a")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                lock.close()
                raise RuntimeError("Port or model store already owned") from error
            self._locks.append(lock)

    def _probe(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1)
        try:
            conn.request("GET", "/api/version")
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError("Unexpected version response")
            try:
                payload = json.loads(response.read(4096))
            except ValueError:
                raise RuntimeError("Invalid backend version response") from None
            version = payload.get("version") if isinstance(payload, dict) else None
            if not isinstance(version, str) or not version:
                raise RuntimeError("Missing backend version")
            return version
        finally:
            conn.close()

    def _verify(self, state):
        try:
            pid = state["pid"]
            if (state["origin"] != self.env["OLLAMA_HOST"]
                    or state["store"] != str(self.store)
                    or state["identity"] != identity(pid)
                    or state["owner"] != identity(state["kernel"])
                    or int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1]) != state["kernel"]
                    or not owns_listener(pid, self.port)
                    or state["version"] != self._probe()
                    or state != json.loads(self.record.read_text())):
                raise RuntimeError("Runtime identity mismatch")
        except (OSError, KeyError, ValueError, TypeError, http.client.HTTPException) as error:
            raise RuntimeError("Stale runtime record") from error

    def attach(self):
        with self._guard:
            if self._child:
                raise RuntimeError("Already an owner")
            try:
                state = json.loads(self.record.read_text())
            except (OSError, ValueError) as error:
                raise RuntimeError("No valid owner record") from error
            try:
                with (self.root / f"{self.port}.lock").open("a") as check:
                    try:
                        fcntl.flock(check, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        self._verify(state)
                    else:
                        raise RuntimeError("Owner lock missing")
            except OSError as error:
                raise RuntimeError("Cannot verify runtime lock") from error
            self._state = state
            return json.loads(json.dumps(state))

    def require_owner(self):
        with self._guard:
            if (self._stopping or not self._child or not self._state or self._state["kernel"] != os.getpid()
                    or self._child.poll() is not None):
                raise RuntimeError("Start the local owner first. Attachments are read-only.")
            self._verify(self._state)

    def status(self):
        with self._guard:
            if not self._state:
                return "offline"
            self._verify(self._state)
            return ("owner" if self._child else "inspection", self._state["generation"])

    def running(self):
        try:
            self.require_owner()
            return True
        except RuntimeError:
            return False

    def start(self, timeout=15, *, install_missing=False):
        with self._guard:
            if self._state:
                self.require_owner()
                return json.loads(json.dumps(self._state))
            if self._child:
                raise RuntimeError("Shutdown incomplete. Retry Stop.")
            try:
                self._log("checking ownership")
                self._acquire()
                with socket.socket() as probe:
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    try:
                        probe.bind(("127.0.0.1", self.port))
                    except OSError as error:
                        raise RuntimeError("Port occupied. Refusing to replace listener.") from error
                if not self.executable and install_missing:
                    self.executable = install()
                if not self.executable:
                    raise RuntimeError("Install Ollama first")
                self._child = subprocess.Popen(
                    [self.executable, "serve"], env=self.env, start_new_session=True,
                    pass_fds=tuple(lock.fileno() for lock in self._locks),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self._done.clear()
                self._reader = threading.Thread(target=self._drain, args=(self._child.stdout,),
                                                name="ollama-diagnostics", daemon=True)
                self._reader.start()
                self._log("waiting for listener")
                pid = self._child.pid
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline and self._child.poll() is None:
                    if owns_listener(pid, self.port):
                        try:
                            version = self._probe()
                        except (OSError, http.client.HTTPException):
                            self._log("version probe retry")
                            time.sleep(.05)
                            continue
                        state = dict(generation=secrets.token_hex(16), kernel=os.getpid(),
                                     owner=identity(os.getpid()), pid=pid, identity=identity(pid),
                                     origin=self.env["OLLAMA_HOST"], store=str(self.store), version=version)
                        tmp = self.record.with_suffix(".tmp")
                        self._state = state
                        try:
                            tmp.write_text(json.dumps(state))
                            tmp.replace(self.record)
                        finally:
                            tmp.unlink(missing_ok=True)
                        self._log("ready")
                        return json.loads(json.dumps(state))
                    time.sleep(.05)
                code = self._child.poll()
                reason = "startup deadline exceeded" if code is None else f"exited with status {code}"
                self._log(reason)
                raise RuntimeError(f"Ollama {reason}. Inspect runtime.diagnostics().")
            except BaseException as error:
                self._log("start failed: " + type(error).__name__[:48])
                self.stop()
                raise

    def stop(self):
        with self._guard:
            self._idle()
            child = self._child
            if child:
                if self._state and self._state["kernel"] != os.getpid():
                    raise RuntimeError("Only the original owner can stop this runtime")
                if child.poll() is None and not self._stopping:
                    try:
                        if self._state and identity(child.pid) != self._state["identity"]:
                            raise RuntimeError("Process identity changed. Refusing to signal.")
                    except FileNotFoundError:
                        # An exiting child can lose /proc/PID/exe before it is reaped.
                        child.wait(timeout=10)
                    else:
                        child.terminate()
                        self._stopping = True
                child.wait(timeout=10)
                self._finish_reader()
                self._stopping = False
                if self._state and self.record.exists():
                    try:
                        generation = json.loads(self.record.read_text()).get("generation")
                    except (ValueError, AttributeError):
                        generation = None
                    if generation == self._state["generation"]:
                        self.record.unlink(missing_ok=True)
                self._log(f"stopped: {child.returncode}")
            if self._portable_registry is not None:
                for row in self._portable_registry.rows.values():
                    if not row.get("portable"):
                        row.update(tested={}, tested_context=None, inferred={})
            self._child = self._state = self._adapter = None
            self.quarantined = False
            while self._locks:
                self._locks.pop().close()


def retire_legacy(namespace):
    """Disable the old notebook controller without killing a shared ngrok agent."""
    old = namespace.get("ngrok_controller")
    if old is not None:
        with old._lock:
            old._stop.set()
            old._check = old.start = old.stop = lambda *a, **kw: False
        raise RuntimeError("Legacy controller retired. Verify tunnel closure and restart kernel.")
    if namespace.get("ollama_server") is not None:
        raise RuntimeError("Retire the previous server and restart this kernel first.")
