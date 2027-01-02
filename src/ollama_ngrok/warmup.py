"""Opt-in local preflight. No pulls, retries, evidence promotion or gateway policy changes."""
import os
import re
from time import monotonic

from .budgets import check_budget, _default
from .lifecycle import managed_inventory, managed_settings
from .protocols import decode


class WarmupError(RuntimeError):
    """Safe for a notebook status line."""


def warmup(runtime, tag, digest, *, enabled=False):
    """Confirm a local pin and optionally heat it before gateway traffic."""
    start = monotonic()
    phase = "configuration"
    try:
        if (type(enabled) is not bool or not re.fullmatch(r"(?:sha256:)?[a-f0-9]{64}", digest)
                or ":" not in tag.rsplit("/", 1)[-1] or tag.endswith((":cloud", "-cloud"))):
            raise ValueError
        timeout = int(os.getenv("GATEWAY_WARMUP_TIMEOUT", "300"))
        keep = os.getenv("GATEWAY_WARMUP_KEEP_ALIVE", runtime.env.get("OLLAMA_KEEP_ALIVE", "30m"))
        if not 1 <= timeout <= 900 or (enabled and not re.fullmatch(r"[1-9][0-9]{0,4}[smh]", keep)):
            raise ValueError
        deadline = start + timeout

        phase = "owner or installed model pin"
        backend = runtime.adapter()
        revision, settings = runtime.inventory_revision(), runtime.settings.copy()
        row = backend.inspect(tag, suite="gateway-warmup-v1")
        meta = row["metadata"]
        if row["digest"] != digest or meta.get("remote_host") or meta.get("remote_model"):
            raise ValueError
        phase = "model context or generation budget"
        context = settings["APP_CONTEXT_START"]
        owner_context = int(runtime.env.get("OLLAMA_CONTEXT_LENGTH", context))
        if _default(meta.get("parameters") or "", "num_ctx", owner_context) != context:
            raise ValueError
        options = dict(num_ctx=context, num_predict=min(32, settings["APP_GENERATION_MAX"]), temperature=0)
        body = dict(model=tag, stream=False, options=options, keep_alive=keep,
                    messages=[dict(role="user", content="Return exactly 123.")])
        if "thinking" in row["reported"]:
            body["think"] = False
        check_budget(body, meta, settings, owner_context)

        def resident():
            matches = [m for m in backend.resident() if m["name"] == tag or m.get("digest") == digest]
            if not matches:
                return False
            entry, = matches
            if entry["name"] != tag or entry["digest"] != digest:
                raise ValueError
            if entry.get("context_length") != context:
                if enabled:
                    return False  # An explicit warm-up can reload the configured window.
                raise ValueError
            return True

        def verify():
            if ([m["digest"] for m in backend.models() if m["name"] == tag] != [digest]
                    or runtime.inventory_revision() != revision or runtime.generation() != backend.generation
                    or runtime.settings != settings):
                raise ValueError
            if monotonic() >= deadline:
                raise TimeoutError

        phase = "installed pin or residency"
        hot = resident()
        verify()
        result = dict(state="resident" if hot else "installed", loaded=False, context=context)
        if enabled and not hot:
            phase = "loading"
            runtime._log("warm-up loading")
            inventory = managed_inventory.set(revision)
            config = managed_settings.set(settings)
            try:
                # Use the normal runtime lease. An uncertain close follows the owner's quarantine policy.
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError
                with backend.infer(body, timeout=remaining) as response:
                    raw = response.read(65537)
                    if len(raw) > 65536:
                        raise ValueError
                    reply = decode(raw)
            finally:
                managed_settings.reset(config)
                managed_inventory.reset(inventory)
            if (reply.get("done") is not True or reply.get("model") != tag or "error" in reply
                    or reply.get("message", {}).get("role") != "assistant"
                    or reply["message"].get("tool_calls")
                    or reply.get("done_reason") not in ("stop", "length")):
                raise ValueError
            load = reply.get("load_duration")
            if type(load) is int and load >= 0:
                result["load_seconds"] = load / 1e9
            phase = "post-load residency or pin"
            if not resident():
                raise ValueError
            verify()
            result["loaded"] = True
        if enabled:
            result["state"] = "ready"
        return dict(result, elapsed_seconds=round(monotonic() - start, 3))
    except Exception as exc:
        reason = "timeout" if isinstance(exc, TimeoutError) else "failed"
        raise WarmupError(f"Warm-up {reason} during {phase} after {monotonic() - start:.2f}s") from None
