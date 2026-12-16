"""Linux runtime settings. Never inherit a public bind or permissive CORS."""
import os
from pathlib import Path
import shutil
import subprocess
import platform
import tempfile


def local_environment(port, store):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    env = os.environ.copy()
    for key in ("GATEWAY_API_KEY", "ROUTER_API_KEY", "OLLAMA_ORIGINS", "NGROK_AUTHTOKEN", "NGROK_TOKEN", "OLLAMA_API_KEY"):
        env.pop(key, None)
    env.update(OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_MODELS=str(store))
    return env


def install(update=False):
    """Reuse a working installation. Validate prerequisites before any download."""
    existing = binary_path()
    if existing and not update:
        return existing
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not arch:
        raise RuntimeError("Automatic installation requires Linux x86_64 or aarch64.")
    missing = [name for name in ("curl", "tar", "zstd") if not shutil.which(name)]
    if missing:
        raise RuntimeError("Install missing tools on the runtime host and retry: " + ", ".join(missing))
    base = Path.home() / ".local/share/ollama-ngrok"
    base.mkdir(parents=True, exist_ok=True)
    target = Path(tempfile.mkdtemp(dir=base))
    current = base / "current"
    stage = "download"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp, "ollama.tar.zst")
            subprocess.run(["curl", "-fsSL", "-o", archive,
                            f"https://ollama.com/download/ollama-linux-{arch}.tar.zst"],
                           check=True, timeout=600, stderr=subprocess.DEVNULL)
            stage = "extraction"
            subprocess.run(["tar", "--zstd", "-xf", archive, "-C", target],
                           check=True, timeout=300, stderr=subprocess.DEVNULL)
        stage = "binary check"
        binary = target / "bin/ollama"
        subprocess.run([binary, "--version"], check=True, timeout=15,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stage = "activation"
        link = target / "current"
        link.symlink_to(target)
        link.replace(current)
        return str(binary)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"Ollama {stage} failed ({type(error).__name__}). "
                           "Check network, archive tools and available disk space.") from None
    finally:
        # Only discard staging owned by this attempt, never the previous installation.
        if current.resolve() != target.resolve():
            shutil.rmtree(target, ignore_errors=True)


def binary_path():
    local = Path.home() / ".local/share/ollama-ngrok/current/bin/ollama"
    return str(local.resolve()) if local.is_file() else shutil.which("ollama")


def load_settings():
    """Resolve notebook settings without evaluating shell code or printing secrets."""
    for path in (Path("/content/.env"), Path("/content/drive/MyDrive/Ollama-Ngrok/.env"), Path(".env")):
        if path.is_file():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                key, sep, value = line.partition("=")
                key = key.strip()
                if sep and key.startswith(("OLLAMA_", "NGROK_", "APP_", "GATEWAY_")) and key.isidentifier():
                    if key not in ("OLLAMA_HOST", "OLLAMA_ORIGINS"):
                        os.environ.setdefault(key, value.strip().strip("'\""))
            return path


DEFAULTS = dict(OLLAMA_NUM_PARALLEL=1, OLLAMA_MAX_LOADED_MODELS=1, OLLAMA_MAX_QUEUE=4,
                APP_CACHE_ENTRIES=256, APP_GENERATION_MAX=4096, APP_CONTEXT_START=4096, APP_CONTEXT_MAX=16384)


def settings(overrides=None, environ=None, dotenv=".env"):
    """Resolve only managed scalar keys. Explicit unknowns are rejected."""
    env = os.environ if environ is None else environ
    values = dict(DEFAULTS)
    if dotenv and Path(dotenv).is_file():
        for line in Path(dotenv).read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() in values:
                values[key.strip()] = value.partition("#")[0].strip().strip("'\"")
    values.update({k: env[k] for k in values if k in env})
    values.update(overrides or {})
    # Native counts use signed machine integers. Context lengths use unsigned token counts.
    import sys
    bounds = dict(OLLAMA_NUM_PARALLEL=sys.maxsize, OLLAMA_MAX_QUEUE=sys.maxsize,
                  OLLAMA_MAX_LOADED_MODELS=sys.maxsize, APP_CACHE_ENTRIES=sys.maxsize,
                  APP_GENERATION_MAX=2**31-1, APP_CONTEXT_START=2**32-1, APP_CONTEXT_MAX=2**32-1)
    for k, v in values.items():
        if (k not in bounds or not str(v).isascii() or not str(v).isdigit()
                or not 1 <= int(v) <= bounds[k]):
            raise ValueError(f"Invalid or unsupported setting {k}")
        values[k] = int(v)
    if values["APP_CONTEXT_START"] > values["APP_CONTEXT_MAX"]:
        raise ValueError("Context start exceeds maximum")
    return values


def pressure_warnings(values, logical_cpus):
    """Capacity hints only. Neither token counts nor CPU counts predict VRAM."""
    hints = []
    if logical_cpus and values["OLLAMA_NUM_PARALLEL"] > logical_cpus:
        hints.append("Parallel sequences exceed available CPUs")
    if values["OLLAMA_MAX_LOADED_MODELS"] > 1:
        hints.append("Concurrent model residency needs measured memory headroom")
    return hints
