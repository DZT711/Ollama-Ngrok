"""Synthetic evidence only. No model, agent, network or client is qualified here."""

import json
import unittest

import httpx

from ollama_ngrok.qualification import gateway, client_checks

BASE = "http://127.0.0.1:8888"
ROUTER = "http://127.0.0.1:20128"
TAG = "local:test"
DIGEST = "a" * 64
ALIAS = "local-code"


class Bytes(httpx.AsyncByteStream):
    def __init__(self, parts):
        self.parts = parts

    async def __aiter__(self):
        for part in self.parts:
            for b in part:
                yield bytes([b])


class Probes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.generation = 1
        self.model = TAG
        self.drift = False
        self.tool_id = "two"
        self.args = "2}"
        self.truncate = False
        self.default = None
        self.forwarded = []
        self.client = httpx.AsyncClient(
            base_url=BASE,
            trust_env=False,
            headers={"Authorization": "test"},
            transport=httpx.MockTransport(self.respond),
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_export(self):
        from ollama_ngrok.evaluation import Profile, Report

        report = Report(
            Profile(TAG, DIGEST, "1", "Q4", "b" * 64, "cpu", "1", 8192, 4096, 8192, 256, "f")
        )
        await report.record_gateway(self.client, context=4096, generation=256)
        self.assertIn("gateway", report.missing("agent"))
        self.assertEqual(
            json.loads(report.export())["summary"]["gateway/gateway/fixture"]["successes"], 1
        )

    async def test_wrong_owner_does_not_dispatch(self):
        from ollama_ngrok.evaluation import Profile, Report

        for version, gen in [("1", "old"), ("old", "1")]:
            report = Report(
                Profile(TAG, DIGEST, version, "Q4", "b" * 64, "cpu", gen, 8192, 4096, 8192, 256, "f")
            )
            await report.record_gateway(self.client, context=4096, generation=256)
            self.assertEqual(
                json.loads(report.export())["summary"]["gateway/gateway/fixture"]["successes"], 0
            )
            self.assertFalse(self.forwarded)

    def respond(self, request):
        if not request.headers.get("authorization"):
            return httpx.Response(401, json={"error": "denied"})
        if request.url.path == "/ready":
            if self.drift and self.forwarded:
                self.generation += 1
            return httpx.Response(
                200,
                json=dict(
                    generation=str(self.generation), version="1", instance="i", models={TAG: DIGEST}
                ),
            )
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": TAG, "digest": DIGEST}]})
        body = json.loads(request.content)
        oai = request.url.path == "/v1/chat/completions"
        if oai and (
            not body.get("messages")
            or "max_completion_tokens" in body
            or not 0 < (body.get("max_tokens", self.default) or 0) <= 256
        ):
            return httpx.Response(400, json={"error": "request failed"})
        self.forwarded.append(body)
        msg = {"role": "assistant", "content": "COBALT"}
        usage = {"prompt_tokens": 5, "completion_tokens": 3}
        if not oai:
            data = dict(
                model=self.model,
                message=msg,
                done=True,
                done_reason="stop",
                prompt_eval_count=5,
                eval_count=3,
            )
            if not body["stream"]:
                return httpx.Response(200, json=data)
            return httpx.Response(
                200,
                stream=Bytes([json.dumps(data).encode() + b"\n"]),
                headers={"content-type": "application/x-ndjson"},
            )
        if not body["stream"]:
            return httpx.Response(
                200, json=dict(model=TAG, usage=usage, choices=[dict(message=msg, finish_reason="stop")])
            )
        choices = [dict(delta=msg, finish_reason="stop")]
        if "tools" in body:
            first = [
                dict(index=i, id=id_, type="function", function=dict(name="lookup", arguments='{"key":'))
                for i, id_ in enumerate(["one", self.tool_id])
            ]
            last = [
                dict(index=1, function=dict(arguments=self.args)),
                dict(index=0, function=dict(arguments="1}")),
            ]
            choices = [
                dict(delta={"tool_calls": first}),
                dict(delta={"tool_calls": last}, finish_reason="tool_calls"),
            ]
        events = [dict(model=TAG, choices=[choice]) for choice in choices] + [
            dict(usage=usage, choices=[])
        ]
        parts = [b"data: " + json.dumps(e).encode() + b"\r\n\r\n" for e in events]
        if not self.truncate:
            parts.append(b"data: [DONE]\n\n")
        return httpx.Response(200, stream=Bytes(parts), headers={"content-type": "text/event-stream"})

    async def probe(self):
        return {
            key: (state, metrics)
            async for key, state, metrics in gateway(
                self.client, TAG, DIGEST, context=4096, generation=256, default_generation=self.default
            )
        }

    async def test_gateway_replacement_same_generation(self):
        states = [
            s
            async for _, s, _ in gateway(
                self.client,
                TAG,
                DIGEST,
                context=4096,
                generation=256,
                expected_owner=("1", "1"),
                expected_instance="retired",
            )
        ]
        self.assertEqual(states, ["FAIL"])
        self.assertFalse(self.forwarded)

    async def test_protocols_and_limits(self):
        for self.default in (None, 32, -1):
            result = await self.probe()
            self.assertEqual(set(result), {"T01", "T03", "T04", "T10", "T21"})
            self.assertTrue(all(s == "PASS" for s, _ in result.values()), result)
            self.assertIn("ttft", result["T04"][1])
            self.assertEqual(result["T10"][1]["arguments"], 1)

    async def test_incomplete_wrong_model_or_drift_stops(self):
        for attr, bad in (("truncate", True), ("model", "other"), ("drift", True)):
            self.forwarded.clear()
            original = getattr(self, attr)
            setattr(self, attr, bad)
            result = await self.probe()
            self.assertTrue(any(s == "FAIL" for s, _ in result.values()))
            self.assertNotIn("T10", result)
            setattr(self, attr, original)

    async def test_duplicate_id_and_invalid_arguments(self):
        for self.tool_id, self.args in (
            ("one", "2}"),
            ("two", "true}"),
            ("two", "2"),
            ("two", '2,"key":2}'),
        ):
            self.assertEqual((await self.probe())["T10"][0], "FAIL")

    async def test_no_nonlocal_or_proxy_requests(self):
        for base, trust in (("http://example.invalid", False), (BASE, True), (BASE + "/v1", False)):
            async with httpx.AsyncClient(
                base_url=base, trust_env=trust, transport=httpx.MockTransport(self.respond)
            ) as client:
                with self.assertRaises(ValueError):
                    await anext(gateway(client, TAG, DIGEST, context=4096, generation=256))
        self.assertFalse(self.forwarded)


class Observations(unittest.TestCase):
    def setUp(self):
        self.route = dict(
            gateway=BASE,
            router=ROUTER,
            provider="selected",
            alias=ALIAS,
            tag=TAG,
            digest_before=DIGEST,
            digest_after=DIGEST,
            generation_before="g",
            generation_after="g",
            router_version="1",
            kilo_version="2",
            discovery=[ALIAS],
            authenticated=True,
            separate_credentials=True,
            fallback=False,
            compression=False,
            code_export=False,
            paid=False,
            model=ALIAS,
            small_model=ALIAS,
            memory_model=ALIAS,
            subagent_model=ALIAS,
            compaction_model=ALIAS,
        )
        self.samples = [
            dict(
                client=body,
                upstream={**body, "model": TAG},
                status=expected,
                upstream_status=expected,
                provider="selected",
            )
            for body, expected in (
                (dict(model=ALIAS, stream=True, max_tokens=64), 200),
                (dict(model=ALIAS, stream=False), 400),
                (dict(model=ALIAS, stream=False, max_completion_tokens=64), 400),
            )
        ]
        self.data = dict(
            protocol=dict(
                stream_complete=True,
                nonstream_complete=True,
                finish_match=True,
                usage_match=True,
                reasoning="preserved",
                tools=[dict(name="lookup", key=i, id=str(i), reconstructed=True) for i in (1, 2)],
            ),
            route=self.route,
            samples=self.samples,
            missing_alias_status=404,
            cancellation={
                phase: dict(
                    disconnected=True,
                    leases=0,
                    recovered=True,
                    seconds=0.25,
                    upstream_closed=True,
                    followup_passed=True,
                    completion="terminated",
                )
                for phase in ("queued", "generating", "tool")
            },
        )

    def check(self):
        return {
            key: state
            for key, state, _ in client_checks(
                self.data,
                tag=TAG,
                digest=DIGEST,
                alias=ALIAS,
                provider="selected",
                gateway_url=BASE,
                router_url=ROUTER,
            )
        }

    def test_effective_routes_and_budget_transparency(self):
        self.assertEqual(
            self.check(), dict(T01="PASS", T20="PASS", T21="PASS", T04="PASS", T10="PASS", T16="PASS")
        )
        for field in (
            "fallback",
            "compression",
            "paid",
            "code_export",
            "small_model",
            "memory_model",
            "subagent_model",
            "compaction_model",
            "digest_after",
            "generation_after",
        ):
            original = self.route[field]
            self.route[field] = True
            self.assertEqual(self.check()["T01"], "FAIL")
            self.route[field] = original
        self.samples[0]["upstream"]["max_tokens"] = 65
        self.assertEqual(self.check()["T21"], "FAIL")
        self.data["cancellation"]["tool"]["leases"] = 1
        self.assertEqual(self.check()["T20"], "FAIL")

    def test_absent_evidence(self):
        self.data = {}
        self.assertEqual(set(self.check().values()), {"UNTESTED"})

    def test_pinned_client_evidence(self):
        from ollama_ngrok.evaluation import Profile, Report

        p = Profile(
            TAG,
            DIGEST,
            "1",
            "Q4",
            "b" * 64,
            "cpu",
            "g",
            4096,
            4096,
            4096,
            256,
            "f",
            client="2",
            router="1",
        )
        settings = dict(alias=ALIAS, provider="selected", gateway_url=BASE, router_url=ROUTER)
        report = Report(p)
        report.check_clients(self.data, **settings)
        self.assertEqual(json.loads(report.export())["summary"]["router/alias/fixture"]["successes"], 1)
        self.data["protocol"]["tools"][0]["id"] = "2"
        self.assertEqual(self.check()["T10"], "FAIL")
        self.route["router_version"] = "other"
        with self.assertRaises(ValueError):
            report.check_clients(self.data, **settings)

    def test_no_recovery_credit_for_unknown_completion_or_changed_field_type(self):
        self.samples[0]["upstream"]["max_tokens"] = 64.0
        self.assertEqual(self.check()["T21"], "FAIL")
        for key, value in [
            ("completion", "unknown"),
            ("upstream_closed", False),
            ("followup_passed", False),
        ]:
            row = self.data["cancellation"]["generating"]
            old, row[key] = row[key], value
            self.assertEqual(self.check()["T20"], "FAIL")
            row[key] = old
