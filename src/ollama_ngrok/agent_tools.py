"""Closed, read-only tools for managed sessions. No path resolution or network I/O."""

from concurrent.futures import ThreadPoolExecutor, wait, FIRST_EXCEPTION
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import operator
import time

_OPERATIONS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}
_NUMBER = {"type": "number", "minimum": -(10**12), "maximum": 10**12}


def _string(limit):
    return {"type": "string", "minLength": 1, "maxLength": limit}


# The validator below implements exactly the schema subset emitted by this catalogue.
_TOOLS = {
    "calculator": (
        "Calculate a op b.",
        {"a": _NUMBER, "op": {"type": "string", "enum": list(_OPERATIONS)}, "b": _NUMBER},
    ),
    "time": ("Current UTC time.", {}),
    "diagnostics": ("Local tool access summary.", {}),
    "validate_json": ("Is text valid JSON?", {"text": _string(4096)}),
    "lookup": ("Fixture lookup for alpha or beta.", {"key": _string(64)}),
    "search": ("Find shared filenames by text.", {"query": _string(256)}),
    "read_file": ("Read a shared in-memory file.", {"path": _string(256)}),
}


def _valid(value, spec):
    if spec["type"] == "number":
        return type(value) in (int, float) and spec["minimum"] <= value <= spec["maximum"]
    if type(value) is not str:
        return False
    if "enum" in spec:
        return value in spec["enum"]
    return spec["minLength"] <= len(value) <= spec["maxLength"]


def _invalid_constant(value):
    raise ValueError


class ToolExecutionError(RuntimeError):
    """A tool may already have run. Never retry as a schema correction."""


class ToolRegistry:
    """A private snapshot of explicitly shared text, never a handle to the host."""

    def __init__(self, files=None):
        self._files = {}
        for name, text in (files or {}).items():
            if (
                len(self._files) >= 32
                or not _valid(name, _string(256))
                or any(p in ("", ".", "..") for p in name.split("/"))
                or any(c in name for c in (":", "\\", "\0"))
                or type(text) is not str
                or len(text) > 4096
            ):
                raise ValueError("Invalid shared text fixture")
            self._files[name] = text

    def schemas(self):
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": desc,
                    "parameters": {
                        "type": "object",
                        "properties": deepcopy(props),
                        "required": list(props),
                        "additionalProperties": False,
                    },
                },
            }
            for name, (desc, props) in _TOOLS.items()
        ]

    def describe(self):
        return [
            dict(
                name=name,
                origin="builtin",
                location="memory",
                permission="read-only",
                cost=0,
                timeout=30,
                cancellation="cooperative",
            )
            for name in _TOOLS
        ]

    def _validate(self, call):
        if type(call) is not dict or type(call.get("function")) is not dict:
            raise ValueError("Incomplete call")
        fn, ident = call["function"], call.get("id")
        name, args = fn.get("name"), fn.get("arguments")
        if not _valid(ident, _string(128)) or type(name) is not str or type(args) is not dict:
            raise ValueError("Invalid tool envelope")
        if name in {"web_fetch", "shell", "write_file", "exec"}:
            raise PermissionError("Operation disabled")
        if name not in _TOOLS:
            raise ValueError("Unknown tool")
        props = _TOOLS[name][1]
        if args.keys() != props.keys() or not all(_valid(args[k], s) for k, s in props.items()):
            raise ValueError("Invalid tool arguments")
        if name == "read_file" and args["path"] not in self._files:
            raise PermissionError("File unavailable")
        if name == "calculator" and args["op"] == "/" and args["b"] == 0:
            raise ValueError("Division by zero")
        return ident, name, args.copy()

    def _run(self, name, args):
        if name == "calculator":
            result = _OPERATIONS[args["op"]](args["a"], args["b"])
            if not math.isfinite(result):
                raise ArithmeticError("Non-finite result")
            return result
        if name == "time":
            return datetime.now(timezone.utc).isoformat()
        if name == "diagnostics":
            return {"access": "read-only", "shared_files": len(self._files)}
        if name == "validate_json":
            try:
                json.loads(args["text"], parse_constant=_invalid_constant)
            except (ValueError, RecursionError):
                return False
            return True
        if name == "lookup":
            return {"alpha": 42, "beta": 7}.get(args["key"])
        if name == "search":
            return [k for k, v in self._files.items() if args["query"] in v]
        if name == "read_file":
            return self._files[args["path"]]
        raise PermissionError("Operation disabled")

    def execute(self, calls, cancel, deadline):
        """Validate the batch first. Tools have no side effects or cross-call references."""
        if type(calls) is not list or not 1 <= len(calls) <= 16 or not math.isfinite(deadline):
            raise ValueError("Invalid tool batch")
        batch = [self._validate(c) for c in calls]
        if len({c[0] for c in batch}) != len(batch):
            raise ValueError("Duplicate call IDs")
        until = min(deadline, time.monotonic() + 30)

        def remaining():
            if cancel.is_set():
                raise InterruptedError("Tools interrupted")
            seconds = until - time.monotonic()
            if seconds <= 0:
                raise TimeoutError("Tool deadline")
            return seconds

        def dispatch(ident, name, args):
            remaining()
            result = self._run(name, args)
            return dict(
                role="tool",
                tool_call_id=ident,
                tool_name=name,
                content=json.dumps(result, allow_nan=False),
            )

        remaining()
        pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="managed-read")
        try:
            jobs = [pool.submit(dispatch, *entry) for entry in batch]
            pending = set(jobs)
            while pending:
                done, pending = wait(
                    pending, timeout=min(0.025, remaining()), return_when=FIRST_EXCEPTION
                )
                for job in done:
                    job.result()
            remaining()
            return [job.result() for job in jobs]
        except (InterruptedError, TimeoutError, MemoryError):
            raise
        except Exception:
            # Even a ValueError here can follow a successful sibling read.
            # Only validation before submitting the batch may prompt correction.
            raise ToolExecutionError("Managed tool execution failed") from None
        finally:
            # Running reads may finish privately. Never publish a partial batch.
            pool.shutdown(wait=False, cancel_futures=True)
