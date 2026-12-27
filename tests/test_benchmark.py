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
        self.backend.resident = lambda: []
        chunks = [reply("PI", done=False), reply("NG",load_duration=200000000)]
        status, m = self.probe("T04", chunks, reply("PING"))
        self.assertEqual(status, "PASS")
        self.assertEqual(m["resident_before"],0)
        self.assertEqual(m["stream_load_seconds"],.2)
        self.assertTrue(self.requests[0]["stream"])
        self.assertGreaterEqual(m["stream_seconds"],m["ttft"])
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

    def echo(self, count, *, omit=False, **extra):
        def answer():
            import re

            facts = re.findall(r"code=([0-9a-f]+)", self.requests[-1]["messages"][0]["content"])
            return reply(" ".join(facts[:2] if omit else facts), prompt_eval_count=count, **extra)

        return answer

    def test_measured_recall_calibration(self):
        self.backend.resident = lambda: [dict(name=TAG, digest="d", context_length=4096)]
        samples = [self.echo(n) for n in (896, 1792, 2688, 3226)]
        state, metrics = self.probe("T14", *samples)
        self.assertEqual(state, "PASS")
        self.assertEqual(metrics["allocated_context"], 4096)
        self.assertEqual(metrics["effective_context"], 3226)
        self.assertEqual(metrics["observed_context"], 3226)
        self.assertEqual(metrics["tested_context"], 3226)
        self.assertGreater(metrics["estimated_tokens"], 0)
        self.assertEqual({r["options"]["num_ctx"] for r in self.requests}, {4096})
        self.assertEqual(self.probe("T13", reply("oak fir"))[0], "FAIL")

    def test_underfilled_stalled_and_missing_usage(self):
        self.backend.resident = lambda: [dict(name=TAG, digest="d", context_length=4096)]
        for counts in [(32, 33), (896, 897), (None,), (896, None), (896, 1792, 2688, 3600)]:
            state, m = self.probe("T14", *(self.echo(n) for n in counts))
            self.assertNotEqual(state, "PASS")
            self.assertLessEqual(m.get("effective_context", 0), 2688)
        self.backend.resident = lambda: []
        self.assertEqual(self.probe("T13", self.echo(896))[0], "WARNING")

    def test_truncation_fixed_answers_and_partial_recall(self):
        self.backend.resident = lambda: [dict(name=TAG, digest="d", context_length=4096)]
        for response in [
            reply("oak elm fir", prompt_eval_count=896),
            self.echo(896, truncated=True),
            self.echo(896, done_reason="length"),
        ]:
            state, m = self.probe("T14", response)
            self.assertEqual(state, "FAIL")
            self.assertNotIn("effective_context", m)
        state, m = self.probe("T14", self.echo(896), self.echo(1792, omit=True))
        self.assertEqual(state, "FAIL")
        self.assertEqual(m["tested_context"], 1792)
        self.assertEqual(m["effective_context"], 896)
        self.assertLess(m["retention"], 1)

    def test_seed_replay_and_trial_independence(self):
        self.backend.resident = lambda: [dict(name=TAG, digest="d", context_length=4096)]
        for seed in (42, 42, 43):
            self.outputs = [self.echo(896)]
            self.assertEqual(next(run(self.runtime, TAG, cases=["T13"], seed=seed))[1], "PASS")
        first, replay, other = self.requests
        self.assertEqual(first, replay)
        self.assertNotEqual(first, other)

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

    def test_repeated_occupancy_export(self):
        from ollama_ngrok.evaluation import measure

        self.row.update(
            digest="a" * 64, version="1", quantization="Q4", template_hash="b" * 64, key="c" * 64
        )
        self.backend.resident = lambda: [dict(name=TAG, digest="a" * 64, context_length=4096)]
        self.outputs = [self.echo(n) for _ in range(3) for n in (896, 1792, 2688, 3226)]
        data = json.loads(measure(self.runtime, TAG, seed=9, trials=3, cases=["T14"]).export())
        self.assertEqual(len({r["messages"][0]["content"] for r in self.requests}), 12)
        self.assertEqual(data["profile"]["seed"], 9)
        self.assertEqual(data["summary"]["model/T14/fixture"]["effective_context"]["maximum"], 3226)
        self.assertIn("T14", data["missing"]["agent"])

    def test_warm_stream_missing_load_and_mismatched_residency(self):
        self.backend.resident=lambda:[dict(name=TAG,digest="d")]
        state,m=self.probe("T04",reply("PING"),reply("PING"))
        self.assertEqual((state,m["resident_before"]),("PASS",1))
        self.assertNotIn("stream_load_seconds",m)
        self.backend.resident=lambda:[dict(name=TAG,digest="old")]
        with self.assertRaises(RuntimeError):
            self.probe("T04")
