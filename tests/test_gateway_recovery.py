"""Real HTTPX single-connection pool and disposable, process-owned HTTP fixture."""
import asyncio
import json
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import httpx

from ollama_ngrok.gateway import Gateway
from ollama_ngrok.lifecycle import Runtime

TAG = "demo:local"
SERVER = r"""
import os, json, http.server, time
from pathlib import Path
root = Path(__file__).parent
class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def do_GET(self):
        body = self.rfile.read(int(self.headers.get('content-length',0)))
        tag = 'demo:local'
        if self.path == '/api/version':
            data = dict(version='test')
        elif self.path == '/api/tags':
            data = dict(models=[dict(name=tag,digest='bad' if (root/'changed').exists() else 'abc')])
        elif self.path == '/api/show':
            data = dict(parameters='num_predict 32')
        else:
            request = json.loads(body)
            mode = request['messages'][0]['content']
            with (root/'calls').open('a') as f:
                print(mode,file=f)
            if mode=='connect':time.sleep(6)
            data = dict(model=tag,done=True,message=dict(content='ok'))
            if mode in ('generate','tool'):
                data.update(done=False,message={'tool_calls':[]} if mode=='tool' else {'content':'x'})
        payload = json.dumps(data).encode()+b'\n'
        if self.path.startswith('/v1/'):
            payload = b'data: {"model":"demo:local","choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        if body and self.path in ('/api/chat','/v1/chat/completions') and mode.startswith("Reply only"):
            msg=dict(content='PING',role='assistant')
            if self.path == '/api/chat':
                payload=json.dumps(dict(model=tag,message=msg,done=True,done_reason='stop')).encode()+b'\n'
            else:
                choice=dict(index=0,finish_reason='stop')
                choice['delta' if request['stream'] else 'message']=msg
                payload=json.dumps(dict(model=tag,choices=[choice],usage=dict(prompt_tokens=1,completion_tokens=1,total_tokens=2))).encode()
                if request['stream']:
                    payload=b'data: '+payload+b'\n\ndata: [DONE]\n\n'
        self.send_response(200)
        self.send_header("Content-Length",str(len(payload)+(100 if data.get("done") is False else 0)))
        self.end_headers()
        self.wfile.write(payload)
        if data.get("done") is False:time.sleep(6)
    do_POST = do_GET
host, port = os.environ['OLLAMA_HOST'].split(':')
http.server.ThreadingHTTPServer((host,int(port)),Handler).serve_forever()
"""


class Recovery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        exe = self.root / 'ollama'
        exe.write_text(f'#!{sys.executable}\n' + SERVER)
        exe.chmod(0o700)
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        self.owner = Runtime(port, self.root/'store', str(exe))
        self.owner.env['OLLAMA_CONTEXT_LENGTH'] = '4096'
        self.addCleanup(self.owner.stop)
        self.old = (await asyncio.to_thread(self.owner.start))['generation']
        self.child = self.owner._child
        self.g = Gateway(self.owner, secrets.token_hex(), {TAG:'abc'}, idle=1)
        self.owner._gateway = type('Worker', (), {'gateway':self.g})()
        self.addAsyncCleanup(self.g.close)

    async def request(self, mode='ok', path='/api/chat', drop=None, terminal=None):
        sent = False
        output = []
        async def receive():
            nonlocal sent
            if sent:
                await drop.wait() if drop else await asyncio.Future()
                return {'type':'http.disconnect'}
            sent = True
            body = dict(model=TAG, messages=[dict(role='user',content=mode)],stream=True)
            return {'type':'http.request','body':json.dumps(body).encode() if mode else b''}

        async def send(event):
            output.append(event)
            if event['type']=='http.response.body':
                if event.get('more_body') and mode in ('generate','tool'):
                    drop.set()
                if not event.get('more_body') and terminal:
                    await terminal()
        await self.g.exchange(dict(path=path,headers=[(b'authorization',self.g.auth)],query_string=b''),receive,send)
        return output

    def balanced(self):
        self.assertEqual((self.owner.active,self.owner.queued,self.g.outstanding),(0,0,0))
        self.assertFalse(self.g.slots.locked())

    async def test_terminal_then_late_disconnect(self):
        # Force a scheduling point inside actual HTTPX stream closure before pool removal.
        async def install(response):
            if response.request.url.path in ('/api/chat','/v1/chat/completions'):
                close = response.stream.aclose
                async def delayed():
                    await asyncio.sleep(0)
                    await close()
                response.stream.aclose = delayed
        self.g.client.event_hooks['response'].append(install)
        for _ in range(3):
            for path in ('/api/chat','/v1/chat/completions'):
                drop = asyncio.Event()
                async def late():
                    drop.set()
                events = await self.request(path=path,drop=drop,terminal=late)
                await self.g.drain()
                self.assertEqual(events[0]['status'],200)
                self.assertFalse(events[-1]['more_body'])
                self.balanced()
                ready = await self.request('', '/ready')
                self.assertEqual(ready[0]['status'],200)
        self.assertEqual(self.owner.generation(),self.old)
        self.assertNotIn('client disconnected',self.g.events)

    async def interrupt(self, mode):
        drop = asyncio.Event()
        task = asyncio.create_task(self.request(mode,drop=drop))
        if mode=='connect':
            async with asyncio.timeout(3):
                while not (self.root/'calls').exists():
                    await asyncio.sleep(.005)
            drop.set()
        await task
        await self.g.drain()
        self.balanced()
        self.assertIsNotNone(self.child.poll())
        self.assertIn('backend termination unknown', self.g.events)

    async def test_generation_recovery(self):
        await self.interrupt('generate')
        self.assertIn('upstream response closed',self.g.events)
        self.assertNotEqual(self.old,self.owner.generation())
        self.assertEqual((await self.request())[0]['status'],200)
        self.assertEqual((self.root/'calls').read_text().splitlines(),['generate','ok'])

    async def test_connect_interruption(self):
        await self.interrupt('connect')
        self.assertEqual(self.owner.generation(),self.g.generation)
        self.assertEqual((await self.request())[0]['status'],200)

    async def test_tool_interruption_pin_change_fails_closed(self):
        # Change inventory only after the original dispatch.
        stop = self.owner.stop
        def change():
            stop()
            (self.root/'changed').touch()
        with patch.object(self.owner,'stop',change):
            await self.interrupt('tool')
        self.assertTrue(self.g.draining)
        self.assertFalse(self.owner.running())
        self.assertEqual((await self.request('', '/ready'))[0]['status'],503)
        self.assertEqual((await self.request('', '/health'))[0]['status'],200)
        self.assertEqual((self.root/'calls').read_text().splitlines(),['tool'])

    async def test_shutdown_during_retirement(self):
        stop = self.owner.stop
        def shutdown():
            self.g.draining = True
            stop()
        with patch.object(self.owner,'stop',shutdown), patch.object(self.owner,'start') as start:
            await self.interrupt('generate')
            start.assert_not_called()

    async def test_no_recovery_on_cooldown(self):
        self.g._next_restart = time.monotonic()+30
        with patch.object(self.owner,'start') as start:
            await self.interrupt('tool')
            start.assert_not_called()
        self.assertTrue(self.g.draining)

    async def test_queue_cancellation_and_racing_followups(self):
        drop = asyncio.Event()
        task = asyncio.create_task(self.request('connect',drop=drop))
        async with asyncio.timeout(4):
            while not (self.root/'calls').exists():
                await asyncio.sleep(.005)
            queued = asyncio.Event()
            second = asyncio.create_task(self.request(drop=queued))
            while self.owner.queued != 1:
                await asyncio.sleep(.005)
            queued.set()
            await second
            await self.g.drain()
            self.assertEqual((self.owner.active,self.owner.queued),(1,0))
            other = [asyncio.create_task(self.request()) for _ in range(2)]
            while self.owner.queued != 2:
                await asyncio.sleep(.005)
            with patch.object(self.owner,'start',wraps=self.owner.start) as start:
                drop.set()
                await task
                for follow in other:
                    self.assertEqual((await follow)[0]['status'],503)
                await self.g.drain()
                start.assert_called_once()
        self.balanced()
        self.assertEqual((self.root/'calls').read_text().splitlines(),['connect'])
        self.assertEqual((await self.request())[0]['status'],200)

    async def test_cancel_terminal_send_keeps_confirmed_owner(self):
        async def cancel():
            raise asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.request(terminal=cancel)
        await self.g.drain()
        self.balanced()
        self.assertEqual(self.owner.generation(),self.old)
        self.assertEqual((await self.request())[0]['status'],200)

    async def test_cleanup_cancellation_propagates_after_close(self):
        closing, resume = asyncio.Event(), asyncio.Event()
        async def install(response):
            if response.request.url.path == '/api/chat':
                close = response.stream.aclose
                async def delayed():
                    closing.set()
                    await resume.wait()
                    await close()
                response.stream.aclose = delayed
        self.g.client.event_hooks['response'].insert(0,install)
        task = asyncio.create_task(self.request())
        await asyncio.wait_for(closing.wait(),3)
        task.cancel()
        await asyncio.sleep(0)
        self.assertEqual(self.owner.active,1)
        resume.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await self.g.drain()
        self.balanced()
        self.assertEqual((await self.request())[0]['status'],200)

    async def test_stale_and_double_release(self):
        from ollama_ngrok.leases import Lease
        lease = Lease(self.g)
        self.g.outstanding += 1
        await lease.acquire()
        cleanup = lease.finish(False)
        self.assertIs(cleanup,lease.finish(True))
        await self.g.drain()
        self.balanced()
        self.owner.reserve(self.old)
        with self.assertRaises(RuntimeError):
            self.owner.release_gateway(self.g,'stale',False,True)
        self.assertEqual(self.owner.queued,1)
        self.owner.release(queued=True)

    @unittest.skipUnless(__import__('shutil').which('newman'),'Optional Newman missing')
    async def test_newman_real_loopback(self):
        from ollama_ngrok.gateway import Worker
        from ollama_ngrok import stream_checks
        key = secrets.token_urlsafe()
        worker = Worker(Gateway(self.owner,key,{TAG:'abc'}),0)
        try:
            async with asyncio.timeout(5):
                while not worker.server.started:
                    await asyncio.sleep(.01)
            url=f'http://127.0.0.1:{worker.port}'
            suite = Path('docs/r01.postman_collection.json').read_text().replace(stream_checks.LOCAL,url)
            with patch.object(stream_checks,'LOCAL',url):
                report=await asyncio.to_thread(stream_checks.run_newman,
                    suite,url,key,TAG,'abc')
            self.assertEqual(report['state'],'PASS',report)
        finally:
            await asyncio.to_thread(worker.stop)

    async def test_wire_disconnect_and_followup(self):
        from ollama_ngrok.gateway import Worker
        worker = Worker(self.g,0)
        self.owner._gateway = worker
        try:
            async with asyncio.timeout(8):
                while not worker.server.started:
                    await asyncio.sleep(.01)
                base = f"http://127.0.0.1:{worker.port}"
                async with httpx.AsyncClient(base_url=base,trust_env=False,
                                              headers={"Authorization":self.g.auth}) as client:
                    data = dict(model=TAG,stream=True,messages=[dict(role="user",content="generate")])
                    started = time.monotonic()
                    async with client.stream('POST','/api/chat',json=data) as response:
                        self.assertEqual(response.status_code,200)
                        self.assertFalse(json.loads(await anext(response.aiter_lines()))['done'])
                    closed = time.monotonic()
                    while self.g.outstanding:
                        await asyncio.sleep(.005)
                    balanced = time.monotonic()
                    self.balanced()
                    self.assertIn("client disconnected",self.g.events)
                    self.assertEqual(self.g.closed_dispatch,1)
                    self.assertIsNotNone(self.child.returncode)
                    self.assertNotEqual(self.g.generation,self.old)
                    self.assertEqual((await client.get('/ready')).status_code,200)
                    data["messages"][0]["content"]='ok'
                    reply = await client.post('/api/chat',json=data)
                    self.assertEqual(reply.json()['message']['content'],'ok')
                    self.metrics = dict(client_close_ms=round((closed-started)*1000,1),
                                        balanced_after_close_ms=round((balanced-closed)*1000,1),
                                        owner_recovery_ms=round(self.g.recovery_seconds*1000,1),
                                        followup_ms=round((time.monotonic()-balanced)*1000,1))
        finally:
            await asyncio.to_thread(worker.stop)

    async def test_unverified_lock_blocks_restart_and_signalling(self):
        lock = Path(self.owner._locks[0].name)
        # Simulate inconsistent metadata without changing a real ownership lock.
        with patch('ollama_ngrok.gateway.os.path.samestat',return_value=False), \
                patch.object(self.owner,'start') as start:
            await self.request('generate',drop=asyncio.Event())
            await self.g.drain()
            start.assert_not_called()
        self.assertTrue(lock.is_file())
        self.assertTrue(self.owner.quarantined and self.g.draining)
        self.assertIsNone(self.child.poll())
        self.balanced()

    async def test_restart_failure_stays_offline(self):
        with patch.object(self.owner,'start',side_effect=RuntimeError('private fixture value')) as start:
            await self.interrupt('generate')
        start.assert_called_once_with(timeout=8,install_missing=False)
        self.assertTrue(self.g.draining)
        self.assertNotIn('private fixture value',repr(self.g.events))
        self.assertEqual((await self.request('', '/ready'))[0]['status'],503)
        self.assertFalse(self.owner.running())

    async def test_terminal_send_failure_no_duplicate(self):
        sent = []
        async def failure():
            sent.append(1)
            raise BrokenPipeError
        await self.request(terminal=failure)
        await self.g.drain()
        self.balanced()
        self.assertEqual(sent,[1])
        self.assertEqual(self.owner.generation(),self.old)
