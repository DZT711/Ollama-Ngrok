"""Drive the actual Playground callbacks without a notebook frontend or model."""

import ast
import asyncio
import json
from pathlib import Path
import threading
import unittest


class Widget:
    def __init__(self, children=(), **kw):
        self.children = () if isinstance(children, str) else children
        self.value = None
        self.disabled = False
        vars(self).update(kw)

    def observe(self, fn, names):
        self.changed = fn

    def on_click(self, fn):
        self.clicked = fn

    def click(self):
        self.clicked(self)

    def set_title(self, *args):
        pass


class Widgets:
    def __getattr__(self, key):
        return Widget


class Session:
    def __init__(self, runtime, tag, **settings):
        runtime.append(self)
        self.events = [{"phase": "test <phase>"}]
        self.stopped = threading.Event()
        self.resumable = False

    def cancel(self):
        self.stopped.set()

    def turn(self, text):
        if text == "wait":
            self.stopped.wait(2)
            self.resumable = True
            raise InterruptedError("private detail")
        if text == "fail":
            raise RuntimeError("private detail")
        return "<img src=x>"

    def resume(self):
        self.resumable = False
        return "continued"


class ManagedPanel(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        cells = json.loads(Path("agent-ready-ollama.ipynb").read_text())["cells"]
        source = next(
            "".join(c["source"])
            for c in cells
            if "def open_downloaded_model_chat(" in "".join(c["source"])
        )
        fn = next(
            node for node in ast.parse(source).body if getattr(node, "name", "") == "_managed_panel"
        )
        self.sessions = type("Runtime", (list,), {"settings": {"APP_GENERATION_MAX": 4096}})()
        self.ns = {"ManagedSession": Session, "_runtime": self.sessions}
        exec(ast.get_source_segment(source, fn), self.ns)
        self.model = Widget(value="demo:latest")
        self.open()

    def open(self):
        try:
            import ipywidgets as widgets
        except ImportError:
            widgets = Widgets()
        self.panel = self.ns["_managed_panel"](widgets, self.model, self.sessions)

        def walk(widget):
            yield widget
            for child in getattr(widget, "children", ()):
                yield from walk(child)

        self.items = list(walk(self.panel))
        self.controls = {w.description: w for w in self.items if hasattr(w, "description")}

    async def until(self, condition):
        async with asyncio.timeout(1):
            while not condition():
                await asyncio.sleep(0.005)

    def visible(self):
        return " ".join(str(getattr(w, "value", "")) for w in self.items)

    async def test_stop_resume_and_reset(self):
        c = self.controls
        c["Task"].value = "wait"
        c["Run"].click()
        await self.until(lambda: self.sessions)
        self.assertFalse(c["Stop"].disabled)
        c["Run"].click()
        c["Stop"].click()
        await self.until(lambda: not c["Resume"].disabled)
        self.assertNotIn("private detail", self.visible())
        c["Resume"].click()
        await self.until(lambda: "continued" in self.visible())
        self.assertEqual(len(self.sessions), 1)
        c["Reset"].click()
        self.assertNotIn("continued", self.visible())

    async def test_escape_failures_and_retire(self):
        c = self.controls
        c["Task"].value = "fail"
        c["Run"].click()
        await self.until(lambda: not c["Run"].disabled)
        self.assertNotIn("private detail", self.visible())
        c["Task"].value = "ok"
        c["Run"].click()
        await self.until(lambda: "&lt;img" in self.visible())
        self.assertNotIn("<img", self.visible())
        self.assertNotIn("<phase>", self.visible())
        self.model.value = "other:latest"
        self.model.changed({})
        self.assertNotIn("&lt;img", self.visible())
        self.open()
        count = len(self.sessions)
        c["Task"].value = "old"
        c["Run"].click()
        await asyncio.sleep(0.02)
        self.assertEqual(len(self.sessions), count)

    async def test_reset_during_inference_forgets_old_worker(self):
        c = self.controls
        c["Task"].value = "wait"
        c["Run"].click()
        await self.until(lambda: self.sessions)
        c["Reset"].click()
        await self.until(lambda: not c["Run"].disabled)
        self.assertTrue(c["Resume"].disabled)
        self.assertNotIn("test &lt;phase&gt;", self.visible())
        c["Task"].value = "new"
        c["Run"].click()
        await self.until(lambda: "&lt;img" in self.visible())
        self.assertEqual(len(self.sessions), 2)

    async def test_malformed_schema_no_dispatch(self):
        self.controls["Schema"].value = "{"
        self.controls["Task"].value = "demo"
        self.controls["Run"].click()
        await asyncio.sleep(.01)
        self.assertFalse(self.sessions)
        self.assertIn("JSON object schema", self.visible())

    async def test_replacement_during_old_turn(self):
        old = self.controls
        old["Task"].value = "wait"
        old["Run"].click()
        await self.until(lambda: self.sessions)
        self.open()
        self.controls["Task"].value = "new"
        self.controls["Run"].click()
        await self.until(lambda: "&lt;img" in self.visible())
        self.assertTrue(old["Run"].disabled)
        self.assertFalse(self.controls["Run"].disabled)
        self.assertNotIn("Stopped", self.visible())
        self.assertEqual(len(self.sessions), 2)
