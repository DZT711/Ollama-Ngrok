"""Local synthetic-prompt probes and pure observations. Never execute returned tools.

PASS here describes an assertion only. The caller must separately establish
provenance, actual Kilo execution and independent coding fixture success.
"""

import asyncio
import json
import math
import re
from time import monotonic

from .protocols import CHAT, bounded_read, decode, frames

_NATIVE = "/api/chat"
_LIMIT = 1 << 20
_LOOKUP = dict(
    type="function",
    function=dict(
        name="lookup",
        description="Look up one integer key.",
        parameters=dict(
            type="object",
            properties={"key": {"type": "integer"}},
            required=["key"],
            additionalProperties=False,
        ),
    ),
)


def _require(ok):
    if not ok:
        raise ValueError("Probe contract mismatch")


def _local(url):
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})/?", url)
    return match and int(match[1]) <= 65535


async def _json(client, path, body=None, expected=200, auth=True):
    kwargs = {} if body is None else {"json": body}
    if not auth:
        kwargs.update(headers={"Authorization": ""}, auth=None)
    async with client.stream("GET" if body is None else "POST", path, **kwargs) as response:
        _require(response.status_code == expected)
        obj = decode(await bounded_read(response, _LIMIT))
        _require(("error" in obj) == (expected >= 400))
        return obj


async def _pin(client, tag, digest):
    ready = await _json(client, "/ready")
    _require(ready["models"][tag] == digest)
    identity = (ready["instance"], ready["generation"], ready["version"])
    _require(all(isinstance(v, str) and v for v in identity))
    return identity


def _usage(data, oai):
    counts = (
        (data["usage"]["prompt_tokens"], data["usage"]["completion_tokens"])
        if oai
        else (data["prompt_eval_count"], data["eval_count"])
    )
    _require(all(type(value) is int and value > 0 for value in counts))
    return counts


async def _stream(client, path, body, tool):
    oai = path == CHAT
    started = monotonic()
    text, calls = [], {}
    finish = first = counts = None
    size = 0
    async with client.stream("POST", path, json=body) as response:
        _require(response.status_code == 200)
        mime = response.headers["content-type"].split(";")[0]
        _require(mime == ("text/event-stream" if oai else "application/x-ndjson"))
        async for raw, done in frames(response, oai, body["model"], _LIMIT):
            size += len(raw)
            _require(size <= _LIMIT)
            if oai and done:
                break
            payload = (
                next((line[5:] for line in raw.splitlines() if line.startswith(b"data:")), b"")
                if oai
                else raw
            )
            if not payload.strip():
                continue
            event = decode(payload)
            if oai:
                if event.get("usage"):
                    counts = _usage(event, True)
                if not event["choices"]:
                    continue
                (choice,) = event["choices"]
                _require(choice.get("index", 0) == 0)
                msg = choice.get("delta", {})
                finish = choice.get("finish_reason")
            else:
                msg = event.get("message", {})
                if done:
                    finish = event["done_reason"]
                    counts = _usage(event, False)
            if msg.get("content"):
                _require(isinstance(msg["content"], str))
                if first is None:
                    first = monotonic() - started
                text.append(msg["content"])
            for part in msg.get("tool_calls") or []:
                index = part["index"]
                _require(tool and type(index) is int and index in (0, 1))
                call = calls.setdefault(index, {"args": []})
                if part.get("id"):
                    _require(
                        "id" not in call and isinstance(part["id"], str) and part["type"] == "function"
                    )
                    call["id"] = part["id"]
                fn = part.get("function", {})
                if fn.get("name"):
                    _require("name" not in call)
                    call["name"] = fn["name"]
                call["args"].append(fn.get("arguments", ""))
    _require(counts is not None)
    if tool:
        _require(finish == "tool_calls" and len(calls) == 2 and calls[0]["id"] != calls[1]["id"])
        for i, call in calls.items():
            args = decode("".join(call["args"]).encode())
            _require(call["name"] == "lookup" and type(args["key"]) is int and args == {"key": i + 1})
    else:
        _require(finish == "stop" and "".join(text).strip() == "COBALT")
    return counts, first


async def gateway(
    client,
    tag,
    digest,
    *,
    context,
    generation,
    default_generation=None,
    expected_owner=None,
    expected_instance=None
):
    """Yield T01/21/03/04/10 for an authenticated HTTPX loopback client.

    Use a fresh client with trust_env=False, redirects disabled, no proxies
    or custom hooks. Supply effective context, generation ceiling and actual
    num_predict default (None if missing). Stop on failure or identity drift.
    """
    import httpx

    _require(_local(str(client.base_url)) and not client.follow_redirects and not client.trust_env)
    _require(client.headers.get("authorization") and tag and digest)
    _require(all(type(x) is int and x > 0 for x in (generation, context)))
    limit = min(generation, context)
    maximum = min(limit, 128)
    base = dict(
        model=tag, messages=[dict(role="user", content="Reply with exactly COBALT.")], stream=False
    )
    for test in ("T01", "T21", "T03", "T04", "T10"):
        start = monotonic()
        metrics = {}
        try:
            async with asyncio.timeout(300):
                if test == "T01":
                    pin = await _pin(client, tag, digest)
                    _require(expected_owner is None or pin[1:] == expected_owner)
                    _require(expected_instance is None or pin[0] == expected_instance)
                    models = (await _json(client, "/v1/models"))["data"]
                    _require([m["digest"] for m in models if m["id"] == tag] == [digest])
                elif test == "T21":
                    await _json(client, "/ready", expected=401, auth=False)
                    for fields in (
                        {"messages": []},
                        {"max_tokens": limit + 1},
                        {"max_completion_tokens": maximum},
                        {"max_completion_tokens": maximum, "max_tokens": maximum},
                    ):
                        await _json(client, CHAT, {**base, **fields}, expected=400)
                    bounded = type(default_generation) is int and 0 < default_generation <= limit
                    result = await _json(client, CHAT, base, expected=200 if bounded else 400)
                    if bounded:
                        _require(result["model"] == tag and result["choices"])
                else:
                    tool = test == "T10"
                    stream = test != "T03"
                    prompt = output = 0
                    for path in ((CHAT,) if tool else (_NATIVE, CHAT)):
                        body = dict(base, stream=stream)
                        if path == CHAT:
                            body.update(max_tokens=maximum, temperature=0)
                            if stream:
                                body["stream_options"] = {"include_usage": True}
                        else:
                            body["options"] = dict(num_predict=maximum, temperature=0)
                        if tool:
                            body.update(
                                tools=[_LOOKUP],
                                messages=[
                                    dict(
                                        role="user",
                                        content="Call lookup twice, first with key 1 and then key 2, in one reply.",
                                    )
                                ],
                            )
                        if stream:
                            (p, n), first = await _stream(client, path, body, tool)
                            if first is not None:
                                metrics.setdefault("ttft", first)
                        else:
                            result = await _json(client, path, body)
                            _require(result["model"] == tag)
                            if path == CHAT:
                                (choice,) = result["choices"]
                                _require(choice["finish_reason"] == "stop")
                                msg = choice["message"]
                            else:
                                _require(result["done"] is True and result["done_reason"] == "stop")
                                msg = result["message"]
                            _require(not msg.get("tool_calls") and msg["content"].strip() == "COBALT")
                            p, n = _usage(result, path == CHAT)
                        _require(n <= maximum)
                        prompt += p
                        output += n
                    metrics.update(prompt_tokens=prompt, output_tokens=output)
                    if tool:
                        metrics.update(selection=1, arguments=1)
                _require(await _pin(client, tag, digest) == pin)
        except (httpx.HTTPError, TimeoutError):
            yield test, "UNTESTED", {"duration": monotonic() - start}
            return
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            yield test, "FAIL", {"duration": monotonic() - start}
            return
        yield test, "PASS", dict(metrics, duration=monotonic() - start)


def _route(r, tag, digest, alias, provider, gateway_url, router_url):
    _require(
        _local(gateway_url) and _local(router_url) and gateway_url.rstrip("/") != router_url.rstrip("/")
    )
    _require(
        all(
            isinstance(x, str) and x.strip()
            for x in (
                tag,
                alias,
                provider,
                digest,
                r["generation_before"],
                r["router_version"],
                r["kilo_version"],
            )
        )
    )
    _require(r["gateway"] == gateway_url and r["router"] == router_url and r["provider"] == provider)
    _require(
        r["tag"] == tag
        and r["alias"] == alias
        and type(r["discovery"]) is list
        and r["discovery"].count(alias) == 1
    )
    _require(
        r["digest_before"] == r["digest_after"] == digest
        and r["generation_before"] == r["generation_after"]
    )
    _require(r["authenticated"] is True and r["separate_credentials"] is True)
    _require(all(r[key] is False for key in ("fallback", "compression", "code_export", "paid")))
    # Supply resolved effective aliases, never implicit/default routes.
    _require(
        all(
            r[key] == alias
            for key in ("model", "small_model", "memory_model", "subagent_model", "compaction_model")
        )
    )


def _hops(samples, alias, tag, provider):
    complete = set()
    for sample in samples:
        client, upstream = sample["client"], sample["upstream"]
        _require(client["model"] == alias and sample["provider"] == provider)
        _require(
            json.dumps({**client, "model": tag}, sort_keys=True, allow_nan=False)
            == json.dumps(upstream, sort_keys=True, allow_nan=False)
            and type(client["stream"]) is bool
        )
        status = sample["status"]
        _require(status == sample["upstream_status"])
        if "max_completion_tokens" in client:
            _require(status == 400)
            complete.add("unsupported")
        elif "max_tokens" in client:
            _require(type(client["max_tokens"]) is int and client["max_tokens"] > 0 and status == 200)
            complete.add("bounded")
        else:
            _require(status in (200, 400))
            complete.add("default")
    _require(complete == {"bounded", "default", "unsupported"})


def client_checks(evidence, *, tag, digest, alias, provider, gateway_url, router_url):
    """Validate operator-observed, sanitized synthetic traces. Never start or configure clients.

    See tests/test_qualification.py for the projected fields. These checks cannot
    attest how observations were obtained. Keep raw messages and keys out.
    """
    for test in ("T01", "T20", "T21", "T04", "T10", "T16"):
        metrics = {}
        try:
            if test == "T01":
                _route(evidence["route"], tag, digest, alias, provider, gateway_url, router_url)
            elif test == "T04":
                for field in ("stream_complete", "nonstream_complete", "finish_match", "usage_match"):
                    _require(evidence["protocol"][field] is True)
            elif test == "T10":
                tools = evidence["protocol"]["tools"]
                _require(len(tools) == 2 and len({call["id"] for call in tools}) == 2)
                for index, call in enumerate(tools):
                    _require(isinstance(call["id"], str) and call["id"] and call["name"] == "lookup")
                    _require(type(call["key"]) is int and call["key"] == index + 1)
                    _require(call["reconstructed"] is True)
            elif test == "T16":
                _require(evidence["protocol"]["reasoning"] in ("preserved", "unsupported_rejected"))
            elif test == "T20":
                elapsed = []
                for phase in ("queued", "generating", "tool"):
                    row = evidence["cancellation"][phase]
                    _require(
                        row["disconnected"] is True
                        and row["recovered"] is True
                        and row["followup_passed"] is True
                        and row["upstream_closed"] is True
                        and row["completion"] in ("not_dispatched", "terminated", "owner_retired")
                        and (phase == "queued" or row["completion"] != "not_dispatched")
                        and type(row["leases"]) is int
                        and row["leases"] == 0
                    )
                    seconds = row["seconds"]
                    _require(type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0)
                    elapsed.append(seconds)
                metrics["cancellation_recovery"] = max(elapsed)
            else:
                _require(evidence["missing_alias_status"] in (400, 403, 404))
                _hops(evidence["samples"], alias, tag, provider)
        except KeyError:
            yield test, "UNTESTED", {}
        except (ValueError, TypeError, AttributeError, OverflowError):
            yield test, "FAIL", {}
        else:
            yield test, "PASS", metrics
