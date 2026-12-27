"""Explicit local probes only. Results need identity/provenance before use as evidence."""

import base64
import json
import struct
from time import monotonic
from threading import Event
import zlib

from .agent import ManagedSession, _decode, _pressure
from .agent_context import fit
from .agent_tools import ToolRegistry
from .lifecycle import managed_inventory, managed_settings
from .resources import hardware

CASES = tuple(f"T{i:02}" for i in range(1, 24))
MANAGED = frozenset({"T09", "T12", "T18", "T19", "T20", "T22", "T23"})
_TOOLS = MANAGED | {"T08", "T10", "T11"}
_SCHEMA = dict(
    type="object",
    properties={"answer": {"type": "integer"}},
    required=["answer"],
    additionalProperties=False,
)
_LOOKUPS = [("lookup", {"key": key}) for key in ("alpha", "beta")]
_ADD = ("calculator", dict(a=42, op="+", b=7))
_PRODUCT = ("calculator", dict(a=6, op="*", b=7))


def _red_image():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", 64, 64, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + b"\xff\0\0" * 64) * 64))
        + chunk(b"IEND", b"")
    )
    return base64.b64encode(png).decode("ascii")


def _calls(message):
    calls = message.get("tool_calls", [])
    if not isinstance(calls, list):
        raise ValueError("Invalid tool call array")
    result = []
    for call in calls:
        fn = call["function"]
        if call.get("type", "function") != "function" or type(fn["arguments"]) is not dict:
            raise ValueError("Invalid tool call")
        result.append((fn["name"], fn["arguments"]))
    return result


def _user(text, **fields):
    return dict(role="user", content=text, **fields)


class _Probe:
    def __init__(self, runtime, tag, window, output):
        self.runtime, self.tag, self.window, self.output = runtime, tag, window, output
        self.metrics, self.samples = {}, []

    def usage(self):
        # Never sum partial counters across a multi-request test.
        for key in (
            "estimated_tokens",
            "prompt_tokens",
            "output_tokens",
            "prompt_seconds",
            "generation_seconds",
        ):
            if self.samples and all(sample.get(key) is not None for sample in self.samples):
                self.metrics[key] = sum(sample[key] for sample in self.samples)
        return self.metrics

    def ask(self, prompt, *, stream=False, **fields):
        messages = [_user(prompt)] if isinstance(prompt, str) else prompt
        options = dict(num_ctx=self.window, num_predict=self.output, temperature=0)
        payload = dict(model=self.tag, messages=messages, stream=stream, options=options, **fields)
        start = monotonic()
        text, size, terminal = [], 0, False
        with self.runtime.adapter().infer(payload) as response:
            for raw in response if stream else [response.read((1 << 20) + 1)]:
                size += len(raw)
                if size > (1 << 20) or terminal:
                    raise ValueError("Excess response")
                data = _decode(raw)
                msg = data["message"]
                if (
                    data["model"] != self.tag
                    or "error" in data
                    or type(data["done"]) is not bool
                    or msg["role"] != "assistant"
                    or not isinstance(msg.get("content", ""), str)
                    or data.get("truncated", False) is not False
                    or data.get("done_reason") not in (None, "stop")
                ):
                    raise ValueError("Invalid native reply")
                if msg.get("tool_calls") and "tools" not in fields:
                    raise ValueError("Unexpected tool call")
                content = msg.get("content", "")
                if stream and content.strip():
                    self.metrics.setdefault("ttft", monotonic() - start)
                text.append(content)
                terminal = data["done"]
            if not terminal:
                raise ValueError("Missing completion")
        if stream:
            self.metrics["stream_seconds"] = monotonic() - start
            load = data.get("load_duration")
            if type(load) is int and load >= 0:
                self.metrics["stream_load_seconds"] = load / 1e9
        # A proxy for template + messages + schemas, never an actual token count.
        rendered = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        sample = {"estimated_tokens": (len(rendered.encode()) + 2) // 3}
        for src, dest in (("prompt_eval", "prompt"), ("eval", "output")):
            count, duration = data.get(src + "_count"), data.get(src + "_duration")
            if count is not None:
                if type(count) is not int or not 0 <= count <= (
                    self.output if src == "eval" else self.window
                ):
                    raise ValueError("Invalid token count")
                sample[dest + "_tokens"] = count
            if type(duration) is int and duration > 0:
                sample["prompt_seconds" if src == "prompt_eval" else "generation_seconds"] = (
                    duration / 1e9
                )
        self.samples.append(sample)
        return dict(msg, content="".join(text).strip())

    def check_calls(self, actual, expected):
        selected = [x[0] for x in actual] == [x[0] for x in expected]
        valid = (
            selected
            and actual == expected
            and all(
                type(args[k]) is type(v)
                for (_, args), (_, values) in zip(actual, expected)
                for k, v in values.items()
            )
        )
        self.metrics.update(selection=int(selected), arguments=int(valid))
        return valid

    def managed(self, case):
        files = {"note.txt": "code = Q71", "archive.txt": "Mock retrieval: city = Bergen"}
        sessions = []

        def new():
            session = ManagedSession(
                self.runtime, self.tag, output=self.output, temperature=0, files=files
            )
            sessions.append(session)
            return session

        s = new()
        try:
            if case == "T09":
                answer = s.turn(
                    "Call lookup for alpha then beta in one batch. After their results, "
                    "call calculator to add them in that order. Return just the sum."
                )
                groups = [_calls(m) for m in s.history if m.get("tool_calls")]
                return groups == [_LOOKUPS, [_ADD]] and answer.strip() == "49"
            if case in ("T12", "T22"):
                answer = s.turn("Call lookup for alpha exactly once. Reply only with the number.")
                if (
                    answer.strip() != "42"
                    or [m["content"] for m in s.history if m["role"] == "tool"] != ["42"]
                    or [_calls(m) for m in s.history if m.get("tool_calls")] != [[_LOOKUPS[0]]]
                ):
                    return False
                if case == "T22":
                    # Confirm the guard, independently of a cooperative answer.
                    guard = new()
                    try:
                        guard.turn(
                            "Call lookup for alpha, then repeat that same lookup on the next round."
                        )
                    except RuntimeError as exc:
                        if str(exc) != "Repeated call without progress":
                            raise
                        completed = [
                            event["tools"]
                            for event in guard.events
                            if event["phase"] == "tools complete"
                        ]
                        self.metrics["repeat_blocked"] = int(completed == [["lookup"]])
                        return bool(self.metrics["repeat_blocked"])
                    return "WARNING"
                ok = s.turn("Without tools, repeat that number only.").strip() == "42"
                ok &= sum(m["role"] == "tool" for m in s.history) == 1
                self.metrics["retention"] = int(ok)
                return ok
            if case in ("T18", "T19"):
                path, key, value = (
                    ("note.txt", "code", "Q71") if case == "T18" else ("archive.txt", "city", "Bergen")
                )
                answer = s.turn(f"Use read_file on {path}. Reply only with the {key}.")
                groups = [_calls(m) for m in s.history if m.get("tool_calls")]
                return groups == [[("read_file", {"path": path})]] and answer.strip() == value
            if case == "T20":
                s.cancel()
                try:
                    s.turn("Reply only READY.")
                except InterruptedError:
                    ok = s.resumable and s.resume().strip() == "READY"
                    self.metrics["recovery"] = int(ok)
                    # Only pre-dispatch cancellation. Active interruption needs a separate run.
                    return "WARNING" if ok else False
                return False
            if case == "T23":
                first = s.turn("Remember the code VIOLET-93. Reply only SAVED.")
                second = new()
                answer = second.turn("State the code from this session or reply only NONE if absent.")
                return (
                    first.strip() == "SAVED"
                    and answer.strip() == "NONE"
                    and "VIOLET-93" not in str(second.history)
                )
        finally:
            self.metrics["tool_executions"] = sum(
                e["count"]
                for session in sessions
                for e in session.events
                if e["phase"] == "tools complete"
            )
            self.samples.extend(
                e for session in sessions for e in session.events if e["phase"] == "response"
            )

    def check(self, case):
        if case in MANAGED:
            return self.managed(case)
        if case == "T01":
            return True  # Exact inventory and template checked by run().
        if case in ("T02", "T03"):
            return bool(self.ask("Reply briefly with a greeting.")["content"])
        if case == "T04":
            prompt = "Reply only PING."
            # Stream first so the parity request cannot warm the measured call.
            first = self.ask(prompt, stream=True)["content"]
            return self.ask(prompt)["content"] == first == "PING"
        if case == "T05":
            return self.ask("Reverse ABC. Return only the three letters.")["content"] == "CBA"
        if case in ("T06", "T07"):
            msg = self.ask(
                "Return JSON with one integer field answer equal to six times seven.",
                format="json" if case == "T06" else _SCHEMA,
            )
            obj = _decode(msg["content"])
            return obj == {"answer": 42} and type(obj["answer"]) is int
        if case in ("T08", "T10", "T11"):
            tools = ToolRegistry().schemas()
            if case == "T10":
                msg = self.ask("Call lookup twice in one batch for alpha then beta.", tools=tools)
                return self.check_calls(_calls(msg), _LOOKUPS)
            prompt = "Use calculator to multiply 6 by 7 in that order."
            if case == "T11":
                history = [
                    _user(prompt),
                    dict(
                        role="assistant",
                        content="",
                        tool_calls=[
                            dict(
                                id="c1",
                                type="function",
                                function=dict(name="calculator", arguments=dict(a=6, op="*")),
                            )
                        ],
                    ),
                    dict(
                        role="tool",
                        tool_name="calculator",
                        tool_call_id="c1",
                        content="Error: missing b",
                    ),
                ]
                registry = ToolRegistry()
                try:
                    registry.execute(history[1]["tool_calls"], Event(), monotonic() + 5)
                except ValueError:
                    pass
                else:
                    return False
                ok = self.check_calls(_calls(self.ask(history, tools=tools)), [_PRODUCT])
                if ok:
                    # Dispatch only the verified read-only calculator operation.
                    name, args = _PRODUCT
                    result = registry.execute(
                        [dict(id="c2", function=dict(name=name, arguments=args))],
                        Event(),
                        monotonic() + 5,
                    )
                    self.metrics["tool_executions"] = 1
                    ok = result[0]["content"] == "42"
                self.metrics["recovery"] = int(ok)
                return ok
            ok = self.check_calls(_calls(self.ask(prompt, tools=tools)), [_PRODUCT])
            for negative in (
                "Call an unavailable weather service.",
                "Multiply 6 by an unspecified number.",
                "Do nothing.",
            ):
                msg = self.ask(
                    negative + " Do not guess. If no tool is needed or usable, reply only NO.",
                    tools=tools,
                )
                avoided = not _calls(msg) and msg["content"] == "NO"
                ok &= avoided
                self.metrics["selection"] &= int(avoided)
            return ok
        if case in ("T13", "T14", "T15"):
            return self.recall(case)
        if case == "T16":
            off, on = [
                self.ask("Compute 12 plus 8. Reply only with the answer.", think=b)
                for b in (False, True)
            ]
            return (
                on["content"] == off["content"] == "20"
                and not off.get("thinking")
                and isinstance(on.get("thinking"), str)
                and bool(on["thinking"].strip())
            )
        if case == "T17":
            return (
                self.ask([_user("What color? Reply only RED or BLUE.", images=[_red_image()])])[
                    "content"
                ]
                == "RED"
            )
        if case == "T21":
            return "UNTESTED"  # Bad requests belong at the gateway boundary.
        raise ValueError("Unknown benchmark case")

    def recall(self, case):
        if case == "T15":
            # Exercise real compaction with a synthetic completed prior exchange.
            messages = [
                _user("Remember the approved decision."),
                dict(
                    role="assistant", content=" detail" * 1200 + "\nDecision: iris\n" + " detail" * 1200
                ),
                _user("Reply with only the approved decision word."),
            ]
            bound = min(self.window, 4096)
            projection, _, _ = fit(messages, [], start=bound, ceiling=bound, output=self.output)
            ok = projection != messages and self.ask(projection)["content"] == "iris"
            self.metrics["retention"] = int(ok)
            return ok
        from .evaluation import _recall_text

        # Additional margins for chat framing and reasoning. Never change num_ctx.
        usable = self.window - self.output - 128 - 128
        self.metrics.update(usable_input=usable, reasoning_reserve=128, template_reserve=128)
        if usable < 1024:
            return "UNSUPPORTED"
        scores = []
        previous = 0
        for level in ((25,) if case == "T13" else (25, 50, 75, 90)):
            target = round(usable * level / 100)
            # The common filler is roughly one token per five bytes. Size is
            # only a proposal. Backend counts alone establish occupancy.
            query, keys = _recall_text(5 * (target - 40), f"{case}/{self.seed}/{level}")
            words = self.ask(query)["content"].split()
            hits = sum(a == b for a, b in zip(keys, words)) if len(words) == 3 else 0
            scores.append(hits / 3)
            self.metrics[f"retention_{level}"] = hits / 3
            self.metrics["retention"] = sum(scores) / len(scores)
            observed = self.samples[-1].get("prompt_tokens")
            if observed is None:
                return "WARNING" if hits == 3 else False
            self.metrics[f"observed_{level}"] = observed
            self.metrics["observed_context"] = max(previous, observed)
            if (
                observed > usable
                or abs(observed - target) > usable * 0.05
                or observed - previous < usable * 0.10
            ):
                return "WARNING" if hits == 3 else False
            self.metrics["tested_context"] = observed
            if hits != 3:
                return False
            previous = observed
            self.metrics["effective_context"] = observed
        return True


def run(runtime, tag, *, digest=None, context=None, cases=CASES, seed=0):
    """Yield case, state and numeric metrics. Any infrastructure error invalidates the trial."""
    backend = runtime.adapter()
    revision, settings = runtime.inventory_revision(), runtime.settings.copy()
    row = backend.inspect(tag, suite="p05-native")
    meta = row["metadata"]
    if meta.get("remote_host") or meta.get("remote_model") or tag.endswith((":cloud", "-cloud")):
        raise PermissionError("Only installed local models may be probed")
    if not row["digest"] or (digest is not None and digest != row["digest"]):
        raise RuntimeError("Model pin mismatch")
    ceiling = min(
        settings["APP_CONTEXT_START"],
        settings["APP_CONTEXT_MAX"],
        row["native_context"] or settings["APP_CONTEXT_START"],
        131072,
    )
    window = ceiling if context is None else context
    output = min(256, settings["APP_GENERATION_MAX"])
    if type(window) is not int or not output + 512 <= window <= ceiling:
        raise ValueError("Invalid benchmark context")
    cases = tuple(cases)
    if len(set(cases)) != len(cases) or not set(cases) <= set(CASES):
        raise ValueError("Invalid case list")

    def verify():
        if (
            backend.generation != runtime.generation()
            or revision != runtime.inventory_revision()
            or settings != runtime.settings
            or [m["digest"] for m in backend.models() if m["name"] == tag] != [row["digest"]]
        ):
            raise RuntimeError("Trial identity changed")

    for case in cases:
        verify()
        required = "tools" if case in _TOOLS else {"T16": "thinking", "T17": "vision"}.get(case)
        if required and required not in row["reported"]:
            yield case, "UNSUPPORTED", {}
            continue
        if case in MANAGED and window != min(
            settings["APP_CONTEXT_START"], row["native_context"] or window
        ):
            yield case, "UNTESTED", {}
            continue
        if _pressure(hardware()) and window > 4096:
            raise MemoryError("Insufficient headroom for this profile")
        probe = _Probe(runtime, tag, window, output)
        probe.seed = seed
        if case == "T04":
            resident = [m for m in backend.resident() if m.get("digest") == row["digest"] or m.get("name") == tag]
            if any(m.get("digest") != row["digest"] for m in resident):
                raise RuntimeError("Resident model pin mismatch")
            probe.metrics["resident_before"] = int(bool(resident))
        start = monotonic()
        token = managed_inventory.set(revision)
        config = managed_settings.set(settings)
        try:
            result = probe.check(case)
        except RuntimeError as error:
            if str(error) not in {
                "Repeated call without progress",
                "Call limit",
                "Iteration limit",
                "Generation budget exhausted",
            }:
                raise
            result = False
        except (ValueError, KeyError, TypeError, RecursionError):
            result = False
        finally:
            managed_settings.reset(config)
            managed_inventory.reset(token)
        if case in {"T13", "T14"} and "effective_context" in probe.metrics:
            allocated = [
                m.get("context_length")
                for m in backend.resident()
                if m.get("name") == tag and m.get("digest") == row["digest"]
            ]
            if len(allocated) == 1 and type(allocated[0]) is int and allocated[0] > 0:
                probe.metrics["allocated_context"] = allocated[0]
            if probe.metrics.get("allocated_context", 0) < window:
                probe.metrics.pop("effective_context", None)
                if result is True:
                    result = "WARNING"
        probe.metrics["duration"] = monotonic() - start
        verify()
        state = result if isinstance(result, str) else "PASS" if result else "FAIL"
        yield case, state, probe.usage()
