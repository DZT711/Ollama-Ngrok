"""No external tunnel, configured key, installed model or persistent user config."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


class NotebookSession(unittest.TestCase):
    def test_three_steps_only(self):
        cells = json.loads(Path("gateway.ipynb").read_text())["cells"]
        code = ["".join(c["source"]) for c in cells if c["cell_type"] == "code"]
        self.assertEqual(len(code), 3)
        self.assertFalse(any('patched_source' in c or '_ong_src' in c for c in code))
        self.assertIn('input(', code[1])
        self.assertFalse(any(c.get("outputs") or c.get("execution_count") for c in cells))

    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_precedence_and_alias(self):
        from ollama_ngrok.gateway_session import token
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp)/".env"
            env.write_text("NGROK_AUTHTOKEN=file\n")
            os.environ["NGROK_TOKEN"] = "alias"
            self.assertEqual(token(env), "alias")
            os.environ["NGROK_AUTHTOKEN"] = "canonical"
            self.assertEqual(token(env), "canonical")
            os.environ.clear()
            self.assertEqual(token(env), "file")
            with self.assertRaises(RuntimeError):
                token(None)

    def test_reuse_shutdown_and_redaction(self):
        from ollama_ngrok import gateway_session as session
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(GATEWAY_ALLOWED_MODELS=json.dumps({"fixture:test":"b"*64}),
                              OLLAMA_MODELS=tmp)
            with patch.object(session, 'Runtime') as constructor, patch.object(session, "start_gateway") as start, \
                    patch.object(session, "warmup", return_value={"state":"installed"}), \
                    patch.object(session, "_check_free"), patch.object(session, 'binary_path',return_value='fixture'), patch.object(session, "_load"), \
                    patch.object(session.Session, "preflight"), patch.object(session, "Tunnel") as tunnel:
                runtime = constructor.return_value
                runtime.store = Path(tmp)
                runtime._locks = []
                runtime._gateway = None
                runtime._child = None
                runtime.settings = {"APP_CONTEXT_START":4096}
                s = session.Session()
                s.start()
                first = start.call_args.kwargs["credential"]
                self.assertGreaterEqual(len(first), 32)
                self.assertNotIn(first, str(os.environ))
                self.assertNotIn(first, repr(s))
                start.return_value.gateway.draining = start.return_value.gateway.recovering = False
                start.return_value.gateway.generation = runtime.generation()
                runtime._gateway = start.return_value
                s.start()
                self.assertEqual(start.call_args.kwargs["credential"], first)
                os.environ["NGROK_AUTHTOKEN"] = "fake"
                s.publish()
                s.publish()
                tunnel.assert_called_once()
                s.stop()
                s.stop()
                tunnel.return_value.close.assert_called_once()
                start.return_value.stop.assert_called_once()
                runtime.stop.assert_called_once()

    def test_invalid_upstream_or_insecure_inspection(self):
        from ollama_ngrok.gateway_session import verify_tunnel
        url = 'https://example.invalid'
        record = dict(public_url=url, config=dict(inspect=False, addr="http://127.0.0.1:8000"))
        verify_tunnel(record, url)
        for addr in ("localhost:8000", "http://127.0.0.1:11434", "http://localhost:http://127.0.0.1:8000"):
            with self.assertRaises(RuntimeError):
                verify_tunnel(dict(record, config=dict(inspect=False,addr=addr)), url)
        record["config"]["inspect"] = True
        with self.assertRaises(RuntimeError):
            verify_tunnel(record, url)

    def test_embedded_module_import_without_repository_or_startup(self):
        import subprocess
        import sys
        code = ''.join(json.loads(Path('gateway.ipynb').read_text())['cells'][1]['source'])
        script = code.split('_missing =')[0] + '''
assert _r01_session.runtime is None
assert callable(_checks.qualify)
assert callable(_lifecycle.warmup)
'''
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run([sys.executable,'-I','-'],input=script,text=True,cwd=cwd,check=True)

    def test_handoff_requires_positive_idle_owner(self):
        from ollama_ngrok.gateway_session import handoff
        import threading
        owner = Mock(_guard=threading.RLock(),store='store',port=11434,active=1,queued=0,
                     _gateway=None,quarantined=False)
        other = Mock(store='store',port=11434)
        with self.assertRaises(RuntimeError):
            handoff(owner,other,True)
        owner.active = 0
        with self.assertRaises(RuntimeError):
            handoff(owner,other,False)
        owner.stop.assert_not_called()
        handoff(owner,other,True)
        owner.stop.assert_called_once()

    def test_credential_not_printed_by_safe(self):
        from ollama_ngrok.gateway_session import safe
        with self.assertRaises(RuntimeError) as caught:
            safe(Mock(side_effect=ValueError("private fixture value")))
        self.assertNotIn("private fixture value",str(caught.exception))

    def test_refuse_reused_account_token(self):
        from ollama_ngrok.gateway import start_gateway
        import secrets
        for name in ("ROUTER_API_KEY","OLLAMA_API_KEY","NGROK_TOKEN","NGROK_AUTHTOKEN"):
            os.environ[name] = secrets.token_urlsafe()
            with self.assertRaisesRegex(ValueError,"separate credentials"):
                start_gateway(Mock(),credential=os.environ[name])
