"""Invariants for transport fragmentation, independent of the ASGI client."""
import asyncio
import json
import unittest

from ollama_ngrok.protocols import bounded_read, chunks, frames

TAG = "test:latest"
ND = '{"model":"test:latest","response":"猫"}\n'.encode()
END = b'{"done":true}\n'
SSE = b'data: {"model":"test:latest","choices":[{"delta":{"content":"hi"}}]}\n\n'
FINISH = b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
USAGE = b'data: {"choices":[],"usage":{"total_tokens":3}}\n\n'
DONE = b'data: [DONE]\n\n'


class Transport:
    def __init__(self, *parts, **headers):
        self.parts = parts
        self.headers = headers
        self.reads = 0

    async def aiter_bytes(self):
        for part in self.parts:
            self.reads += 1
            yield part


async def collect(parts, sse, limit):
    return [item async for item in frames(Transport(*parts), sse, TAG, limit)]


class FrameBoundaries(unittest.IsolatedAsyncioTestCase):
    async def test_all_splits(self):
        for sse, events in [(False, [ND, END]), (True, [SSE, FINISH, USAGE, DONE])]:
            for newline in (b'\n', b'\r\n'):
                wire = [item.replace(b'\n', newline) for item in events]
                raw = b''.join(wire)
                bound = max(map(len, wire))
                for i in range(len(raw) + 1):
                    if i % 50 == 0:
                        await asyncio.sleep(0)
                    parts = (raw[:i], raw[i:])
                    out = await collect(parts, sse, bound)
                    self.assertEqual(b''.join(x for x, _ in out), raw)
                    self.assertEqual([end for _, end in out], [False]*(len(wire)-1)+[True])
                    with self.assertRaises(ValueError):
                        await collect(parts, sse, bound - 1)

    async def test_tool_fragments_and_usage(self):
        def tool_event(call):
            data = {"model": TAG, "choices": [{"delta": {"tool_calls": [call]}}]}
            return b'data: ' + json.dumps(data).encode() + b'\n\n'
        first = tool_event({"index": 0, "id": "call1", "function": {"arguments": '{"x":'}})
        last = tool_event({"index": 0, "function": {"arguments": '1}'}})
        raw = first + last + FINISH + USAGE + DONE
        out = await collect([raw[i:i+1] for i in range(len(raw))], True, len(first))
        self.assertEqual(out, [(first, False), (last, False), (FINISH, False), (USAGE, False), (DONE, True)])

    async def test_identity_before_content(self):
        for sse, event in [(False, ND), (True, SSE)]:
            for wrong in (event.replace(TAG.encode(), b"test:old"),
                          event.replace(b'"model":"test:latest",', b'')):
                for prior in (b'', event):
                    seen = []
                    with self.assertRaises(ValueError):
                        async for part, _ in frames(Transport(prior + wrong), sse, TAG):
                            seen.append(part)
                    self.assertEqual(b''.join(seen), prior)
        for raw, sse in [(END, False), (FINISH + DONE, True),
                         (ND + b'{"done":true,"response":"unexpected"}\n', False),
                         (SSE + FINISH.replace(b'{}', b'{"content":"extra"}') + DONE, True),
                         (SSE + FINISH + USAGE.replace(b'{"choices"', b'{"model":"other","choices"') + DONE, True)]:
            with self.assertRaises(ValueError):
                await collect([raw], sse, 512)

    async def test_invalid_or_truncated(self):
        for raw, sse in [(ND[:-1], False), (ND + END[:-1], False),
                         (ND.replace('猫'.encode(), b'\xff'), False),
                         (SSE + DONE, True), (SSE + FINISH + DONE[:-1], True),
                         (SSE + FINISH + SSE + DONE, True),
                         (SSE + FINISH.replace(b'"stop"', b'1') + DONE, True),
                         (ND.replace(b'"response"', b'"done"') + END, False),
                         (SSE + b'data: {bad}\n\n', True),
                         (SSE + b'data: {"choices":null}\n\n', True),
                         (SSE + b'data: {}\ndata: {}\n\n', True)]:
            with self.assertRaises(ValueError):
                await collect([raw], sse, 512)

    async def test_eager_limits(self):
        for sse in (False, True):
            transport = Transport(b'x'*15, b'xx', b'trailer')
            with self.assertRaises(ValueError):
                await anext(frames(transport, sse, TAG, 16))
            self.assertEqual(transport.reads, 2)
        with self.assertRaises(ValueError):
            await collect([b':a\n'*30 + b'\n' + SSE + FINISH + DONE], True, len(SSE))

    async def test_bounded_read(self):
        self.assertEqual(await bounded_read(Transport(b'ab', b'cd'), 4), b'abcd')
        for transport in (Transport(b'abcde'), Transport(b'a', b'bcde'),
                          Transport(b'x', **{'content-encoding': 'gzip'}),
                          Transport(b'x', **{'content-length': '5'})):
            with self.assertRaises(ValueError):
                await bounded_read(transport, 4)
            if transport.headers:
                self.assertEqual(transport.reads, 0)
        sizes = [len(part) async for part in chunks(Transport(bytes(131072)))]
        self.assertEqual(sum(sizes), 131072)
        self.assertLessEqual(max(sizes), 65536)
