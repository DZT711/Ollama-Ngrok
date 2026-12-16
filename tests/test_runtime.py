import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

from ollama_ngrok.lifecycle import Runtime


class Ownership(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.exe = self.root / 'ollama'
        self.exe.write_text(f'#!{sys.executable}\n' + """
import os, http.server
assert 'OLLAMA_ORIGINS' not in os.environ
host, port = os.environ['OLLAMA_HOST'].split(':')
assert host == '127.0.0.1'
class API(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"version":"test"}')
http.server.HTTPServer((host, int(port)), API).serve_forever()
""")
        self.exe.chmod(0o700)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            self.port = sock.getsockname()[1]
        self.args = dict(port=self.port, store=str(self.root/'models'),
                         executable=str(self.exe))
        self.owner = Runtime(**self.args)
        self.addCleanup(self.owner.stop)

    def test_failed_reconfiguration_recovers_real_owner(self):
        self.exe.write_text(self.exe.read_text().replace(
            'self.send_response(200)',
            'self.send_response(503 if os.environ["OLLAMA_MAX_QUEUE"] == "971" else 200)'))
        before = self.owner.start()
        original = self.owner.settings.copy()
        with self.assertRaisesRegex(RuntimeError, "Unexpected version"):
            self.owner.apply({"OLLAMA_MAX_QUEUE": 971})
        self.owner.require_owner()
        self.assertEqual(self.owner.settings, original)
        self.assertNotEqual(before["generation"], self.owner.start()["generation"])

    def test_repeat_and_handoff(self):
        first = self.owner.start()
        self.assertEqual(first, self.owner.start())
        other = Runtime(**self.args)
        with self.assertRaises(RuntimeError):
            other.start()
        self.assertEqual(other.attach(), first)
        with self.assertRaises(RuntimeError):
            other.require_owner()
        other.stop()
        self.owner.require_owner()
        self.owner.stop()
        self.owner.stop()
        self.addCleanup(other.stop)
        self.assertNotEqual(first, other.start())

    def test_foreign(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', self.port))
            sock.listen()
            with self.assertRaises(RuntimeError):
                self.owner.start()
            self.owner.stop()
            self.assertTrue(sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN))

    def test_cross_process(self):
        record = self.owner.start()
        code = f'from ollama_ngrok.lifecycle import Runtime; r=Runtime(**{self.args!r}); assert r.attach()=={record!r}; r.stop()'
        subprocess.run([sys.executable, '-c', code], check=True, timeout=5)
        self.owner.require_owner()

    def test_delayed_readiness(self):
        from unittest.mock import patch
        with patch.object(self.owner, '_probe', side_effect=[TimeoutError(), 'test']):
            self.assertEqual(self.owner.start()['version'], 'test')

    def test_failed_start_releases_lock(self):
        bad = Runtime(**dict(self.args, executable='/bin/false'))
        with self.assertRaises(RuntimeError):
            bad.start()
        self.owner.start()

    def test_stale_record_and_pid_reuse(self):
        import json
        state = self.owner.start()
        other = Runtime(**self.args)
        state['identity'][0] = 'stale'
        self.owner.record.write_text(json.dumps(state))
        with self.assertRaises(RuntimeError):
            other.attach()
        self.assertFalse(self.owner.running())
        self.assertIsNone(self.owner._child.poll())
        self.owner.stop()
        self.owner.record.write_text('{')
        with self.assertRaises(RuntimeError):
            other.attach()
        self.owner.start()

    def test_interrupted_shutdown(self):
        from unittest.mock import patch
        self.owner.start()
        with patch.object(self.owner._child, 'wait', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.owner.stop()
        with self.assertRaises(RuntimeError):
            Runtime(**self.args).start()
        self.owner.stop()
        self.owner.start()

    def test_same_store_different_port(self):
        self.owner.start()
        with self.assertRaises(RuntimeError):
            Runtime(**dict(self.args, port=self.port-1)).start()

    def test_wildcards_ignored(self):
        from unittest.mock import patch
        with patch.dict(os.environ, OLLAMA_HOST='*', OLLAMA_ORIGINS='*'):
            r = Runtime(**self.args)
            self.addCleanup(r.stop)
            r.start()

    def test_race(self):
        code = f"""
from ollama_ngrok.lifecycle import Runtime
r = Runtime(**{self.args!r})
input()
try:
    r.start()
except RuntimeError:
    print('blocked', flush=True)
else:
    print('owner', flush=True)
    try:
        input()
    finally:
        r.stop()
"""
        from contextlib import ExitStack
        with ExitStack() as stack:
            peers = [stack.enter_context(subprocess.Popen(
                [sys.executable, '-c', code], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, text=True)) for _ in range(2)]
            for peer in peers:
                peer.stdin.write('\n')
                peer.stdin.flush()
            self.assertEqual(sorted(peer.stdout.readline().strip() for peer in peers),
                             ['blocked', 'owner'])
            for peer in peers:
                if peer.poll() is None:
                    try:
                        peer.stdin.write('\n')
                        peer.stdin.flush()
                    except BrokenPipeError:
                        pass
                self.assertEqual(peer.wait(5), 0)

    def test_owner_crash(self):
        # Simulate abrupt kernel death. The test backend exits on its own after a short delay.
        self.exe.write_text(self.exe.read_text().replace('import os, http.server',
            'import os, http.server, signal; signal.alarm(2)'))
        code = f"""
import os
from ollama_ngrok.lifecycle import Runtime
r = Runtime(**{self.args!r})
r.start()
os._exit(0)
"""
        subprocess.run([sys.executable, '-c', code], timeout=5, check=True)
        record = self.owner.record.read_text()
        state = json.loads(record)
        self.assertEqual(state['store'], self.args['store'])
        with self.assertRaises(RuntimeError):
            self.owner.attach()
        with self.assertRaises(RuntimeError):
            self.owner.start()

        # The orphan self-expires. Wait for exit before releasing its temporary home.
        import select
        fd = os.pidfd_open(state['pid'])
        try:
            self.assertTrue(select.select([fd], [], [], 5)[0])
        finally:
            os.close(fd)
        if self.owner.record.read_text() == record:
            self.owner.record.unlink()

    def test_controller_retirement(self):
        import threading
        from types import SimpleNamespace
        from ollama_ngrok.lifecycle import retire_legacy
        old = SimpleNamespace(_lock=threading.Lock(), _stop=threading.Event())
        with self.assertRaises(RuntimeError):
            retire_legacy({'ngrok_controller': old})
        self.assertTrue(old._stop.is_set())
        self.assertFalse(old.start())
        self.assertFalse(old._check())

    def test_server_export_without_widgets(self):
        import json
        cells = [''.join(c['source']) for c in json.loads(Path('agent-server.ipynb').read_text())['cells']
                 if c['cell_type'] == 'code']
        # Exercise the actual server shell with a disposable port and fake binary.
        code = cells[0] + f"""
os.environ["OLLAMA_MODELS"] = {self.args["store"]!r}
_runtime = Runtime(**{self.args!r})
"""
        import textwrap
        body = '\n'.join([cells[1], 'before = state', cells[0], cells[1],
                          "assert before == state and 'ipywidgets' not in sys.modules", cells[2]])
        code += 'try:\n' + textwrap.indent(body, '    ') + '\nfinally:\n'
        code += textwrap.indent('\n'.join(cells[3:]), '    ') + "\nassert _runtime.status() == 'offline'\n"
        subprocess.run([sys.executable, '-IS', '-'], input=code.encode(), cwd=self.root,
                       check=True, timeout=10, stdout=subprocess.DEVNULL)

    def test_bounded_safe_failure_log(self):
        self.exe.write_text(f'#!{sys.executable}\n' + """
import os
for i in range(128):
    os.write(2, b"private-marker " + b"x" * 8192 + b" permission denied\\n")
raise SystemExit(17)
""")
        with self.assertRaisesRegex(RuntimeError, '17'):
            self.owner.start(timeout=5)
        log = self.owner.diagnostics()
        self.assertLessEqual(len(log), 32)
        self.assertIn('permission denied', str(log))
        self.assertNotIn('private-marker', str(log))
        self.assertFalse(self.owner.record.exists())
        self.assertIsNone(self.owner._reader)
        self.assertFalse(self.owner._locks)

    def test_repeated_cleanup_and_child_exit(self):
        for _ in range(3):
            self.owner.start()
            worker = self.owner._reader
            self.owner.start()
            self.assertIs(worker, self.owner._reader)
            self.owner._child.terminate()
            self.owner._child.wait(timeout=5)
            self.assertFalse(self.owner.running())
            self.owner.stop()
            self.assertFalse(worker.is_alive())
            self.assertFalse(self.owner.record.exists())

    def test_timeout_cleans_worker_and_locks(self):
        with self.assertRaisesRegex(RuntimeError, 'deadline'):
            self.owner.start(timeout=0)
        self.assertFalse(self.owner._locks)
        self.assertIsNone(self.owner._reader)
        self.owner.start()

    def test_invalid_version_releases_resources(self):
        self.exe.write_text(self.exe.read_text().replace('{"version":"test"}', '[]'))
        with self.assertRaisesRegex(RuntimeError, 'version'):
            self.owner.start()
        self.assertFalse(self.owner._locks)
        self.assertIsNone(self.owner._reader)

    def test_stop_preserves_different_generation(self):
        state = self.owner.start()
        state['generation'] = 'different'
        self.owner.record.write_text(json.dumps(state))
        try:
            self.owner.stop()
            self.assertEqual(json.loads(self.owner.record.read_text()), state)
        finally:
            if self.owner.record.exists() and json.loads(self.owner.record.read_text()) == state:
                self.owner.record.unlink()

    def test_generation_lease(self):
        import concurrent.futures
        gen = self.owner.start()["generation"]
        self.owner.reserve(gen)
        with concurrent.futures.ThreadPoolExecutor() as pool:
            for fn in (self.owner.stop, lambda: self.owner.apply({"OLLAMA_MAX_QUEUE": 9})):
                with self.assertRaises(RuntimeError):
                    pool.submit(fn).result(2)
        self.owner.activate(gen)
        with self.assertRaises(RuntimeError):
            self.owner.stop()
        self.owner.release(True)
        self.assertFalse(self.owner.running())
        self.owner.start()
        with self.assertRaises(RuntimeError):
            self.owner.reserve(gen)

    def test_worker(self):
        import secrets
        import http.client
        from unittest.mock import patch
        from ollama_ngrok.gateway import start_gateway
        self.owner.start()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with patch.dict(os.environ, GATEWAY_PORT=str(port), GATEWAY_API_KEY=secrets.token_hex(),
                        GATEWAY_ALLOWED_MODELS='{"a:b":"digest"}'):
            worker = start_gateway(self.owner)
            try:
                self.assertIs(worker, start_gateway(self.owner))
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                conn.request("GET", "/health")
                self.assertEqual(conn.getresponse().status, 200)
                conn.close()
            finally:
                worker.stop()
            self.assertFalse(worker.thread.is_alive())

    def test_adapter_generation_and_safe_restart(self):
        from unittest.mock import patch
        self.owner.start()
        client = self.owner.adapter()
        self.assertIs(client, self.owner.adapter())
        self.owner.stop()
        self.owner.start()
        with patch('ollama_ngrok.backend.urlopen') as send:
            with self.assertRaises(RuntimeError):
                client.models()
            send.assert_not_called()
        self.assertIsNot(client, self.owner.adapter())
        self.assertEqual(self.owner.queued + self.owner.active, 0)
