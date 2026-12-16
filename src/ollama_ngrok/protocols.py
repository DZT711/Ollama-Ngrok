"""Validate envelopes while forwarding the original bytes."""
import json

CHAT = "/v1/chat/completions"
GET = {"/api/version", "/api/tags", "/v1/models", "/health", "/ready", "/capabilities"}
FIELDS = {
    "/api/show": "model verbose",
    "/api/chat": "model messages tools stream format options think logprobs top_logprobs",
    "/api/generate": "model prompt suffix images format system stream raw options think logprobs top_logprobs",
    CHAT: ("model messages stream stream_options tools tool_choice response_format temperature "
           "top_p max_tokens max_completion_tokens stop seed frequency_penalty presence_penalty "
           "reasoning_effort logprobs top_logprobs parallel_tool_calls"),
}
OPTIONS = set("num_ctx num_predict temperature seed stop top_k top_p min_p repeat_last_n repeat_penalty presence_penalty frequency_penalty".split())


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def invalid(_):
    raise ValueError


def decode(raw):
    result = json.loads(raw.decode("utf8"), object_pairs_hook=unique, parse_constant=invalid)
    if not isinstance(result, dict):
        raise ValueError
    return result


def validate(path, raw, allowed):
    body = decode(raw)
    if body.keys() - set(FIELDS[path].split()) or type(body.get("stream", False)) is not bool:
        raise ValueError
    if body.get("model") not in allowed:
        raise PermissionError
    if path == "/api/generate":
        if not isinstance(body.get("prompt"), str) or not body["prompt"].strip():
            raise ValueError
    elif path != "/api/show":
        messages = body.get("messages")
        if not isinstance(messages, list) or not messages or any(
                not isinstance(m, dict) or not m.get("role") for m in messages):
            raise ValueError
    options = body.get("options", {})
    if not isinstance(options, dict) or options.keys() - OPTIONS:
        raise ValueError
    if any(type(body[k]) is not int or body[k] <= 0 for k in ("max_tokens", "max_completion_tokens") if k in body):
        raise ValueError
    if "num_ctx" in options and (type(options["num_ctx"]) is not int or options["num_ctx"] <= 0):
        raise ValueError
    if "tools" in body and not isinstance(body["tools"], list):
        raise ValueError
    return body


async def frames(response, sse):
    """One bounded line at a time. Never decode partial UTF-8 or tool fragments."""
    tail = b""
    finished = False
    async for chunk in response.aiter_bytes():
        lines = (tail + chunk).split(b"\n")
        tail = lines.pop()
        if len(tail) > 8 << 20:
            raise ValueError
        for line in lines:
            data = line.strip()
            if not data or (sse and data.startswith(b":")):
                yield line + b"\n", False
                continue
            if sse:
                if not data.startswith(b"data:"):
                    raise ValueError
                data = data[5:].strip()
                if data == b"[DONE]":
                    if not finished:
                        raise ValueError
                    yield line + b"\n\n", True
                    return
            event = decode(data)
            if "error" in event:
                raise ValueError
            if sse:
                finished |= any(c.get("finish_reason") is not None for c in event["choices"])
            elif event.get("done") is True:
                yield line + b"\n", True
                return
            yield line + b"\n", False
    raise ValueError("Incomplete stream")
