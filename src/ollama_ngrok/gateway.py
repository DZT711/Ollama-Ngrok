"""Optional single-worker local gateway. No client headers reach the backend."""
import asyncio
from collections import deque
import hmac
import json
import os
import secrets
import socket
import threading
import time

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from .budgets import check_budget
from .leases import Lease, OwnerLane
from .protocols import bounded_read, CHAT, GET, FIELDS, decode, frames, validate


class ClosingStream(httpx.AsyncByteStream):
    """HTTPX marks responses closed before awaiting transport cleanup."""
    def __init__(self, stream):
        self.stream = stream
        self.complete = False

    async def __aiter__(self):
        async for chunk in self.stream:
            yield chunk

    async def aclose(self):
        async def close_transport():
            async with asyncio.timeout(5):
                await self.stream.aclose()
        closing = asyncio.create_task(close_transport())
        interrupted = False
        while not closing.done():
            try:
                await asyncio.shield(closing)
            except asyncio.CancelledError:
                interrupted = True
        closing.result()
        self.complete = True
        if interrupted:
            raise asyncio.CancelledError


async def _protect_close(response):
    if not response.is_closed:
        response.stream = ClosingStream(response.stream)


class Exchange(Response):
    def __init__(self, gateway):
        super().__init__()
        self.gateway = gateway

    async def __call__(self, scope, receive, send):
        await self.gateway.exchange(scope, receive, send)


class Gateway:
    def __init__(self, runtime, key, allowed, *, concurrency=1, queue=4, rate=30,
                 deadline=300, idle=90, max_body=16 << 20, transport=None):
        if not key.isascii() or len(key) < 24 or not key.isprintable() or " " in key:
            raise ValueError("Provide a private gateway credential")
        if not allowed or any(not tag.rsplit("/", 1)[-1].count(":") or not digest
                              for tag, digest in allowed.items()):
            raise ValueError("Pin installed model tags and digests")
        if any(type(x) is not int or x <= 0 for x in (concurrency, rate, deadline, idle, max_body)):
            raise ValueError("Invalid gateway limits")
        if type(queue) is not int or queue < 0 or concurrency > runtime.settings["OLLAMA_NUM_PARALLEL"]:
            raise ValueError("Invalid queue or concurrency")
        self.runtime, self.generation = runtime, runtime.generation()
        self.version = runtime._state["version"]
        self.origin = f"127.0.0.1:{runtime.port}"
        self.instance = secrets.token_hex(12)
        self.auth = b"Bearer " + key.encode()
        self.allowed = dict(allowed)
        self.limit, self.queue, self.rate = concurrency, queue, rate
        self.deadline, self.idle, self.max_body = deadline, idle, max_body
        self.hits, self.events = deque(), deque(maxlen=64)
        self.slots = asyncio.Semaphore(concurrency)
        self.lane = OwnerLane(self)
        self.frame_limit = 8 << 20
        self.response_limit = 16 << 20
        self.metadata_limit = 8 << 20
        self.outstanding = 0
        self.draining = self.recovering = False
        self.recovery_seconds = None
        self.dispatches = self.closed_dispatch = 0
        self._next_restart = 0
        self.client = httpx.AsyncClient(base_url="http://" + self.origin, trust_env=False,
            headers={"Accept-Encoding": "identity"}, timeout=idle, transport=transport, event_hooks={"response":[_protect_close]}, limits=httpx.Limits(max_connections=concurrency))
        self.app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)

        async def endpoint(request: Request):
            return Exchange(self)

        for path in GET | FIELDS.keys():
            self.app.add_api_route(path, endpoint, methods=["GET" if path in GET else "POST"])

    async def __call__(self, scope, receive, send):
        await self.app(scope, receive, send)

    async def drain(self):
        await self.lane.drain()

    async def close(self):
        self.draining = True
        try:
            await self.drain()
        finally:
            self.lane.pool.shutdown(wait=False)
            await self.client.aclose()

    def retire_and_recover(self):
        """Last lease, under the runtime guard. No replay, polling restart or retry."""
        start = time.monotonic()
        r = self.runtime
        old = r._child
        stage = "ownership"
        replacement = None
        try:
            self.verify()
            if (r._gateway.gateway is not self or len(r._locks) != 2
                    or any(lock.closed or not os.path.samestat(os.fstat(lock.fileno()), os.stat(lock.name))
                           for lock in r._locks)):
                raise RuntimeError
            stage = "retirement"
            r.stop()
            if old.poll() is None or r._locks or r._child is not None:
                raise RuntimeError
            self.events.append("owner retired")
            # An unreaped runner in the retired child's process group blocks restart.
            try:
                os.killpg(old.pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError
            if self.draining:
                return
            stage = "restart cooldown"
            if start < self._next_restart:
                raise RuntimeError
            self._next_restart = start + 30
            stage = "owner startup"
            if self.draining:
                return
            state = r.start(timeout=8, install_missing=False)
            replacement = r._child
            stage = "replacement identity"
            if (self.draining or state["generation"] == self.generation
                    or state["version"] != self.version or state["origin"] != self.origin):
                raise RuntimeError
            stage = "installed model pins"
            rows = [m for m in r.adapter().models() if m["name"] in self.allowed]
            if (len(rows) != len(self.allowed) or {m["name"]:m["digest"] for m in rows} != self.allowed
                    or r.generation() != state["generation"] or self.draining):
                raise RuntimeError
            self.generation = state["generation"]
            self.events.append("owner recovered")
        except Exception:
            self.draining = True
            self.events.append("manual recovery required: " + stage)
            if replacement is not None and r._child is replacement:
                r.stop()
        finally:
            self.recovery_seconds = time.monotonic() - start
            self.recovering = False

    async def metadata(self, tag=None):
        method, path, args = ("POST", "/api/show", {"json": {"model": tag}}) if tag else (
            "GET", "/api/tags", {})
        async with self.client.stream(method, path, **args) as response:
            response.raise_for_status()
            result = decode(await bounded_read(response, self.metadata_limit))
            if tag and result.get("model", tag) != tag:
                raise ValueError("Unexpected metadata identity")
            return result

    def verify(self):
        r = self.runtime
        if (self.lane.failed or r.generation() != self.generation or r._state["origin"] != self.origin
                or r._state["version"] != self.version):
            raise RuntimeError

    async def inventory(self, lease):
        await lease.call(self.verify)
        result = await self.metadata()
        rows = [m for m in result["models"] if m["name"] in self.allowed]
        if len(rows) != len(self.allowed) or {m["name"]: m["digest"] for m in rows} != self.allowed:
            raise RuntimeError
        return rows

    async def exchange(self, scope, receive, send):
        path = scope["path"]
        started = terminal = pending = expired = disconnected = False
        generation = self.generation
        lease = None
        watcher = upstream = dispatch = None
        sse = path == CHAT

        async def begin(status, mime):
            nonlocal started
            started = True
            await send(dict(type="http.response.start", status=status,
                            headers=[(b"content-type", mime), (b"cache-control", b"no-store")]))

        async def emit(data, more=False):
            nonlocal terminal
            if terminal:
                return
            terminal = not more
            if terminal and watcher:
                # Completing the ASGI body itself can wake receive() with disconnect.
                watcher.cancel()
            await send(dict(type="http.response.body", body=data, more_body=more))

        async def reply(status, obj=None):
            if started:
                return await emit(b'data: {"error":{"message":"incomplete stream"}}\n\n'
                                  if sse else b'{"error":"incomplete stream"}\n')
            await begin(status, b"application/json")
            if obj is None:
                obj = {"error": {"message": "request failed", "code": status}
                       if path.startswith("/v1/") else "request failed"}
            await emit(obj if isinstance(obj, bytes) else json.dumps(obj).encode())

        async def disconnect(task):
            nonlocal disconnected
            while True:
                if (await receive())["type"] == "http.disconnect":
                    self.events.append("client disconnected")
                    disconnected = True
                    task.cancel()
                    return

        if path == "/health":
            return await reply(200, {"alive": True})
        headers = scope["headers"]
        tokens = [v for k, v in headers if k == b"authorization"]
        if len(tokens) != 1 or not hmac.compare_digest(tokens[0], self.auth):
            return await reply(401)
        if scope["query_string"] or any(k == b"content-encoding" for k, _ in headers):
            return await reply(400)
        now = time.monotonic()
        while self.hits and self.hits[0] <= now - 60:
            self.hits.popleft()
        if len(self.hits) >= self.rate:
            return await reply(429)
        self.hits.append(now)
        if self.draining or self.recovering or self.outstanding >= self.limit + self.queue:
            return await reply(503)
        self.outstanding += 1
        try:
            async with asyncio.timeout(self.deadline):
                raw = bytearray()
                while True:
                    event = await asyncio.wait_for(receive(), self.idle)
                    if event["type"] == "http.disconnect":
                        return
                    part = event.get("body", b"")
                    if len(part) > self.max_body - len(raw):
                        return await reply(413)
                    raw.extend(part)
                    if not event.get("more_body"):
                        break
                try:
                    if path in GET and raw:
                        raise ValueError
                    body = validate(path, raw, self.allowed) if path in FIELDS else {}
                except PermissionError:
                    return await reply(403)
                except (ValueError, TypeError, RecursionError):
                    return await reply(400)
                watcher = asyncio.create_task(disconnect(asyncio.current_task()))
                lease = Lease(self, generation)
                await lease.acquire()
                try:
                    rows = await self.inventory(lease)
                except (httpx.HTTPError, KeyError, ValueError, TypeError):
                    return await reply(503)
                if path == "/ready":
                    return await reply(200, dict(instance=self.instance, generation=self.generation,
                        origin=self.origin, version=self.version, models=self.allowed))
                if path == "/api/version":
                    return await reply(200, {"version": self.version})
                if path == "/api/tags":
                    return await reply(200, {"models": rows})
                if path == "/v1/models":
                    return await reply(200, {"object": "list", "data": [
                        dict(id=m["name"], object="model", owned_by="ollama",
                             digest=m["digest"]) for m in rows]})
                if path == "/capabilities":
                    out = {}
                    for tag, digest in self.allowed.items():
                        meta = await self.metadata(tag)
                        adapter = await lease.call(self.runtime.adapter)
                        row = await lease.call(adapter.registry.observe, tag, digest, meta,
                            self.version, dict(generation=self.generation, suite="gateway",
                                               settings=self.runtime.settings))
                        out[tag] = dict(digest=digest, reported=row["reported"])
                    await self.inventory(lease)
                    return await reply(200, out)
                if path != "/api/show":
                    try:
                        meta = await self.metadata(body["model"])
                    except (ValueError, httpx.HTTPStatusError):
                        return await reply(503)
                    try:
                        check_budget(body, meta, self.runtime.settings,
                                     self.runtime.env.get("OLLAMA_CONTEXT_LENGTH"))
                    except ValueError:
                        return await reply(400)
                    await lease.call(self.verify)
                pending = path != "/api/show"
                if pending:
                    self.dispatches += 1
                    dispatch = self.dispatches
                stream = pending and body.get("stream", not sse)
                async with self.client.stream("POST", path, content=bytes(raw),
                                              headers={"content-type": "application/json"}) as upstream:
                    status = upstream.status_code
                    if status != 200:
                        pending = pending and (status >= 500 or status in (408, 499))
                        return await reply(status if 400 <= status < 600 else 502)
                    if not stream:
                        data = await bounded_read(upstream, self.response_limit if pending else self.metadata_limit)
                        result = decode(data)
                        if (((pending or "model" in result) and result.get("model") != body["model"])
                                or "error" in result
                                or (pending and not sse and result.get("done") is not True)
                                or (sse and not result.get("choices"))):
                            raise ValueError
                        pending = False
                        return await reply(200, data)
                    async for chunk, done in frames(upstream, sse, body["model"], self.frame_limit):
                        if not started:
                            await begin(200, b"text/event-stream" if sse else b"application/x-ndjson")
                        pending = not done
                        await emit(chunk, not done)
        except asyncio.CancelledError:
            self.events.append("cancellation requested")
            if not disconnected or asyncio.current_task().cancelling() > 1:
                raise
        except (TimeoutError, httpx.TimeoutException):
            expired = True
            await reply(504)
        except RuntimeError:
            await reply(503)
        except Exception:
            await reply(502)
        finally:
            if watcher:
                watcher.cancel()
            if upstream is not None:
                if upstream.is_closed and getattr(upstream.stream, "complete", True):
                    if dispatch:
                        self.closed_dispatch = dispatch
                    self.events.append("upstream response closed")
                else:
                    self.lane.fail()
            if lease is None:
                self.outstanding -= 1
            else:
                if pending:
                    self.events.extend(["cancellation requested", "backend termination unknown"])
                cleanup = lease.finish(pending)
                # The FIFO worker reconciles late transitions even after ASGI cancellation.
                if not asyncio.current_task().cancelling() and not pending and not expired:
                    await asyncio.wait([cleanup], timeout=.01)
            if watcher:
                await asyncio.gather(watcher, return_exceptions=True)


class Worker:
    """One pre-bound loopback socket and one owned event loop per Runtime."""
    def __init__(self, gateway, port):
        self.gateway = gateway
        self.socket = socket.socket()
        try:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.socket.bind(("127.0.0.1", port))
            self.port = self.socket.getsockname()[1]
            config = uvicorn.Config(gateway, host="127.0.0.1", port=self.port,
                access_log=False, log_config=None, lifespan="off", proxy_headers=False,
                ws="none", server_header=False, timeout_graceful_shutdown=gateway.deadline)
            self.server = uvicorn.Server(config)
        except BaseException:
            self.socket.close()
            raise
        self.thread = threading.Thread(target=self._run, daemon=True, name="local-gateway")
        self.thread.start()

    def _run(self):
        async def worker():
            try:
                await self.server.serve(sockets=[self.socket])
            finally:
                try:
                    await self.gateway.close()
                finally:
                    self.socket.close()
        asyncio.run(worker())

    def stop(self):
        self.gateway.draining = True
        self.server.should_exit = True
        self.thread.join(self.gateway.deadline + 5)
        if self.thread.is_alive() or self.gateway.lane.failed:
            raise RuntimeError("Gateway still draining")


def start_gateway(runtime, *, credential=None):
    """Read only gateway settings. Never reuse a router or Ollama credential."""
    key = os.getenv("GATEWAY_API_KEY", "") if credential is None else credential
    if key in (os.getenv("ROUTER_API_KEY"), os.getenv("OLLAMA_API_KEY"), os.getenv("NGROK_AUTHTOKEN"), os.getenv("NGROK_TOKEN")):
        raise ValueError("Use separate credentials")
    try:
        models = decode(os.environ["GATEWAY_ALLOWED_MODELS"].encode())
        if any(not isinstance(d, str) or not d.strip() for d in models.values()):
            raise ValueError
        port = int(os.getenv("GATEWAY_PORT", "8000"))
        limits = {name: int(os.getenv("GATEWAY_" + key_name, default))
                  for name, key_name, default in [
                      ("queue", "QUEUE_SIZE", 4), ("concurrency", "MAX_CONCURRENT_REQUESTS", 1),
                      ("deadline", "REQUEST_TIMEOUT", 300), ("idle", "IDLE_TIMEOUT", 90),
                      ("rate", "RATE_LIMIT_PER_MINUTE", 30)]}
        limits["max_body"] = int(os.getenv("GATEWAY_MAX_BODY_MIB", "16")) << 20
    except (KeyError, ValueError):
        raise ValueError("Invalid gateway settings or missing model pins") from None
    with runtime._guard:
        previous = getattr(runtime, "_gateway", None)
        if previous and previous.gateway.lane.failed:
            raise RuntimeError("Inspect failed cleanup before replacing the runtime")
        if previous and previous.thread.is_alive():
            g = previous.gateway
            if (g.generation != runtime.generation() or g.draining or previous.port != port
                    or not hmac.compare_digest(g.auth, b"Bearer " + key.encode())
                    or g.allowed != models or previous.limits != limits):
                raise RuntimeError("Stop the previous gateway before changing settings")
            return previous
        worker = Worker(Gateway(runtime, key, models, **limits), port)
        worker.limits = limits
        runtime._gateway = worker
        until = time.monotonic() + 5
        while not worker.server.started:
            if not worker.thread.is_alive() or time.monotonic() > until:
                worker.server.should_exit = True
                raise RuntimeError("Gateway startup failed")
            time.sleep(.01)
        return worker
