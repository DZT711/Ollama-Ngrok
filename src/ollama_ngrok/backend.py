"""Native local inference. Callers own response streams and preserve native errors."""
from collections import OrderedDict
from copy import deepcopy
import hashlib
import json
from typing import Protocol
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler


class _LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


urlopen = build_opener(ProxyHandler({}), _LocalOnly()).open


class Backend(Protocol):
    def version(self) -> str: ...
    def load(self, tag, keep_alive): ...
    def unload(self, tag): ...
    def models(self): ...
    def metadata(self, tag): ...
    def resident(self): ...
    def infer(self, payload, action="chat", timeout=300): ...
    def cancel(self, response): ...


class Registry:
    def __init__(self, limit=256):
        if type(limit) is not int or limit < 1:
            raise ValueError("Invalid cache limit")
        self.limit = limit
        self.rows = OrderedDict()

    def observe(self, tag, digest, meta, version, config):
        if ":" not in tag.split("/")[-1] or not digest or not version:
            raise ValueError("Exact tag, digest and backend version required")
        info = meta.get("model_info") or {}
        details = meta.get("details") or {}
        arch = info.get("general.architecture") or details.get("family")
        key = hashlib.sha256(json.dumps([digest, meta, version, config], sort_keys=True).encode()).hexdigest()
        if self.rows.get(tag, {}).get("key") != key:
            self.rows[tag] = dict(portable=config.get("portable", False), key=key, tag=tag, digest=digest, version=version,
                template_hash=hashlib.sha256(meta["template"].encode()).hexdigest()
                if isinstance(meta.get("template"), str) else None,
                architecture=arch, quantization=details.get("quantization_level"),
                native_context=info.get(f"{arch}.context_length"), tested_context=None,
                metadata=deepcopy(meta), reported=list(meta.get("capabilities") or []),
                inferred={}, tested={})
        self.rows.move_to_end(tag)
        while len(self.rows) > self.limit:
            self.rows.popitem(last=False)
        return deepcopy(self.rows[tag])

    def capability(self, tag, name):
        """Report provenance. Missing advertised flags do not prove lack of support."""
        row = self.rows[tag]
        if name in row["tested"]:
            return "tested", row["tested"][name]
        if name in row["reported"]:
            return "reported", True
        if name in row["inferred"]:
            return "inferred", row["inferred"][name]
        return "unknown", None

    def tested(self, tag, capability, result, context=None, *, key):
        if key != self.rows[tag]["key"]:
            raise ValueError("Stale test result")
        if type(result) is not bool or (context is not None and (type(context) is not int or context <= 0)):
            raise ValueError("Expected boolean observation and optional positive context")
        row = self.rows[tag]
        row["tested"][capability] = result
        if result and context:
            row["tested_context"] = context


class _Response:
    """Hold the generation until the consuming caller closes the response."""
    def __init__(self, raw, runtime, inference):
        self.raw, self.runtime, self.pending = raw, runtime, inference

    def __getattr__(self, key):
        return getattr(self.raw, key)

    def _observe(self, data):
        if self.pending:
            try:
                self.pending = json.loads(data).get("done") is not True
            except (ValueError, AttributeError):
                pass
        return data

    def read(self, *args):
        return self._observe(self.raw.read(*args))

    def __iter__(self):
        for line in self.raw:
            yield self._observe(line)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        runtime, self.runtime = self.runtime, None
        if runtime:
            try:
                self.raw.close()
            finally:
                runtime.release(self.pending)


class Ollama:
    def __init__(self, runtime):
        self.runtime = runtime
        self.generation = runtime.generation()
        self.registry = Registry(runtime.settings["APP_CACHE_ENTRIES"])

    def open(self, action, payload=None, method=None, timeout=10):
        if action not in ("tags", "ps", "version", "show", "chat", "generate", "pull", "delete"):
            raise ValueError("Unsupported native action")
        self.runtime.require_owner()
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(f"http://127.0.0.1:{self.runtime.port}/api/{action}", data=data,
                          method=method, headers={"Content-Type": "application/json"})
        inference = action in ("chat", "generate")
        self.runtime.reserve(self.generation)
        try:
            self.runtime.activate(self.generation, mutation=action in ("pull", "delete"))
        except BaseException:
            self.runtime.release(queued=True)
            raise
        try:
            return _Response(urlopen(request, timeout=timeout), self.runtime, inference)
        except BaseException:
            self.runtime.release(inference)
            raise

    def _json(self, action, payload=None):
        with self.open(action, payload) as response:
            return json.load(response)

    def version(self):
        return self._json("version")["version"]

    def load(self, tag, keep_alive):
        with self.infer({"model": tag, "keep_alive": keep_alive, "stream": False},
                        action="generate") as response:
            return json.load(response)

    def unload(self, tag):
        return self.load(tag, 0)

    def models(self):
        return self._json("tags")["models"]

    def resident(self):
        return self._json("ps")["models"]

    def metadata(self, tag):
        return self._json("show", {"model": tag})

    def inspect(self, tag, *, options=None, hardware=None, suite="local-v1", portable=False):
        def digest():
            return next((m["digest"] for m in self.models() if m["name"] == tag), None)
        before = digest()
        if not before:
            self.registry.rows.pop(tag, None)
            raise ValueError("Exact installed tag required")
        meta = self.metadata(tag)
        if before != digest():
            self.registry.rows.pop(tag, None)
            raise RuntimeError("Model changed during inspection")
        self.registry.limit = self.runtime.settings["APP_CACHE_ENTRIES"]
        config = dict(self.runtime.settings)
        for key in ("OLLAMA_FLASH_ATTENTION", "OLLAMA_KV_CACHE_TYPE", "OLLAMA_CONTEXT_LENGTH"):
            config[key] = self.runtime.env.get(key)
        config.update(portable=portable, options=options, hardware=hardware, suite=suite,
                      generation=None if portable else self.generation)
        return self.registry.observe(tag, before, meta, self.version(), config)

    def infer(self, payload, action="chat", timeout=300):
        if action not in ("chat", "generate"):
            raise ValueError("Expected chat or generate")
        return self.open(action, payload, timeout=timeout)

    def cancel(self, response):
        response.close()
