import json
import threading
import time
import unittest
from unittest.mock import patch

from ollama_ngrok.agent_tools import ToolRegistry


def call(name, id="c", **args):
    return {"id": id, "function": {"name": name, "arguments": args}}


class ManagedTools(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry({"notes/a.txt": "blue"})
        self.cancel = threading.Event()

    def execute(self, *calls):
        return self.registry.execute(list(calls), self.cancel, time.monotonic() + 2)

    def test_registry_and_results(self):
        schemas = self.registry.schemas()
        self.assertEqual(len(schemas), 7)
        schemas[0]["function"]["name"] = "shell"
        self.assertNotEqual(schemas, self.registry.schemas())
        self.assertTrue(all(t["permission"] == "read-only" for t in self.registry.describe()))
        calls = [
            call("calculator", "a", a=2, op="+", b=3),
            call("search", "b", query="blue"),
            call("read_file", "c", path="notes/a.txt"),
            call("lookup", "d", key="alpha"),
            call("validate_json", "e", text="NaN"),
            call("validate_json", "f", text="[]"),
        ]
        result = self.execute(*calls)
        self.assertEqual(
            [json.loads(m["content"]) for m in result], [5, ["notes/a.txt"], "blue", 42, False, True]
        )
        for c, m in zip(calls, result):
            self.assertEqual(m["role"], "tool")
            self.assertEqual(m["tool_name"], c["function"]["name"])
            self.assertEqual(m["tool_call_id"], c["id"])

    def test_invalid_batch_never_dispatches(self):
        for bad in [
            call("missing"),
            call("time", other=1),
            call("search"),
            call("calculator", a=True, b=1, op="+"),
            call("calculator", a=1, b=float("inf"), op="+"),
            call("calculator", a=1, b=2, op="**"),
            call("lookup", key="x" * 9000),
            {"id": "c", "function": {"name": "time", "arguments": "{}"}},
            call("diagnostics", "first"),
            {},
        ]:
            with patch.object(self.registry, "_run") as run, self.assertRaises(ValueError):
                self.execute(call("time", "first"), bad)
            run.assert_not_called()

    def test_scoped_permissions_and_unsafe_urls(self):
        with patch("socket.getaddrinfo") as dns, patch("builtins.open") as opened:
            for c in [
                call("web_fetch", url="http://127.0.0.1/"),
                call("web_fetch", url="https://example.org"),
                call("shell", command="time"),
                call("read_file", path="../notes/a.txt"),
                call("read_file", path="/etc/hosts"),
                call("read_file", path="file:///notes/a.txt"),
            ]:
                with self.assertRaises(PermissionError):
                    self.execute(c)
            with self.assertRaises(PermissionError):
                ToolRegistry().execute(
                    [call("read_file", path="notes/a.txt")], self.cancel, time.monotonic() + 2
                )
            dns.assert_not_called()
            opened.assert_not_called()

    def test_parallel_reads_keep_order(self):
        barrier = threading.Barrier(2, timeout=1)
        original = self.registry._run

        def sync(*args):
            barrier.wait()
            return original(*args)

        with patch.object(self.registry, "_run", side_effect=sync):
            result = self.execute(call("lookup", "a", key="alpha"), call("lookup", "b", key="beta"))
        self.assertEqual([m["content"] for m in result], ["42", "7"])

    def test_cancel_and_deadline(self):
        with self.assertRaises(TimeoutError):
            self.registry.execute([call("time")], self.cancel, time.monotonic() - 1)
        gate = threading.Event()

        def blocked(*args):
            self.cancel.set()
            gate.wait(1)

        try:
            with patch.object(self.registry, "_run", side_effect=blocked), self.assertRaises(
                InterruptedError
            ):
                self.execute(call("time"))
        finally:
            gate.set()

    def test_inflight_timeout_drops_results(self):
        gate = threading.Event()
        try:
            with patch.object(self.registry, "_run", side_effect=lambda *_: gate.wait(2)) as run:
                with self.assertRaises(TimeoutError):
                    self.registry.execute([call("time")], self.cancel, time.monotonic() + 0.1)
                run.assert_called_once()
        finally:
            gate.set()

    def test_file_snapshot_bounds_and_private_diagnostics(self):
        shared = {"name": "original"}
        self.registry = ToolRegistry(shared)
        shared["name"] = "changed"
        self.assertEqual(self.execute(call("read_file", path="name"))[0]["content"], '"original"')
        self.assertEqual(
            json.loads(self.execute(call("diagnostics"))[0]["content"]),
            {"access": "read-only", "shared_files": 1},
        )
        for files in [
            {"../path": "x"},
            {"https://example.org": "x"},
            {"name": "x" * 4097},
            {str(i): "" for i in range(33)},
        ]:
            with self.assertRaises(ValueError):
                ToolRegistry(files)

    def test_only_snapshot_keys_resolve_even_with_symlink_and_environment(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            private = Path(tmp, ".env")
            private.write_text("synthetic data")
            alias = Path(tmp, "alias")
            alias.symlink_to(private)
            with patch("builtins.open") as opened, patch("pathlib.Path.open") as path_open:
                for name in (
                    str(private),
                    str(alias),
                    ".env",
                    "alias",
                    "../.env",
                    "~/.ssh/config",
                    "notes/../.env",
                    "notes%2Fa.txt",
                    "notes\\a.txt",
                ):
                    with self.subTest(name=name), self.assertRaises(PermissionError):
                        self.execute(call("read_file", path=name))
                opened.assert_not_called()
                path_open.assert_not_called()
