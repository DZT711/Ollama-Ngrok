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
    for key in ("OLLAMA_ORIGINS", "NGROK_AUTHTOKEN", "NGROK_TOKEN", "OLLAMA_API_KEY"):
        env.pop(key, None)
    env.update(OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_MODELS=str(store))
    return env


def install(update=False):
    """Explicit Linux binary install without registering or restarting system services."""
    if shutil.which("ollama") and not update:
        return shutil.which("ollama")
    arch = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
    base = Path.home() / ".local/share/ollama-ngrok"
    base.mkdir(parents=True, exist_ok=True)
    target = Path(tempfile.mkdtemp(dir=base))
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp, "ollama.tar.zst")
        subprocess.run(["curl", "-fsSL", "-o", archive,
                        f"https://ollama.com/download/ollama-linux-{arch}.tar.zst"], check=True)
        subprocess.run(["tar", "--zstd", "-xf", archive, "-C", target], check=True)
    binary = target / "bin/ollama"
    subprocess.run([binary, "--version"], check=True)
    link = target / "current"
    link.symlink_to(target)
    link.replace(base / "current")
    return str(binary)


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
                if sep and key.startswith(("OLLAMA_", "NGROK_")) and key.isidentifier():
                    if key not in ("OLLAMA_HOST", "OLLAMA_ORIGINS"):
                        os.environ.setdefault(key, value.strip().strip("'\""))
            return path
