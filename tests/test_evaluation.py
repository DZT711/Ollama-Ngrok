import json
import unittest
from dataclasses import replace
from ollama_ngrok.evaluation import (
    Profile,
    Report,
    budget,
    windows,
    retention_prompt,
    calibration,
    MATRIX,
    BASIC,
    measure,
)


def profile(**kw):
    return replace(
        Profile("m:v", "a" * 64, "1", "Q4", "b" * 64, "cpu", "gen", 131072, 4096, 16384, 256, "c" * 64),
        **kw
    )


class Evidence(unittest.TestCase):
    def test_no_promotion(self):
        for source in ("fixture", "metadata"):
            r = Report(profile())
            for key in MATRIX:
                r.add("model", key, "PASS", {}, source=source)
            self.assertTrue(r.missing("basic"))
            self.assertTrue(r.missing("agent"))

    def test_scope_and_repetitions(self):
        r = Report(profile(client="k", router="r", gateway="g"))
        for trial in range(1, 4):
            for key in BASIC:
                r.add(
                    {"T21": "gateway", "T20": "router", "T23": "managed"}.get(key, "model"),
                    key,
                    "PASS",
                    {},
                    source="live",
                    trial=trial,
                )
        self.assertEqual(set(r.missing("basic")), BASIC)
        self.assertTrue(r.missing("agent"))
        r.add("model", "T01", "FAIL", {}, source="live", trial=4, failure="infrastructure")
        self.assertIn("T01", r.missing("basic"))
        with self.assertRaises(ValueError):
            r.add("model", "T01", "PASS", {}, source="live", trial=4)

    def test_unknown_provenance_and_hidden_content(self):
        for metrics in (
            {"prompt": "secret"},
            {"duration": float("inf")},
            {"arguments": 2},
            {"ttft": -1},
            {"prompt_tokens": True},
        ):
            with self.assertRaises(ValueError):
                Report(profile()).add("model", "T01", "PASS", metrics)
        with self.assertRaises(ValueError):
            Report(profile(digest="latest"))
        self.assertIn("T01", Report(profile(template=None)).missing("basic"))

    def test_trial_statistics(self):
        r = Report(profile())
        for i in range(1, 21):
            r.add(
                "model",
                "T08",
                "FAIL" if i == 1 else "PASS",
                dict(
                    duration=i,
                    prompt_tokens=20,
                    output_tokens=10,
                    generation_seconds=2,
                    selection=1,
                    arguments=int(i != 1),
                ),
                trial=i,
            )
        result = json.loads(r.export())["summary"]["model/T08/fixture"]
        self.assertEqual(result["duration"]["p95"], 19)
        self.assertEqual(result["generation_tps"]["median"], 5)
        self.assertEqual(result["first_pass"], False)
        self.assertEqual(result["success_rate"], 0.95)
        self.assertAlmostEqual(result["tokens_per_success"], 600 / 19)

    def test_context(self):
        p = profile()
        self.assertEqual(windows(p), [4096])
        self.assertEqual(windows(p, validated=32768), [4096, 8192, 16384])
        self.assertEqual(len(windows(profile(ceiling=131072), validated=131072)), 6)
        for n in windows(profile(ceiling=131072), validated=131072):
            text, keys = retention_prompt(n, 1024, seed=1)
            self.assertTrue(all(text.count(k) == 1 for k in keys))
            self.assertLessEqual(len(text.encode()), n - 1024)
            self.assertEqual(sorted(text.index(k) for k in keys), [text.index(k) for k in keys])
        usage = budget(
            {
                "tools": "α",
                "system": "a",
                "history": "abc",
                "attachments": "f",
                "results": "q",
                "template": "b",
            },
            generation=256,
            reasoning=64,
        )
        self.assertEqual(usage["total"], 329)
        self.assertEqual(budget({"template": "abc"}, tokenizer=list)["input"], 3)
        self.assertEqual(calibration([(10, 15), (10, 11)])["max_ratio"], 1.5)

    def test_mixed_layer_gates(self):
        r = Report(profile())
        for layer in ("gateway", "router", "verifier"):
            for case in BASIC:
                for i in range(1, 4):
                    r.add(layer, case, "PASS", {}, source="live", trial=i)
        self.assertIn("T23", r.missing("basic"))
        self.assertIn("T03", r.missing("basic"))

    def test_coding_and_route_requirements(self):
        r = Report(profile(client="k", router="r", gateway="g", fixture="f"))
        for trial in range(1, 4):
            r._record_route(
                [
                    ("T01", "PASS", {}),
                    ("T20", "PASS", {"cancellation_recovery": 2}),
                    ("T21", "PASS", {}),
                ],
                trial=trial,
                source="fixture",
            )
        self.assertIn("alias", r.missing("agent"))
        self.assertIn("coding", r.missing("agent"))

    def test_verifier_cannot_attest_interruption(self):
        r = Report(profile(client="k", router="r", gateway="g", fixture="f"))
        artifacts = {
            task: dict(task=task, suite="ledger-v1", status="PASS", baseline="a" * 64)
            for task in ("repair", "refactor", "handoff")
        }
        r.record_coding(artifacts, dict(kilo=True), pins={k: "a" * 64 for k in artifacts})
        data = json.loads(r.export())
        self.assertEqual(data["summary"]["verifier/coding/fixture"]["successes"], 1)
        self.assertEqual(data["summary"]["harness/kilo/fixture"]["successes"], 0)

    def test_reject_unrelated_artifact(self):
        r = Report(profile())
        artifacts = {
            task: dict(task=task, suite="ledger-v1", status="PASS", baseline="a" * 64)
            for task in ("repair", "refactor", "handoff")
        }
        r.record_coding(artifacts, {}, pins={k: "b" * 64 for k in artifacts})
        self.assertEqual(json.loads(r.export())["summary"]["verifier/coding/fixture"]["successes"], 0)

    def test_declared_live_passes_do_not_clear_agent(self):
        from ollama_ngrok.evaluation import REQUIRED

        r = Report(profile(client="k", router="r", gateway="g", fixture="ledger-v1"))
        for case in REQUIRED["agent"]:
            layer = dict(
                coding="verifier",
                generation="harness",
                comprehension="harness",
                alias="router",
                kilo="harness",
                gateway="gateway",
                T21="gateway",
                T20="router",
                T23="managed",
                T22="managed",
                T09="managed",
                T12="managed",
            ).get(case, "model")
            for trial in range(1, 4):
                r.add(layer, case, "PASS", {}, source="live", trial=trial)
        self.assertEqual(len(r._rows), 72)
        self.assertEqual(set(r.missing("agent")), REQUIRED["agent"])
        self.assertTrue(all(row["origin"] == "declared" for row in json.loads(r.export())["results"]))

    def test_nonconsecutive_trials_are_not_consistent(self):
        r = Report(profile())
        for trial in (1, 2, 4):
            r.add("model", "T03", "PASS", {}, trial=trial)
        self.assertFalse(json.loads(r.export())["summary"]["model/T03/fixture"]["consistent_pass"])

    def test_trial_binding_and_stale_owner(self):
        # Internal bookkeeping simulation only. No external evidence is recorded.
        from unittest.mock import Mock

        r = Report(profile())
        with self.assertRaises(AttributeError):
            r.profile = profile(start=8192)
        self.assertNotEqual(r.binding(1), r.binding(2))
        self.assertNotEqual(r.binding(1), Report(profile()).binding(1))
        owner = Mock(settings={}, env={})
        owner.generation.return_value = "gen"
        owner.inventory_revision.return_value = 1
        r._owner = (owner, 1, {}, (None,) * 3)
        for trial in (1, 2, 3):
            r._store(
                "model", "T01", "PASS", {"duration": 0.1}, source="live", trial=trial, origin="observed"
            )
        self.assertNotIn("T01", r.missing("basic"))
        e = dict(binding=r.binding(1), operator_attested=True, capture_id="abcdefgh")
        r._capture(1, e)
        for bad in (
            e,
            dict(e, capture_id="12345678", operator_attested=False),
            dict(e, capture_id="12345678", binding=r.binding(2)),
            dict(e, capture_id="12345678", binding=Report(profile()).binding(1)),
        ):
            with self.assertRaises(ValueError):
                r._capture(1, bad)
        owner.inventory_revision.return_value = 2
        self.assertIn("T01", r.missing("basic"))
        with self.assertRaises(ValueError):
            r._require_trial(1)

    def test_code_generation_independent_of_runtime_generation(self):
        r = Report(profile())
        trace = dict.fromkeys(
            "clean_runner protected git_scope local_only test_added diagnosed interrupted resumed independent_rerun kilo comprehension generation".split(),
            True,
        )
        trace.update(runtime_generation="gen", test_exits=[1, 1, 0])
        a = {
            k: dict(suite="ledger-v1", task=k, status="PASS", baseline="a" * 64)
            for k in ("repair", "refactor", "handoff")
        }
        r.record_coding(a, trace, pins={k: "a" * 64 for k in a})
        self.assertEqual(json.loads(r.export())["summary"]["harness/generation/fixture"]["successes"], 1)
        self.assertIn("generation", r.missing("agent"))
