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
    if any(type(options[k]) is not int or options[k] <= 0 for k in ("num_ctx", "num_predict") if k in options):
        raise ValueError
    if "tools" in body and not isinstance(body["tools"], list):
        raise ValueError
    return body


async def chunks(response):
    """Process identity-encoded HTTPX stream data without waiting to fill a block."""
    if getattr(response, "headers", {}).get("content-encoding", "identity").lower() != "identity":
        raise ValueError("Unsupported backend encoding")
    size = 64 << 10
    async for data in response.aiter_bytes():
        for start in range(0, len(data), size):
            yield data[start:start + size]


async def bounded_read(response, limit):
    """Check the declared size and independently count received bytes."""
    length = getattr(response, "headers", {}).get("content-length")
    if length is not None and (not length.isdecimal() or int(length) > limit):
        raise ValueError("Invalid backend length")
    body = bytearray()
    async for chunk in chunks(response):
        if len(chunk) > limit - len(body):
            raise ValueError("Backend body too large")
        body.extend(chunk)
    if length is not None and len(body) != int(length):
        raise ValueError("Incomplete backend body")
    return bytes(body)


async def _records(response, sse, limit):
    """Count wire bytes including delimiters. One data line per Ollama SSE event."""
    record = bytearray()
    line_start = 0
    payload = None
    async for chunk in chunks(response):
        start = 0
        while start < len(chunk):
            newline = chunk.find(b"\n", start)
            end = len(chunk) if newline < 0 else newline + 1
            if end - start > limit - len(record):
                raise ValueError("Backend frame too large")
            record.extend(chunk[start:end])
            if newline < 0:
                break
            start = end
            line = bytes(record[line_start:-1]).removesuffix(b"\r")
            if sse and line:
                if line.startswith(b"data:") and payload is None:
                    payload = line[5:].strip()
                elif line.startswith(b":"):
                    line.decode("utf8")
                else:
                    raise ValueError("Invalid SSE event")
                line_start = len(record)
                continue
            yield bytes(record), payload if sse else (line.strip() or None)
            record.clear()
            line_start = 0
            payload = None
    raise ValueError("Incomplete stream")


def _native_terminal(event):
    """Allow identity-free counters and empty output only after a verified frame."""
    if event.get("done") is not True or event.get("response", "") != "":
        return False
    message = event.get("message", {})
    return (isinstance(message, dict) and message.get("content", "") == ""
            and not message.keys() - {"role", "content"}
            and not event.keys() - {"done", "done_reason", "message", "response", "created_at",
                                    "total_duration", "load_duration", "prompt_eval_count",
                                    "prompt_eval_duration", "eval_count", "eval_duration", "context"})


def _sse_finish(event):
    choices = event.get("choices")
    if not isinstance(choices, list) or any(not isinstance(c, dict) for c in choices):
        raise ValueError("Invalid choices")
    if not choices and not isinstance(event.get("usage"), dict):
        raise ValueError("Missing usage")
    for choice in choices:
        reason = choice.get("finish_reason")
        if reason is not None and (not isinstance(reason, str) or not reason):
            raise ValueError("Invalid finish reason")
        if "delta" in choice and not isinstance(choice["delta"], dict):
            raise ValueError("Invalid delta")
    finish = any(c.get("finish_reason") for c in choices)
    if "model" not in event:
        if event.keys() - {"choices", "usage", "id", "object", "created", "system_fingerprint"}:
            raise ValueError("Missing model")
        for choice in choices:
            delta = choice.get("delta", {})
            if (not choice.get("finish_reason") or delta.keys() - {"content"}
                    or delta.get("content") not in (None, "") or choice.get("logprobs") is not None
                    or choice.keys() - {"index", "finish_reason", "delta", "logprobs"}):
                raise ValueError("Missing model")
    return finish


async def frames(response, sse, model, limit=8 << 20):
    """Validate complete records before yielding their original bytes."""
    verified = finished = False
    async for raw, payload in _records(response, sse, limit):
        if payload is None:
            yield raw, False
            continue
        if sse and payload == b"[DONE]":
            if not finished:
                raise ValueError("Missing finish reason")
            yield raw, True
            return
        event = decode(payload)
        if "error" in event:
            raise ValueError("Backend error")
        if "model" in event:
            if event["model"] != model:
                raise ValueError("Unexpected model")
            verified = True
        elif not verified or (not sse and not _native_terminal(event)):
            raise ValueError("Missing model")
        if sse:
            if finished and event.get("choices"):
                raise ValueError("Unexpected choices after finish")
            finished |= _sse_finish(event)
        elif "done" in event and type(event["done"]) is not bool:
            raise ValueError("Invalid completion indicator")
        elif event.get("done") is True:
            yield raw, True
            return
        yield raw, False
