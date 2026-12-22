"""Private, in-memory Playground sessions. No gateway routes or tool plugins."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from copy import deepcopy
from dataclasses import dataclass, field
import json
import math
import threading
from time import monotonic

from .agent_context import fit
from .agent_tools import ToolExecutionError, ToolRegistry
from .lifecycle import abandoned, managed_inventory, managed_settings
from .resources import hardware


@dataclass
class _Turn:
    messages: list
    remaining: int = 16384
    rounds: int = 0
    calls: int = 0
    correcting: bool = False
    corrected: bool = False
    seconds: float = 300
    seen: set = field(default_factory=set)
    ids: set = field(default_factory=set)


def _object(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("Duplicate key")
    return obj


def _invalid(_):
    raise ValueError("Non-finite JSON")


def _float(raw):
    result = float(raw)
    if not math.isfinite(result):
        raise ValueError("Non-finite JSON")
    return result


def _decode(data):
    return json.loads(data, object_pairs_hook=_object, parse_constant=_invalid, parse_float=_float)


_SCALARS = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}


def _schema(value):
    """Accept closed, flat JSON objects only. No references or remote resolution."""
    if value in (None, "json"):
        return value
    if (
        not isinstance(value, dict)
        or set(value) != {"type", "properties", "required", "additionalProperties"}
        or value["type"] != "object"
        or value["additionalProperties"] is not False
        or not isinstance(value["properties"], dict)
        or not isinstance(value["required"], list)
        or not 1 <= len(value["properties"]) <= 32
        or len(value["required"]) != len(value["properties"])
        or not all(isinstance(k, str) for k in value["required"])
        or set(value["required"]) != value["properties"].keys()
    ):
        raise ValueError("Expected a closed object schema")
    for key, prop in value["properties"].items():
        if (
            not isinstance(key, str)
            or not 1 <= len(key) <= 128
            or not isinstance(prop, dict)
            or set(prop) != {"type"}
            or not isinstance(prop["type"], str)
            or prop["type"] not in _SCALARS
        ):
            raise ValueError("Unsupported schema field")
    return deepcopy(value)


def _final(text, schema):
    if not text.strip():
        raise ValueError("Empty final answer")
    if schema is None:
        return
    value = _decode(text)
    if schema == "json":
        return
    props = schema["properties"]
    if (
        not isinstance(value, dict)
        or value.keys() != props.keys()
        or any(type(value[k]) not in _SCALARS[prop["type"]] for k, prop in props.items())
    ):
        raise ValueError("Answer failed schema validation")


def _pressure(snapshot):
    ram = snapshot["ram"]
    group = snapshot["container"]
    for available, total in [
        (ram.get("available"), ram.get("total")),
        (group.get("headroom"), group.get("memory_limit")),
    ]:
        if available is not None and total and available < total * 0.2:
            raise MemoryError("Host memory reserve reached")
    # GPU occupancy alone cannot distinguish a warm model from competing loads.
    return any(d["available"] < 0.15 * d["total"] for d in snapshot.get("gpu") or [])


class ManagedSession:
    """One model, one owner generation, one caller at a time. Discard to reset."""

    def __init__(
        self,
        runtime,
        tag,
        *,
        output=2048,
        iterations=8,
        max_calls=16,
        seconds=300,
        temperature=0.2,
        top_p=0.9,
        think=None,
        format=None,
        files=None,
        system="",
    ):
        limits = [
            (output, min(runtime.settings["APP_GENERATION_MAX"], 16384)),
            (iterations, 8),
            (max_calls, 16),
            (seconds, 300),
        ]
        if any(type(v) is not int or not 1 <= v <= cap for v, cap in limits):
            raise ValueError("Invalid managed budget")
        if (
            type(temperature) not in (int, float)
            or not 0 <= temperature <= 2
            or type(top_p) not in (int, float)
            or not 0 < top_p <= 1
            or (type(think) is not bool and think not in (None, "low", "medium", "high"))
        ):
            raise ValueError("Invalid generation settings")
        if not isinstance(tag, str) or not tag.rsplit("/", 1)[-1].partition(":")[2]:
            raise ValueError("Select an exact installed tag")
        if not isinstance(system, str) or len(system) > 65536:
            raise ValueError("Invalid system message")
        self._runtime, self._tag = runtime, tag
        self._settings = runtime.settings.copy()
        self._backend = runtime.adapter()
        self._options = dict(temperature=temperature, top_p=top_p, num_predict=output)
        self._modes = {
            k: v for k, v in dict(think=think, format=_schema(format)).items() if v is not None
        }
        self._iterations, self._max_calls, self._seconds = iterations, max_calls, seconds
        self._tools = ToolRegistry(files)
        self._history = [dict(role="system", content=system)] if system else []
        self._events = deque(maxlen=64)
        self._identity = self._pending = self._inflight = None
        self._busy = threading.Lock()
        self._cancel = threading.Event()

    @property
    def history(self):
        return deepcopy(self._history)

    @property
    def events(self):
        return deepcopy(list(self._events.copy()))

    @property
    def resumable(self):
        return not self._busy.locked() and self._pending is not None

    def cancel(self):
        self._cancel.set()

    def _check(self):
        if (abandoned.get() or self._cancel).is_set():
            raise InterruptedError("Managed turn interrupted")
        if monotonic() >= self._deadline:
            raise TimeoutError("Managed deadline")

    def _event(self, phase, **counts):
        self._events.append(
            dict(phase=phase, elapsed_ms=round((monotonic() - self._start) * 1000), **counts)
        )

    def turn(self, prompt):
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 65536:
            raise ValueError("Invalid managed prompt")
        return self._run(prompt)

    def resume(self):
        return self._run(None)

    def _run(self, prompt):
        if not self._busy.acquire(False):
            raise RuntimeError("Turn already running")
        if self._inflight and not self._inflight.done():
            self._busy.release()
            raise RuntimeError("Prior backend call is draining")
        self._start = monotonic()
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="managed-io")
        try:
            if prompt is None:
                if self._pending is None:
                    raise RuntimeError("No checkpoint")
                turn = self._pending
            else:
                prior = {m["tool_call_id"] for m in self._history if m["role"] == "tool"}
                turn = _Turn(
                    self._history + [dict(role="user", content=prompt)], seconds=self._seconds, ids=prior
                )
            self._deadline = self._start + turn.seconds
            self._pending = None
            self._event("started" if prompt else "resumed")
            try:
                return self._loop(turn)
            except (InterruptedError, MemoryError, TimeoutError):
                turn.seconds = self._deadline - monotonic()
                if turn.seconds > 0 and turn.rounds < self._iterations and turn.remaining:
                    self._pending = turn
                self._event(
                    "paused" if self._pending else "exhausted",
                    seconds_left=max(0, int(turn.seconds)),
                    generation_left=turn.remaining,
                )
                raise
            except Exception as exc:
                category = {
                    ToolExecutionError: "tool execution",
                    PermissionError: "permission",
                    ValueError: "validation",
                    RuntimeError: "ownership or limit",
                }.get(type(exc), "backend")
                self._event("failed", category=category, calls=turn.calls)
                raise
        finally:
            self._pool.shutdown(wait=False, cancel_futures=True)
            # Stop can arrive before a scheduled worker starts. Consume it only
            # after this invocation. Late I/O and reads retain the old event.
            self._cancel = threading.Event()
            self._busy.release()

    def _io(self, fn, *args):
        # Cancellation abandons the result. Only the worker closes the response and
        # releases its adapter lease. Never start another call until that completes.
        flag = self._cancel

        def work():
            token = abandoned.set(flag)
            config = managed_settings.set(self._settings)
            try:
                self._check()
                return fn(*args)
            finally:
                managed_settings.reset(config)
                abandoned.reset(token)

        self._inflight = self._pool.submit(work)
        while not self._inflight.done():
            try:
                self._check()
            except (InterruptedError, TimeoutError):
                self._cancel.set()
                self._event("draining")
                raise
            wait([self._inflight], timeout=0.025)
        self._check()
        return self._inflight.result()

    def _inspect(self):
        if self._backend.generation != self._runtime.generation():
            raise RuntimeError("Session owner changed")
        pressure = _pressure(hardware())
        self._check()
        revision = self._runtime.inventory_revision()
        row = self._backend.inspect(self._tag, options=self._options, suite="managed-v1")
        return pressure, row, revision

    def _request(self, turn):
        pressure, row, self._revision = self._io(self._inspect)
        identity = (row["digest"], row["template_hash"])
        if self._identity is not None and self._identity != identity:
            raise RuntimeError("Session model changed")
        self._identity = identity
        if "tools" not in row["reported"] or (
            self._modes.get("think") and "thinking" not in row["reported"]
        ):
            raise ValueError("Required capability unavailable")
        meta = row.get("metadata", {})
        if (
            meta.get("remote_host")
            or meta.get("remote_model")
            or self._tag.endswith((":cloud", "-cloud"))
        ):
            raise PermissionError("Only local models may use managed tools")
        cfg = self._settings
        output = self._options["num_predict"]
        if output > cfg["APP_GENERATION_MAX"] or output > turn.remaining:
            raise RuntimeError("Generation budget exhausted")
        start = cfg["APP_CONTEXT_START"]
        ceiling = min(
            cfg["APP_CONTEXT_MAX"], row["native_context"] or start, row["tested_context"] or start
        )
        tools = self._tools.schemas()
        messages = turn.messages
        if turn.correcting:
            messages = messages + [
                dict(
                    role="user",
                    content=(
                        "The previous tool call was invalid. Use the provided tool schemas or give a final answer."
                    ),
                )
            ]
        overhead = [tools, self._modes]
        projection, window, estimate = fit(
            messages, overhead, start=start, ceiling=ceiling, output=output, pressure=pressure
        )
        self._event(
            "context",
            estimated_input=estimate,
            window=window,
            compacted=projection != messages,
            growth=window > start,
            pressure=pressure,
        )
        return dict(
            model=self._tag,
            stream=False,
            messages=projection,
            tools=tools,
            options=dict(self._options, num_ctx=window),
            **self._modes,
        )

    def _read(self, payload):
        # Compare the pre-inspection revision atomically with lease activation.
        token = managed_inventory.set(self._revision)
        try:
            digests = [m["digest"] for m in self._backend.models() if m["name"] == self._tag]
            if digests != [self._identity[0]]:
                raise RuntimeError("Selected model no longer matches inspection")
            self._check()
            response = self._backend.infer(payload, timeout=max(0.001, self._deadline - monotonic()))
        finally:
            managed_inventory.reset(token)
        with response:
            raw = response.read((1 << 20) + 1)
            if len(raw) > 1 << 20:
                raise ValueError("Managed response too large")
            return _decode(raw)

    def _infer(self, payload, turn):
        self._check()
        turn.rounds += 1
        reserved = self._options["num_predict"]
        turn.remaining -= reserved
        self._event("inference", iteration=turn.rounds)
        data = self._io(self._read, payload)
        self._check()
        if (
            not isinstance(data, dict)
            or data.get("model") != self._tag
            or data.get("done") is not True
            or "error" in data
            or data.get("done_reason") not in (None, "stop")
        ):
            raise ValueError("Incomplete or mismatched managed reply")
        used = data.get("eval_count", reserved)
        if type(used) is not int or not 0 <= used <= reserved:
            raise ValueError("Invalid generation count")
        turn.remaining += reserved - used
        prompt_count = data.get("prompt_eval_count")
        if prompt_count is not None and (type(prompt_count) is not int or prompt_count < 0):
            raise ValueError("Invalid prompt count")
        self._event("response", output_tokens=data.get("eval_count"), prompt_tokens=prompt_count)
        msg = data.get("message")
        if (
            not isinstance(msg, dict)
            or msg.get("role") != "assistant"
            or not isinstance(msg.get("content", ""), str)
        ):
            raise ValueError("Invalid assistant message")
        return msg

    def _batch(self, turn, calls):
        if not isinstance(calls, list) or not calls:
            raise ValueError("Invalid tool list")
        turn.calls += len(calls)
        if turn.calls > self._max_calls:
            raise RuntimeError("Call limit")
        signatures, ids = set(), set()
        for i, call in enumerate(calls):
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                raise ValueError("Invalid call")
            ident = call.setdefault("id", f"local-{len(self._history)}-{turn.rounds}-{i}")
            if not isinstance(ident, str) or ident in ids or ident in turn.ids:
                raise ValueError("Invalid call ID")
            ids.add(ident)
            fn = call["function"]
            if (
                call.keys() - {"id", "type", "function", "index"}
                or call.get("type", "function") != "function"
                or fn.keys() - {"name", "arguments", "index"}
            ):
                raise ValueError("Unsupported tool call")
            key = json.dumps([fn.get("name"), fn.get("arguments")], sort_keys=True, allow_nan=False)
            if key in signatures or key in turn.seen:
                raise RuntimeError("Repeated call without progress")
            signatures.add(key)
        try:
            results = self._tools.execute(calls, self._cancel, self._deadline)
        except (InterruptedError, TimeoutError, MemoryError, ToolExecutionError):
            # A cancelled batch may already have run some or all reads. Keep
            # their fingerprints without publishing partial results on Resume.
            turn.seen.update(signatures)
            raise
        turn.ids.update(ids)
        turn.seen.update(signatures)
        return results

    def _loop(self, turn):
        while turn.rounds < self._iterations:
            self._check()
            msg = self._infer(self._request(turn), turn)
            assistant = dict(role="assistant", content=msg.get("content", ""))
            calls = msg.get("tool_calls", [])
            if calls == []:
                answer = assistant["content"]
                _final(answer, self._modes.get("format"))
                self._check()
                history = turn.messages + [assistant]
                if len(json.dumps(history)) > 1 << 20:
                    raise ValueError("Reset session to free history")
                self._history = history
                self._event("complete", calls=turn.calls)
                return answer
            try:
                results = self._batch(turn, calls)
            except ValueError:
                if turn.corrected:
                    raise
                turn.corrected = turn.correcting = True
                self._event("schema correction")
                continue
            turn.correcting = False
            assistant["tool_calls"] = calls
            turn.messages.extend([assistant, *results])
            self._event("tools complete", count=len(results), tools=[m["tool_name"] for m in results])
        raise RuntimeError("Iteration limit")
