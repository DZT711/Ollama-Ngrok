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
SSE = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in EVENTS) + b"data: [DONE]\n\n"
ND = '{"message":{"content":"猫"}}\n{"done":true}\n'.encode()


class Chunks(httpx.AsyncByteStream):
    def __init__(self, data):
        self.data = data

    async def __aiter__(self):
        for b in self.data:
            yield bytes([b])


class Routes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runtime = Mock(port=11434, settings={"OLLAMA_NUM_PARALLEL": 1})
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

    async def reply(self, r):
        self.assertNotIn("authorization", r.headers)
        if r.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": TAG, "digest": self.digest},
                                                        {"name": "hidden", "digest": "bad"}]})
        if r.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["tools"]})
        if r.url.path == "/api/version":
            return httpx.Response(200, json={"version": "1"})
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
        self.output = b'{"response":"ok","done":true}'
        self.assertEqual((await self.c.post("/api/generate", json=dict(model=TAG, prompt="hi", stream=False))).content, self.output)

    async def test_truncated(self):
        self.output = SSE[:-14]
        result = await self.c.post(CHAT, json=BODY)
        self.assertIn("error", result.text)
        self.runtime.release.assert_called_with(True)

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
        self.runtime.release.assert_called_with(True)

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
        self.runtime.release.assert_called_with(True)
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
