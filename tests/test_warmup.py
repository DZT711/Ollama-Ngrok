"""Exercise the actual owner, lease and adapter paths with in-memory Ollama responses."""
import io
import json
import os
import unittest
from unittest.mock import patch

from ollama_ngrok.config import DEFAULTS
from ollama_ngrok.lifecycle import Runtime, managed_inventory, managed_settings
from ollama_ngrok.warmup import warmup, WarmupError


class Warmup(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch("ollama_ngrok.lifecycle.settings", return_value=DEFAULTS.copy()))
        self.runtime = Runtime()
        self.runtime._state = {"generation": "fixture"}
        self.enterContext(patch.object(self.runtime, "require_owner"))
        self.enterContext(patch.object(self.runtime, "stop"))
        self.enterContext(patch("ollama_ngrok.backend.urlopen", side_effect=self.reply))
        self.tag, self.digest = "local:7b", "a"*64
        self.pin = dict(name=self.tag, digest=self.digest)
        self.installed = [self.pin]
        self.resident = []
        self.metadata = {"capabilities": ["completion", "thinking"]}
        self.loaded = [dict(self.pin, context_length=4096)]
        self.completion = dict(model=self.tag, done=True, message={"role": "assistant", "content": "123"},
                               done_reason="stop", load_duration=500_000_000)
        self.chats = []

    def reply(self, request, timeout):
        action = request.full_url.split("/")[-1]
        if action == "chat":
            self.chats.append((json.loads(request.data), timeout))
            self.resident = self.loaded
            if isinstance(self.completion, Exception):
                raise self.completion
            result = self.completion
        else:
            result = {"ps": {"models": self.resident}, "tags": {"models": self.installed},
                      "show": self.metadata, "version": {"version": "fixture"}}[action]
        return io.BytesIO(json.dumps(result).encode())

    def tearDown(self):
        self.assertEqual((self.runtime.active, self.runtime.queued), (0, 0))
        self.assertIsNone(managed_inventory.get())
        self.assertIsNone(managed_settings.get())

    def probe(self):
        return warmup(self.runtime, self.tag, self.digest, enabled=True)

    def test_disabled_does_not_heat_cold_trial(self):
        self.assertEqual(warmup(self.runtime, self.tag, self.digest)["state"], "installed")
        self.resident = self.loaded
        self.assertEqual(warmup(self.runtime, self.tag, self.digest)["state"], "resident")
        self.assertFalse(self.chats)

    def test_load_and_reuse(self):
        os.environ.update(GATEWAY_WARMUP_TIMEOUT="42", GATEWAY_WARMUP_KEEP_ALIVE="2m")
        result = self.probe()
        self.assertEqual(result["state"], "ready")
        self.assertEqual(result["load_seconds"], .5)
        self.assertTrue(result["loaded"])
        self.assertFalse(self.probe()["loaded"])
        (body, timeout), = self.chats
        self.assertLessEqual(timeout, 42)
        self.assertFalse(body["think"])
        self.assertFalse(body["stream"])
        self.assertEqual(body["keep_alive"], "2m")
        self.assertEqual(body["options"]["num_ctx"], 4096)
        self.assertLessEqual(body["options"]["num_predict"], 32)

    def test_non_thinking_and_small_output_limit(self):
        self.metadata["capabilities"] = ["completion"]
        self.runtime.settings["APP_GENERATION_MAX"] = 5
        self.probe()
        self.assertNotIn("think", self.chats[0][0])
        self.assertEqual(self.chats[0][0]["options"]["num_predict"], 5)

    def test_missing_changed_or_remote_pin_blocks_dispatch(self):
        for rows in ([], [self.pin, self.pin], [dict(self.pin, digest="b"*64)]):
            self.installed = rows
            with self.assertRaises(WarmupError):
                self.probe()
        self.installed = [self.pin]
        self.metadata["remote_host"] = "fixture"
        with self.assertRaises(WarmupError):
            self.probe()
        self.assertFalse(self.chats)

    def test_stale_inventory_blocks_dispatch(self):
        def race():
            self.runtime._inventory_revision += 1
            return []
        with patch.object(self.runtime.adapter(), "resident", side_effect=race):
            with self.assertRaises(WarmupError):
                self.probe()
        self.assertFalse(self.chats)

    def test_stale_resident_and_alias_do_not_count_as_cold(self):
        for row in (dict(self.pin, digest="b"*64), dict(self.pin, name="alias:7b")):
            self.resident = [dict(row, context_length=4096)]
            with self.assertRaises(WarmupError):
                self.probe()
        self.resident = [dict(self.pin, context_length=2048)]
        with self.assertRaises(WarmupError):
            warmup(self.runtime, self.tag, self.digest)
        self.assertFalse(self.chats)

    def test_time_budget_consumed_before_dispatch(self):
        with patch("ollama_ngrok.warmup.monotonic", side_effect=[0, 302, 303]):
            with self.assertRaisesRegex(WarmupError, "timeout"):
                self.probe()
        self.assertFalse(self.chats)

    def test_configuration_and_native_limit_rejected_before_dispatch(self):
        for key, value in [("GATEWAY_WARMUP_TIMEOUT", "0"), ("GATEWAY_WARMUP_KEEP_ALIVE", "-1")]:
            with patch.dict(os.environ, {key: value}), self.assertRaises(WarmupError):
                self.probe()
        self.metadata["context_length"] = 2048
        with self.assertRaises(WarmupError):
            self.probe()
        self.assertFalse(self.chats)

    def test_missing_or_wrong_residency_fails(self):
        for rows in ([], [self.pin], [dict(self.pin, context_length=2048)],
                     [dict(self.pin, context_length=4096, digest="b"*64)]):
            self.resident, self.loaded = [], rows
            with self.assertRaises(WarmupError):
                self.probe()

    def test_timeout_sanitized_and_no_implicit_retry(self):
        self.completion = TimeoutError("private test marker")
        with self.assertRaisesRegex(WarmupError, "timeout") as caught:
            self.probe()
        self.assertNotIn("private", str(caught.exception))
        self.runtime.stop.assert_called_once()
        self.assertEqual(len(self.chats), 1)

    def test_wrong_completion_identity(self):
        self.completion["model"] = "another:7b"
        with self.assertRaises(WarmupError):
            self.probe()
