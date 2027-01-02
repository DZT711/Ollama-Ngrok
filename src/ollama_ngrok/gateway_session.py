"""Manual qualification notebook. Importing this module never starts services."""
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import subprocess
import sys
import tempfile

import httpx

from .config import binary_path, load_settings
from .gateway import start_gateway
from .lifecycle import Runtime, owns_listener
from .protocols import decode
from .warmup import warmup, WarmupError

LOCAL = "http://127.0.0.1:8000"


class SessionError(RuntimeError):
    """Only fixed diagnostic strings may reach the notebook."""


def _dotenv():
    for path in ("/content/.env", "/content/drive/MyDrive/Ollama-Ngrok/.env", ".env"):
        if Path(path).is_file():
            return Path(path)


def token(path):
    # Resolve aliases by source before canonical-name preference.
    names = ("NGROK_AUTHTOKEN", "NGROK_TOKEN")
    for name in names:
        if os.getenv(name):
            return os.environ[name]
    if path:
        values = {}
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() in names:
                values[key.strip()] = value.strip().strip("'\"")
        for name in names:
            if values.get(name):
                return values[name]
    raise SessionError("Set NGROK_AUTHTOKEN in private configuration before publishing.")


def _load():
    # Preserve an explicit legacy environment override even over a canonical file value.
    if os.getenv("NGROK_TOKEN") and not os.getenv("NGROK_AUTHTOKEN"):
        os.environ["NGROK_AUTHTOKEN"] = os.environ["NGROK_TOKEN"]
    load_settings()


def verify_tunnel(record, expected):
    cfg = record.get("config", {})
    if (not re.fullmatch(r"https://[A-Za-z0-9.-]+", expected) or record.get("public_url") != expected
            or cfg.get("addr") != LOCAL or cfg.get("inspect") is not False):
        raise SessionError("Unverified tunnel destination, TLS or inspection policy. Stop and inspect.")


# A private interpreter isolates pyngrok's process registry, logs and inherited credentials.
# EOF closes the owned agent even if its notebook kernel goes away.
_AGENT = """
import json, logging, sys, tempfile
logging.disable(logging.CRITICAL)
from pyngrok.conf import PyngrokConfig
from pyngrok.ngrok import connect, get_ngrok_process, get_tunnels
with tempfile.TemporaryDirectory() as tmp:
    cfg = PyngrokConfig(config_path=tmp+"/ngrok.yml", config_version="2", monitor_thread=False)
    cfg.auth_token = None  # ngrok reads its environment directly, never an argv flag
    agent = get_ngrok_process(cfg)
    try:
        if agent.proc.poll() is not None:
            raise RuntimeError
        target = connect(addr="http://127.0.0.1:8000", proto="http", schemes=["https"],
                         pyngrok_config=cfg, inspect=False)
        for line in sys.stdin:
            if agent.proc.poll() is not None:
                raise RuntimeError
            current, = get_tunnels(pyngrok_config=cfg)
            if current.public_url != target.public_url or current.name != target.name:
                raise RuntimeError
            print(json.dumps(dict(public_url=current.public_url, config=current.config)), flush=True)
    finally:
        if agent.proc.poll() is None:
            agent.proc.terminate()
        agent.proc.wait(timeout=10)
"""


class Tunnel:
    def __init__(self, auth):
        env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG") if k in os.environ}
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-u", "-c", _AGENT], env=dict(env, NGROK_AUTHTOKEN=auth),
            text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.url = None

    def verify(self):
        p = self.process
        if p.poll() is not None:
            raise SessionError("Tunnel agent exited. Stop and check pyngrok and private credentials.")
        p.stdin.write("check\n")
        p.stdin.flush()
        if not select.select([p.stdout], [], [], 40)[0]:
            raise SessionError("Timed out waiting for the private tunnel agent.")
        line = p.stdout.readline(8192)
        if not line:
            raise SessionError("Tunnel failed. Check pyngrok, ngrok installation and account.")
        record = json.loads(line)
        url = self.url or record["public_url"]
        verify_tunnel(record, url)
        self.url = url
        return url

    def close(self):
        p = self.process
        p.stdin.close()
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            raise SessionError("Tunnel shutdown unconfirmed. Inspect the session before retrying.") from None
        p.stdout.close()


def _check_free(port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            raise SessionError("Occupied loopback port. Stop the original owner in its kernel.") from None


def handoff(previous, runtime, enabled):
    if previous is None or previous is runtime:
        return
    if previous._child is None:
        return
    if not enabled:
        raise SessionError("Stop Playground in its kernel or opt into idle handoff.")
    with previous._guard:
        previous.require_owner()
        if (previous.port != runtime.port or previous.store != runtime.store or previous.quarantined
                or previous.active or previous.queued or getattr(previous, "_gateway", None)):
            raise SessionError("Cannot transfer this owner. Drain and stop it explicitly.")
        previous.stop()


class Session:
    def __init__(self):
        self.runtime = self.worker = self.tunnel = self._credential = None

    def start(self, previous=None, transfer=False):
        _load()
        pins = decode(os.environ.get("GATEWAY_ALLOWED_MODELS", "{}").encode())
        if len(pins) != 1 or os.getenv("GATEWAY_PORT", "8000") != "8000":
            raise SessionError("Set one GATEWAY_ALLOWED_MODELS pin and use port 8000.")
        tag, digest = next(iter(pins.items()))
        flag = os.getenv("GATEWAY_WARMUP", "0")
        if (not re.fullmatch(r"[A-Za-z0-9_./-]+:[A-Za-z0-9_.-]+", tag)
                or not isinstance(digest, str) or not re.fullmatch(r"(?:sha256:)?[a-f0-9]{64}", digest)
                or flag not in ("0", "1")):
            raise SessionError("Check tag, trusted full digest and GATEWAY_WARMUP (0/1).")
        key = os.getenv("GATEWAY_API_KEY") or self._credential or secrets.token_urlsafe(32)
        if (not re.fullmatch("[!-~]{24,}", key) or key in
                [os.getenv(k) for k in ("NGROK_TOKEN", "NGROK_AUTHTOKEN", "ROUTER_API_KEY", "OLLAMA_API_KEY")]):
            raise SessionError("Use a valid dedicated gateway key or leave it empty.")
        if self.runtime is None:
            _check_free(8000)
            candidate = Runtime()
            if not candidate.store.is_dir():
                raise SessionError("Model store unavailable. Mount it and confirm OLLAMA_MODELS.")
            candidate.env["OLLAMA_NO_CLOUD"] = "1"
            candidate.env.setdefault("OLLAMA_CONTEXT_LENGTH", str(candidate.settings["APP_CONTEXT_START"]))
            if not binary_path():
                raise SessionError("Install Ollama first. Check curl, tar and zstd for archive setup.")
            handoff(previous, candidate, transfer)
            self.runtime = candidate
            try:
                candidate.start(install_missing=False)
            except RuntimeError:
                if candidate._child is None:
                    try:
                        Runtime().attach()
                    except RuntimeError:
                        raise SessionError("Check store locks, stale metadata, listener and diagnostics. Never remove locks.") from None
                    raise SessionError("Verified external owner. Drain and stop in its original kernel.") from None
                raise SessionError("Incomplete owner startup. Retry shutdown before starting.") from None
            self.tag, self.digest, self._credential = tag, digest, key
        elif (self.worker is None or not self.worker.thread.is_alive()
              or (tag, digest, key) != (self.tag, self.digest, self._credential)
              or self.runtime.store != Path(os.getenv("OLLAMA_MODELS", "~/.ollama/models")).expanduser().resolve()):
            raise SessionError("Configuration changed or owner stopped. Run shutdown before restarting.")
        if self.worker and (self.worker.gateway.draining or self.worker.gateway.recovering
                            or self.worker.gateway.generation != self.runtime.generation()):
            raise SessionError("Gateway generation unavailable. Wait for recovery or run shutdown.")
        result = warmup(self.runtime, tag, digest, enabled=flag == "1")
        try:
            self.worker = start_gateway(self.runtime, credential=key)
        except RuntimeError:
            raise SessionError("Gateway settings or owner changed. Run shutdown before restarting.") from None
        self.preflight()
        return result

    def preflight(self):
        w = self.worker
        if (not w or not w.thread.is_alive() or w is not self.runtime._gateway
                or w.gateway.draining or w.socket.getsockname() != ("127.0.0.1", 8000)
                or not owns_listener(os.getpid(), 8000)):
            raise SessionError("No verified local gateway. Run local setup first.")
        generation = self.runtime.generation()
        with httpx.Client(base_url=LOCAL, timeout=15, trust_env=False, follow_redirects=False) as client:
            if client.get("/health").status_code != 200 or client.get("/ready").status_code != 401:
                raise SessionError("Local health or authentication check failed.")
            client.headers["Authorization"] = "Bearer " + self._credential
            ready = client.get("/ready")
            if ready.status_code != 200:
                raise SessionError("Gateway unavailable. Check recovery, rate limit and installed pin.")
            data = ready.json()
            models = client.get("/v1/models")
            if (data["generation"] != generation or data["instance"] != w.gateway.instance
                    or data["models"] != {self.tag:self.digest} or models.status_code != 200
                    or [(m["id"], m["digest"]) for m in models.json()["data"]] != [(self.tag, self.digest)]
                    or self.runtime.generation() != generation):
                raise SessionError("Gateway identity or model pin changed. Stop and review.")

    def publish(self):
        self.preflight()
        if self.tunnel is None:
            self.tunnel = Tunnel(token(_dotenv()))
        try:
            return self.tunnel.verify()
        except BaseException:
            self.close_tunnel()
            raise

    def close_tunnel(self):
        if self.tunnel:
            self.tunnel.close()
            self.tunnel = None

    def stop(self):
        self.close_tunnel()
        if self.worker:
            self.worker.stop()
            self.worker = None
        if self.runtime:
            self.runtime.stop()
            if self.runtime._locks or self.runtime._child:
                raise SessionError("Owner cleanup incomplete. Retry shutdown.")
            _check_free(self.runtime.port)
            _check_free(8000)
            self.runtime = self._credential = None


def safe(operation, *args):
    """Discard third-party exceptions before raising to a notebook with verbose tracebacks."""
    try:
        return operation(*args)
    except (SessionError, WarmupError) as exc:
        reason = str(exc)
    except Exception:
        reason = "Operation failed. Check configuration and dependencies, then run shutdown."
    raise RuntimeError(reason)
