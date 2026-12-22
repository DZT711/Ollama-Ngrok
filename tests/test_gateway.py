import asyncio
import json
import secrets
import unittest
from unittest.mock import Mock

import httpx

from ollama_ngrok.gateway import Gateway
from ollama_ngrok.backend import Registry

TAG = "test:latest"
CHAT = "/v1/chat/completions"
BODY = dict(model=TAG, messages=[dict(role="system", content="rules"),
                               dict(role="user", content="hello")], stream=True)
EVENTS = [
    {"choices": [{"delta": {"tool_calls": [
        {"index": 0, "id": "x", "function": {"arguments": '{"x":'}},
        {"index": 1, "id": "y", "function": {"arguments": "{}"}}]}}]},
    {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "1}"}}]},
                  "finish_reason": "tool_calls"}]}, {"choices": [], "usage": {"total_tokens": 9}}]
for event in EVENTS[:2]:
    event["model"] = TAG
SSE = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in EVENTS) + b"data: [DONE]\n\n"
ND = '{"model":"test:latest","message":{"content":"猫"}}\n{"done":true}\n'.encode()


class Chunks(httpx.AsyncByteStream):
    def __init__(self, data):
        self.data = data

    async def __aiter__(self):
        for b in self.data:
            yield bytes([b])


class Routes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runtime = Mock(port=11434, env={"OLLAMA_CONTEXT_LENGTH":"4096"},
                            settings={"OLLAMA_NUM_PARALLEL": 1, "APP_CONTEXT_MAX":4096,
                                      "APP_GENERATION_MAX":4096})
        self.runtime.generation.return_value = "gen"
        self.runtime.adapter().registry = Registry(4)
        self.runtime._state = dict(origin="127.0.0.1:11434", version="1", generation="gen")
        self.key = secrets.token_hex()
        self.g = Gateway(self.runtime, self.key, {TAG: "abc"}, transport=httpx.MockTransport(self.reply),
                         max_body=1024, queue=1)
        self.c = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.g), base_url="http://test",
                                  headers={"Authorization": "Bearer "+self.key})
        self.addAsyncCleanup(self.c.aclose)
        self.addAsyncCleanup(self.g.close)
        self.output = SSE
        self.digest = "abc"
        self.meta = {"capabilities":["tools"], "parameters":"num_predict 64"}

    async def reply(self, r):
        self.assertNotIn("authorization", r.headers)
        if r.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": TAG, "digest": self.digest},
                                                        {"name": "hidden", "digest": "bad"}]})
        if r.url.path == "/api/show":
            return httpx.Response(200, json=self.meta)
        if r.url.path == "/api/version":
            return httpx.Response(200, json={"version": "1"})
        self.received_raw = r.content
        self.received = json.loads(r.content)
        if isinstance(self.output, int):
            return httpx.Response(self.output, text=self.key)
        return httpx.Response(200, stream=Chunks(self.output))

    async def test_access(self):
        self.assertEqual((await self.c.get("/ready", headers={"Authorization": ""})).status_code, 401)
        self.assertEqual((await self.c.get("/health")).status_code, 200)
        for path in ("/api/pull", "/docs", "/api/delete", "/api/create", "/v1/responses"):
            self.assertEqual((await self.c.post(path)).status_code, 404)
        for path in ("/ready", "/capabilities", "/v1/models", "/api/tags", "/api/version"):
            result = await self.c.get(path)
            self.assertEqual(result.status_code, 200, path)
            self.assertNotIn("hidden", result.text)
        self.assertEqual((await self.c.post("/api/show", json={"model": TAG})).status_code, 200)
        self.assertEqual((await self.c.post(CHAT, json=dict(BODY, model="test"))).status_code, 403)
        self.assertEqual((await self.c.post(CHAT, json=dict(BODY, unknown=True))).status_code, 400)
        self.assertEqual((await self.c.post(CHAT, content=b"{")).status_code, 400)
        async def chunks():
            yield b"x"*600
            yield b"x"*600
        self.assertEqual((await self.c.post(CHAT, content=chunks())).status_code, 413)

    async def test_streams(self):
        body = dict(BODY, tools=[{"type": "function"}], tool_choice="auto")
        self.assertEqual((await self.c.post(CHAT, json=body)).content, SSE)
        self.assertEqual(self.received, body)
        self.output = ND
        self.assertEqual((await self.c.post("/api/chat", json=BODY)).content, ND)
        self.output = b'{"model":"test:latest","response":"ok","done":true}'
        self.assertEqual((await self.c.post("/api/generate", json=dict(model=TAG, prompt="hi", stream=False))).content, self.output)

    async def test_truncated(self):
        self.output = SSE[:-14]
        result = await self.c.post(CHAT, json=BODY)
        self.assertIn("error", result.text)
        await self.g.drain()
        self.runtime.release.assert_called_once_with(True)

    async def test_identity(self):
        self.digest = "replacement"
        self.assertEqual((await self.c.get("/ready")).status_code, 503)
        self.runtime.generation.return_value = "replacement"
        self.assertEqual((await self.c.get("/api/version")).status_code, 503)

    async def test_errors_and_rate(self):
        self.g.rate = 1
        self.output = 500
        result = await self.c.post(CHAT, json=BODY)
        self.assertEqual(result.status_code, 500)
        self.assertNotIn(self.key, result.text)
        self.assertEqual((await self.c.get("/ready")).status_code, 429)

    async def test_saturation_disconnect_and_drain(self):
        started = asyncio.Event()
        unblock = asyncio.Event()
        original = self.reply

        async def slow(r):
            if r.url.path == CHAT:
                started.set()
                await unblock.wait()
            return await original(r)
        await self.g.client.aclose()
        self.g.client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(slow))
        first = asyncio.create_task(self.c.post(CHAT, json=BODY))
        await asyncio.wait_for(started.wait(), 2)
        second = asyncio.create_task(self.c.get("/ready"))
        await asyncio.sleep(.02)
        self.assertEqual((await self.c.get("/ready")).status_code, 503)
        self.g.draining = True
        unblock.set()
        self.assertEqual((await first).content, SSE)
        self.assertEqual((await second).status_code, 200)
        self.assertEqual((await self.c.get("/ready")).status_code, 503)
        self.assertEqual(self.g.outstanding, 0)

    async def test_timeout(self):
        self.g.deadline = .03
        async def slow(r):
            if r.url.path == CHAT:
                await asyncio.sleep(1)
            return await self.reply(r)
        await self.g.client.aclose()
        self.g.client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(slow))
        self.assertEqual((await self.c.post(CHAT, json=BODY)).status_code, 504)
        await self.g.drain()
        self.runtime.release.assert_called_once_with(True)

    async def test_disconnect(self):
        import asyncio
        from unittest.mock import AsyncMock
        signal = asyncio.Event()
        async def receive():
            if not signal.is_set():
                signal.set()
                return dict(type="http.request", body=json.dumps(BODY).encode())
            await asyncio.sleep(.02)
            return {"type": "http.disconnect"}
        async def slow(r):
            if r.url.path == CHAT:
                await asyncio.sleep(1)
            return await self.reply(r)
        await self.g.client.aclose()
        self.g.client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(slow))
        await self.g.exchange(dict(headers=[(b"authorization", self.g.auth)], path=CHAT,
                                   query_string=b""), receive, AsyncMock())
        self.assertIn("client disconnected", self.g.events)
        await self.g.drain()
        self.runtime.release.assert_called_once_with(True)
        self.assertEqual(self.g.outstanding, 0)

    async def test_schema_and_fragmented_invalid_json(self):
        body = dict(BODY, response_format={"type": "json_schema", "json_schema": {"name": "a"}},
                    reasoning_effort="low", stream_options={"include_usage": True})
        self.output = b'data: {"choices":['
        self.assertEqual((await self.c.post(CHAT, json=body)).status_code, 502)
        self.assertEqual(self.received, body)
        self.assertNotIn(self.key, repr(self.g.events))
        raw = b'{"model":"test:latest","model":"other","messages":[]}'
        self.assertEqual((await self.c.post(CHAT, content=raw)).status_code, 400)
        res = await self.c.post("/api/generate", json=dict(model=TAG, prompt="", keep_alive=0))
        self.assertEqual(res.status_code, 400)

    async def test_deadline_during_ownership(self):
        import time
        self.g.deadline = .03
        self.runtime.reserve.side_effect = lambda gen: time.sleep(.08)
        start = time.monotonic()
        req = asyncio.create_task(self.c.get("/ready"))
        await asyncio.sleep(.005)
        self.assertEqual((await self.c.get("/health")).status_code, 200)
        self.assertEqual((await req).status_code, 504)
        self.assertLess(time.monotonic() - start, .075)
        await self.g.drain()
        self.runtime.activate.assert_not_called()
        self.runtime.release.assert_called_once_with(queued=True)
        self.assertEqual(self.g.outstanding, 0)

    async def test_late_activation(self):
        import time
        self.g.deadline = .03
        self.runtime.activate.side_effect = lambda gen: time.sleep(.08)
        self.assertEqual((await self.c.get("/ready")).status_code, 504)
        await self.g.drain()
        self.runtime.release.assert_called_once_with(False)
        self.assertEqual(self.g.outstanding, 0)

    async def test_nonstream_identity(self):
        for path in [CHAT, "/api/chat"]:
            for name in [None, "other:tag"]:
                event = dict(done=True, choices=[{"finish_reason": "stop"}])
                if name:
                    event["model"] = name
                self.output = json.dumps(event).encode()
                result = await self.c.post(path, json=dict(BODY, stream=False))
                self.assertEqual(result.status_code, 502)
                await self.g.drain()

    async def test_budgets(self):
        self.g.rate = 100
        for count in [False, None, -1, -2, 0, 1.5, "3", 4097, 2**64]:
            for key in ["max_tokens", "max_completion_tokens"]:
                payload = dict(BODY, **{key:count})
                self.assertEqual((await self.c.post(CHAT,json=payload)).status_code,400)
            for key in ["num_ctx", "num_predict"]:
                payload = dict(BODY,options={key:count})
                self.assertEqual((await self.c.post("/api/chat",json=payload)).status_code,400)
        self.assertFalse(hasattr(self, "received"))

    async def test_effective_budgets_and_original_bytes(self):
        self.meta = {}
        for path, extra in [(CHAT, {"max_tokens": 4096}),
                            ("/api/chat", {"options": {"num_ctx": 4096, "num_predict": 4096}})]:
            self.output = SSE if path == CHAT else ND
            raw = json.dumps(dict(BODY, **extra), indent=2).encode()
            self.assertEqual((await self.c.post(path, content=raw)).status_code, 200)
            self.assertEqual(self.received_raw, raw)
            self.assertEqual((await self.c.post(path, json=BODY)).status_code, 400)
        self.runtime.settings["APP_GENERATION_MAX"] = 8
        for extra in [{"max_completion_tokens": 1}, {"max_tokens": 9},
                      {"max_tokens": 1, "max_completion_tokens": 1}]:
            self.assertEqual((await self.c.post(CHAT, json=dict(BODY, **extra))).status_code, 400)
        self.runtime.env.clear()
        self.assertEqual((await self.c.post(CHAT, json=dict(BODY, max_tokens=1))).status_code, 400)
        self.meta = {"model_info": {"general.architecture": "a", "a.context_length": 128}}
        for params in ["num_ctx 129", "num_ctx 4097", "num_ctx 128\nnum_predict -1",
                       "num_ctx 4\nnum_predict 5", "num_ctx 128\nnum_predict 9",
                       "num_ctx 128\nnum_predict 1\nnum_predict 2"]:
            self.meta["parameters"] = params
            self.assertEqual((await self.c.post(CHAT, json=BODY)).status_code, 400)
        self.output = SSE
        self.meta["parameters"] = "num_ctx 128\nnum_predict 8"
        self.assertEqual((await self.c.post(CHAT, json=BODY)).status_code, 200)

    async def test_response_caps(self):
        self.g.metadata_limit = 1
        self.assertEqual((await self.c.get("/ready")).status_code, 503)
        self.g.metadata_limit = 256
        self.meta["template"] = "x"*300
        self.assertEqual((await self.c.post(CHAT, json=BODY)).status_code, 503)
        self.assertFalse(hasattr(self, "received"))
        del self.meta["template"]
        self.g.response_limit = 8
        self.output = b'{"model":"test:latest","done":true}'
        result = await self.c.post("/api/chat", json=dict(BODY, stream=False))
        self.assertEqual(result.status_code, 502)
        await self.g.drain()
        self.g.frame_limit = 10
        self.output = ND
        self.assertEqual((await self.c.post("/api/chat", json=BODY)).status_code, 502)

    async def test_cancel_during_verification(self):
        import threading
        # Observe the verification phase before triggering the real timeout.
        # A 30 ms deadline can expire while a loaded runner is still activating.
        gate = threading.Event()
        entered = asyncio.Event()
        loop = asyncio.get_running_loop()

        def blocked_generation():
            loop.call_soon_threadsafe(entered.set)
            gate.wait(3)
            return "gen"

        self.g.deadline = 1
        self.runtime.generation.side_effect = blocked_generation
        request = asyncio.create_task(self.c.post(CHAT, json=BODY))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            self.assertEqual((await request).status_code, 504)
            self.runtime.release.assert_not_called()
        finally:
            gate.set()
        await self.g.drain()
        self.assertFalse(hasattr(self, "received"))
        self.runtime.release.assert_called_once_with(False)

    async def test_blocked_retirement_and_watchdog(self):
        import threading
        gate = threading.Event()
        self.runtime.release.side_effect = lambda uncertain: gate.wait(2)
        self.g.lane.grace = .05
        self.output = 500
        try:
            self.assertEqual((await self.c.post(CHAT, json=BODY)).status_code, 500)
            self.assertEqual((await self.c.get("/health")).status_code, 200)
            self.assertEqual(self.g.outstanding, 1)
            self.assertTrue(self.g.slots.locked())
            await asyncio.sleep(.08)
            self.assertTrue(self.g.draining)
            self.assertEqual((await self.c.get("/ready")).status_code, 503)
        finally:
            gate.set()
        with self.assertRaises(RuntimeError):
            await self.g.drain()
        self.runtime.release.assert_called_once_with(True)
        self.assertEqual(self.g.outstanding, 0)
        self.g.lane.failed = False  # allow test teardown after checking latched failure

    async def test_abandoned_transitions(self):
        from ollama_ngrok.lifecycle import Runtime
        from ollama_ngrok.leases import Lease
        runtime = self.g.runtime = Runtime()
        for op in (runtime.reserve, runtime.activate):
            lease = Lease(self.g)
            runtime.generation = lambda: lease.cancelled.set() or "gen"
            with self.assertRaises(RuntimeError):
                await lease.call(op, "gen")
            self.assertEqual(runtime.active, 0)
            if op == runtime.reserve:
                self.assertEqual(runtime.queued, 0)
                runtime.generation = lambda: "gen"
                runtime.reserve("gen")
        self.assertEqual(runtime.queued, 1)
        runtime.release(queued=True)
        for queued in [True, False]:
            with self.assertRaises(RuntimeError):
                runtime.release(queued=queued)
        self.assertEqual((runtime.active, runtime.queued), (0, 0))

    async def test_cancel_while_releasing(self):
        import threading
        from unittest.mock import AsyncMock
        gate = threading.Event()
        entered = asyncio.Event()
        loop = asyncio.get_running_loop()

        def delayed_release(uncertain):
            loop.call_soon_threadsafe(entered.set)
            gate.wait(2)

        first = True
        async def receive():
            nonlocal first
            if first:
                first = False
                return {"type": "http.request", "body": b""}
            await asyncio.Future()

        self.runtime.release.side_effect = delayed_release
        task = asyncio.create_task(self.g.exchange(
            dict(headers=[(b"authorization", self.g.auth)], path="/ready", query_string=b""),
            receive, AsyncMock()))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.assertEqual(self.g.outstanding, 1)
            self.assertTrue(self.g.slots.locked())
        finally:
            gate.set()
        await self.g.drain()
        self.assertEqual(self.g.outstanding, 0)
        self.runtime.release.assert_called_once_with(False)

    async def test_stream_mismatch_never_forwarded(self):
        for path, frame in [(CHAT, SSE.split(b"\n\n")[0] + b"\n\n"),
                            ("/api/chat", ND.splitlines(keepends=True)[0])]:
            for prefix in (b"", frame):
                self.output = prefix + frame.replace(TAG.encode(), b"other:tag")
                result = await self.c.post(path, json=BODY)
                self.assertEqual(result.status_code, 200 if prefix else 502)
                self.assertTrue(result.content.startswith(prefix))
                self.assertNotIn(b"other:tag", result.content)
                self.assertIn(b"error", result.content)
                await self.g.drain()

    async def test_external_history_and_tools_untouched(self):
        history = [
            dict(role="user", content="Keep this verbatim"),
            dict(role="assistant", content="", tool_calls=[{
                "id":"x", "type":"function", "function":{"name":"external_tool", "arguments":"{}"}}]),
            dict(role="tool", tool_call_id="x", content="external output"),
            dict(role="user", content="continue"),
        ]
        for path, result in [(CHAT, SSE), ("/api/chat", ND)]:
            self.output = result
            raw = json.dumps(dict(BODY,messages=history,tools=[{"type":"function",
                "function":{"name":"external_tool","parameters":{"type":"object"}}}]), indent=1).encode()
            reply = await self.c.post(path, content=raw)
            self.assertEqual(reply.content,result)
            self.assertEqual(self.received_raw,raw)

    async def test_gateway_and_managed_share_capacity_in_both_orders(self):
        from ollama_ngrok.lifecycle import Runtime, managed_settings
        owner = self.g.runtime = Runtime()
        owner.generation = lambda: "gen"
        owner._state = self.runtime._state
        owner.env.update(self.runtime.env)
        owner.settings.update(self.runtime.settings)
        token = managed_settings.set(owner.settings)
        try:
            owner.reserve("gen")
            owner.activate("gen")
        finally:
            managed_settings.reset(token)
        try:
            self.assertEqual((await self.c.post(CHAT, json=BODY)).status_code, 503)
            await self.g.drain()
            self.assertEqual((owner.active, owner.queued), (1, 0))
        finally:
            owner.release()
        blocked = []
        async def during_gateway(request):
            token = managed_settings.set(owner.settings)
            owner.reserve("gen")
            try:
                owner.activate("gen")
            except RuntimeError:
                owner.release(queued=True)
                blocked.append(True)
            else:
                blocked.append(False)
                owner.release()
            finally:
                managed_settings.reset(token)
            return await self.reply(request)
        await self.g.client.aclose()
        self.g.client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(during_gateway))
        self.assertEqual((await self.c.post(CHAT, json=BODY)).status_code, 200)
        await self.g.drain()
        self.assertTrue(blocked and all(blocked))
        self.assertEqual(self.received, BODY)
        self.assertEqual((owner.active, owner.queued), (0, 0))
