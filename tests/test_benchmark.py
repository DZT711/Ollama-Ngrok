"""Scripted native transport exercises real leases and managed turns, never live scoring."""

import io
import json
import unittest
from unittest.mock import patch

from ollama_ngrok.benchmark import run
from ollama_ngrok.lifecycle import Runtime

TAG = "fixture:local"


def call(name, **args):
    return dict(function=dict(name=name, arguments=args))


def reply(text="", *calls, **extra):
    return (
        dict(
            model=TAG,
            done=True,
            prompt_eval_count=12,
            eval_count=4,
            prompt_eval_duration=500000000,
            eval_duration=100000000,
            message=dict(role="assistant", content=text, tool_calls=list(calls)),
        )
        | extra
    )


class Benchmark(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime()
        self.runtime.generation = lambda: "one"
        self.runtime.require_owner = lambda: None
        self.backend = self.runtime.adapter()
        self.row = dict(
            digest="d",
            template_hash="t",
            metadata={},
            reported=["tools"],
            native_context=4096,
            tested_context=None,
        )
        self.backend.inspect = lambda *a, **k: self.row.copy()
        self.backend.models = lambda: [dict(name=TAG, digest=self.row["digest"])]
        self.outputs, self.requests = [], []

        def transport(request, timeout):
            self.requests.append(json.loads(request.data))
            result = self.outputs.pop(0)
            if callable(result):
                result = result()
            frames = result if isinstance(result, list) else [result]
            return io.BytesIO(b"".join(json.dumps(frame).encode() + b"\n" for frame in frames))

        self.enterContext(patch("ollama_ngrok.backend.urlopen", transport))
        snapshot = dict(ram=dict(total=100, available=90), container={}, gpu=[])
        for mod in ["agent", "benchmark"]:
            self.enterContext(patch(f"ollama_ngrok.{mod}.hardware", return_value=snapshot))

    def tearDown(self):
        self.assertEqual((self.runtime.active, self.runtime.queued), (0, 0))

    def probe(self, case, *responses):
        self.outputs = list(responses)
        return next(run(self.runtime, TAG, digest="d", cases=[case]))[1:]

    def test_identity_and_context_gates_precede_dispatch(self):
        for kwargs in [{"digest": "other"}, {"context": 8192}]:
            with self.assertRaises((RuntimeError, ValueError)):
                list(run(self.runtime, TAG, **kwargs))
        self.row["metadata"]["remote_model"] = "online"
        with self.assertRaises(PermissionError):
            self.probe("T02")
        self.assertFalse(self.requests)

    def test_stream_parity_and_timing(self):
        chunks = [reply("PI", done=False), reply("NG")]
        status, m = self.probe("T04", reply("PING"), chunks)
        self.assertEqual(status, "PASS")
        self.assertGreaterEqual(m["ttft"], 0)
        self.assertEqual((m["prompt_tokens"], m["generation_seconds"]), (24, 0.2))
        self.assertEqual(self.probe("T04", reply("PING"), [reply("PONG")])[0], "FAIL")

    def test_schema_wrong_type_duplicates_and_missing_arguments(self):
        for text in ['{"answer":true}', '{"answer":42,"answer":42}', '{"answer":42,"extra":1}']:
            self.assertEqual(self.probe("T07", reply(text))[0], "FAIL")
        self.assertEqual(self.probe("T07", reply('{"answer":42}'))[0], "PASS")
        for args in [dict(a="6", op="*", b=7), dict(a=6, op="*"), dict(a=True, op="*", b=7)]:
            status, m = self.probe(
                "T08", reply("", call("calculator", **args)), reply("NO"), reply("NO"), reply("NO")
            )
            self.assertEqual((status, m["arguments"]), ("FAIL", 0))

    def test_parallel_and_dependent(self):
        calls = [call("lookup", key=k) for k in ("alpha", "beta")]
        self.assertEqual(self.probe("T10", reply("", *calls))[0], "PASS")
        self.assertEqual(self.probe("T10", reply("", *reversed(calls)))[0], "FAIL")
        status, m = self.probe(
            "T09", reply("", *calls), reply("", call("calculator", a=42, op="+", b=7)), reply("49")
        )
        self.assertEqual((status, m["output_tokens"]), ("PASS", 12))
        self.assertEqual(self.probe("T09", reply("49"))[0], "FAIL")
        self.assertEqual(self.probe("T22", reply("", calls[0]), reply("", calls[0]))[0], "FAIL")

    def test_partial_cancel_not_full_qualification(self):
        status, m = self.probe("T20", reply("READY"))
        self.assertEqual((status, m["recovery"]), ("WARNING", 1))
        self.assertEqual(len(self.requests), 1)

    def test_unobserved_and_unsupported(self):
        self.assertEqual(self.probe("T21")[0], "UNTESTED")
        self.row["reported"] = []
        self.assertEqual(self.probe("T10")[0], "UNSUPPORTED")
        self.assertFalse(self.requests)

    def test_report_fingerprint_and_no_live_promotion(self):
        from ollama_ngrok.evaluation import measure

        self.row.update(
            digest="a" * 64, version="1", quantization="Q4", template_hash="b" * 64, key="c" * 64
        )
        self.outputs = [reply("hi") for _ in range(3)]
        report = measure(self.runtime, TAG, trials=3, cases=["T03"])
        data = json.loads(report.export())
        self.assertEqual(data["summary"]["model/T03/fixture"]["success_rate"], 1)
        self.assertIn("T03", data["missing"]["basic"])

        def drift():
            self.row["template_hash"] = "e" * 64
            return reply("hi")

        self.outputs = [drift]
        with self.assertRaises(RuntimeError):
            measure(self.runtime, TAG, cases=["T03"])

    def test_measured_recall_calibration(self):
        self.backend.resident = lambda: [dict(name=TAG, digest="d", context_length=4096)]
        state, metrics = self.probe(
            "T14", reply("oak elm fir"), reply("oak elm fir", prompt_eval_count=1200)
        )
        self.assertEqual(state, "PASS")
        self.assertEqual(metrics["allocated_context"], 4096)
        self.assertEqual(metrics["effective_context"], 1200)
        self.assertGreater(metrics["estimated_tokens"], 0)
        self.assertEqual(self.probe("T13", reply("oak fir"))[0], "FAIL")

    def test_fake_owner_cannot_request_live_evidence(self):
        from ollama_ngrok.evaluation import measure

        with self.assertRaises(RuntimeError):
            measure(self.runtime, TAG, cases=["T01"], source="live")
        self.assertFalse(self.requests)

    def test_correction_and_actual_repeat_guard(self):
        status, m = self.probe("T11", reply("", call("calculator", a=6, op="*", b=7)))
        self.assertEqual((status, m["tool_executions"]), ("PASS", 1))

        def lookup():
            return reply("", call("lookup", key="alpha"))

        status, m = self.probe("T22", lookup(), reply("42"), lookup(), lookup())
        self.assertEqual((status, m["tool_executions"], m["repeat_blocked"]), ("PASS", 2, 1))
        self.assertEqual(self.probe("T22", lookup(), reply("42"), reply("No"))[0], "WARNING")
