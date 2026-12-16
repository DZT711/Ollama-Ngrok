import io
import json
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from ollama_ngrok.backend import Ollama, Registry
from ollama_ngrok.resources import hardware, admit
from ollama_ngrok.lifecycle import Runtime
from ollama_ngrok.config import settings


class Platform(unittest.TestCase):
    def test_settings(self):
        s = settings({"APP_CACHE_ENTRIES": 3}, {"APP_CACHE_ENTRIES": "2"}, None)
        self.assertEqual(s["APP_CACHE_ENTRIES"], 3)
        for change in ({"OLLAMA_HOST": "*"}, {"OLLAMA_MAX_QUEUE": -1}, {"APP_CACHE_ENTRIES": True}):
            with self.assertRaises(ValueError):
                settings(change)

    def test_restore(self):
        r = Runtime()
        original = r.env.copy()
        with patch.object(r, "require_owner"), patch.object(r, "stop") as stop, patch.object(
                r, "start", side_effect=[RuntimeError("probe"), {}]) as start:
            with self.assertRaises(ValueError):
                r.apply({"OLLAMA_MAX_QUEUE": 0})
            stop.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "probe"):
                r.apply({"OLLAMA_MAX_QUEUE": 9})
            self.assertEqual(start.call_count, 2)
            self.assertEqual(r.env, original)

    def test_hardware(self):
        with patch("subprocess.check_output", side_effect=FileNotFoundError):
            self.assertIsNone(hardware()["gpu"])
        with patch("subprocess.check_output", return_value="0, Test, 100, 70, 30"):
            h = hardware()
            self.assertTrue(admit(h, 60 << 20, "gpu"))
            self.assertFalse(admit(h, 80 << 20, "gpu"))

    def test_registry(self):
        reg = Registry(1)
        meta = {"capabilities": ["tools"], "template": "a"}
        args = ["a:b", "digest", meta, "1", {}]
        current = reg.observe(*args)
        self.assertEqual(reg.capability("a:b", "tools"), ("reported", True))
        self.assertEqual(reg.capability("a:b", "streaming"), ("unknown", None))
        reg.tested("a:b", "tools", True, 512, key=current["key"])
        self.assertEqual(reg.observe(*args)["tested_context"], 512)
        for i, value in enumerate(["other", dict(meta, template="b"), "2", {"ctx": 1}], 1):
            reg.tested("a:b", "tools", True, 512, key=current["key"])
            args[i] = value
            previous = current
            current = reg.observe(*args)
            self.assertFalse(current["tested"])
            with self.assertRaises(ValueError):
                reg.tested("a:b", "tools", True, key=previous["key"])
        reg.observe("c:d", *args[1:])
        self.assertEqual(len(reg.rows), 1)

    def test_transport(self):
        owner = Mock(port=11434, settings={"APP_CACHE_ENTRIES": 2})
        body = {"model": "a:b", "messages": [], "tools": [], "stream": True}
        stream = io.BytesIO(b'{"done":true}\n')
        with patch("ollama_ngrok.backend.urlopen", return_value=stream) as send:
            client = Ollama(owner)
            response = client.infer(body)
            self.assertEqual(json.loads(send.call_args.args[0].data), body)
            client.cancel(response)
            self.assertTrue(stream.closed)
            owner.require_owner.assert_called_once()

    def test_pages(self):
        cells = json.loads(Path("agent-ready-ollama.ipynb").read_text())["cells"]
        source = next("".join(c["source"]) for c in cells if "def catalogue_page_data" in "".join(c["source"]))
        ns = {}
        exec(source.split("def open_model_catalogue")[0], ns)
        ns.update(library_models=lambda: [str(i) for i in range(45)], catalogue_row=lambda m: (m, "OK"))
        page = ns["catalogue_page_data"]
        self.assertEqual(len(set(row[0] for p in range(1, 4) for row in page(p)[0])), 45)
        ns["agent_candidate"] = lambda m, *_: (m, "METADATA ERROR" if m=="0" else "AGENT READY")
        self.assertTrue(page(3, only_agent_ready=True)[-1])

    def test_container(self):
        from ollama_ngrok.resources import cgroup
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/"memory.max").write_text("100")
            (root/"memory.current").write_text("80")
            (root/"cpu.max").write_text("50000 100000")
            snap = dict(ram={"available": 200}, container=cgroup(root))
            self.assertFalse(admit(snap, 21))
            self.assertEqual(snap["container"]["cpu_limit"], .5)
            (root/"memory.current").unlink()
            self.assertIsNone(cgroup(root)["headroom"])

    def test_legacy_nested(self):
        import tempfile
        from ollama_ngrok.resources import legacy_groups
        with tempfile.TemporaryDirectory() as root:
            for kind, filenames, pairs in [
                ("memory", ("memory.limit_in_bytes", "memory.usage_in_bytes"), [(100, 95), (80, 10)]),
                ("cpu", ("cpu.cfs_quota_us", "cpu.cfs_period_us"), [(150, 100), (-1, 100)])]:
                for sub, pair in zip(("", "inner"), pairs):
                    path = Path(root)/kind/sub
                    path.mkdir()
                    for name, value in zip(filenames, pair):
                        (path/name).write_text(str(value))
            r = legacy_groups(["1:cpu:/inner", "2:memory:/inner"], Path(root))
            self.assertEqual((r["cpu_limit"], r["headroom"]), (1.5, 5))

    def test_pressure(self):
        from ollama_ngrok.config import pressure_warnings
        self.assertTrue(pressure_warnings(settings({"OLLAMA_NUM_PARALLEL": 3}), 2))
        with self.assertRaises(ValueError):
            settings({"APP_CONTEXT_MAX": 2**32})
