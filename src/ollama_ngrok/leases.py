"""Serialize owner transitions off the event loop, including late cleanup."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading

from .lifecycle import abandoned, Runtime


class OwnerLane:
    """One FIFO worker. Admission stays charged until the cleanup barrier passes."""
    def __init__(self, gateway):
        self.gateway = gateway
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gateway-owner")
        self.cleanups = set()
        self.failed = False
        self.grace = 15

    def fail(self):
        self.failed = self.gateway.draining = True
        self.gateway.events.append("owner cleanup unconfirmed")

    async def drain(self):
        if self.cleanups:
            _, pending = await asyncio.wait(tuple(self.cleanups), timeout=self.grace)
            if pending:
                self.fail()
        if self.failed:
            raise RuntimeError("Owner cleanup unconfirmed")


class Lease:
    def __init__(self, gateway, generation=None):
        self.gateway = gateway
        self.generation = generation or gateway.generation
        self._finished = None
        self.lane = gateway.lane
        self.cancelled = threading.Event()
        self.state = None
        self.slot = False

    def _run(self, fn, args):
        if self.cancelled.is_set():
            return
        if self.lane.failed:
            raise RuntimeError("Owner cleanup unconfirmed")
        token = abandoned.set(self.cancelled)
        try:
            return fn(*args)
        finally:
            abandoned.reset(token)

    async def call(self, fn, *args):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.lane.pool, self._run, fn, args)

    def _transition(self, operation, state):
        operation(self.generation)
        self.state = state

    async def acquire(self):
        runtime = self.gateway.runtime
        await self.call(self._transition, runtime.reserve, "queued")
        await self.gateway.slots.acquire()
        self.slot = True
        await self.call(self._transition, runtime.activate, "active")

    def _release(self, uncertain):
        # Only this worker touches state. A running transition always finishes first.
        runtime = self.gateway.runtime
        if self.state and isinstance(runtime, Runtime):
            runtime.release_gateway(self.gateway, self.generation, uncertain, self.state == "queued")
        elif self.state == "active":
            runtime.release(uncertain)
        elif self.state == "queued":
            runtime.release(queued=True)
        self.state = None

    def finish(self, uncertain):
        if self._finished is not None:
            return self._finished
        self.cancelled.set()
        loop = asyncio.get_running_loop()
        future = loop.run_in_executor(self.lane.pool, self._release, uncertain)
        self._finished = future
        self.lane.cleanups.add(future)
        timer = loop.call_later(self.lane.grace, self.lane.fail)

        def complete(done):
            timer.cancel()
            self.lane.cleanups.discard(done)
            if done.cancelled() or done.exception():
                self.lane.fail()
                return
            self.gateway.outstanding -= 1
            if self.slot:
                self.gateway.slots.release()
            if uncertain:
                if self.gateway.runtime._child is None:
                    self.gateway.events.append("owner retired")
            else:
                self.gateway.events.append("admission released")

        future.add_done_callback(complete)
        return future
