"""Build a temporary managed prompt. The session retains the full transcript."""

from copy import deepcopy
import json


def _estimate(value):
    # A heuristic for local admission only. Includes serialized schemas and media.
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return (len(raw.encode("utf8")) + 2) // 3


def _summary(block):
    """Collapse an entire prior assistant/tool exchange into an assistant note."""
    final = block[-1]
    if final["role"] != "assistant" or final.get("tool_calls"):
        return None
    text = final.get("content") or ""
    calls = sum(len(m.get("tool_calls", [])) for m in block)
    if calls != sum(m["role"] == "tool" for m in block):
        return None
    # Keep marked decisions intact. Never copy raw tool data into another role.
    shortened = len(text) > 512
    decisions = [
        line
        for m in (block if shortened else block[:-1])
        if m["role"] == "assistant"
        for line in (m.get("content") or "").splitlines()
        if line.lstrip().casefold().startswith(
            ("goal:", "decision:", "approved decision:", "constraint:", "constraints:")
        )
    ]
    if shortened:
        text = text[:192] + "\n[…]\n" + text[-192:]
    text = "\n".join([*decisions, text])
    if calls:
        text = f"[{calls} earlier tool results omitted]\n" + text
    return {"role": "assistant", "content": text}


def fit(messages, tools, *, start, ceiling, output, pressure=False):
    """Return a projection, context window and estimated input tokens.

    Caller supplies the verified ceiling and reserves output including reasoning.
    System and user messages and the whole current turn are pinned. Prior
    exchanges are condensed oldest first only when a full projection cannot fit.
    """
    if any(type(v) is not int or v < 1 for v in (start, ceiling, output)):
        raise ValueError("Invalid context limits")
    latest = max(i for i, m in enumerate(messages) if m["role"] == "user")
    costs = [8 + _estimate(m) for m in messages]
    estimate = 128 + _estimate(tools) + sum(costs)  # template and role overhead
    window = min(start, ceiling)
    while not pressure and window < ceiling and estimate + output > window:
        window = min(ceiling, 1 << window.bit_length())
    if estimate + output <= window:
        return deepcopy(messages), window, estimate

    result = []
    i = 0
    while i < latest and estimate + output > window:
        if messages[i]["role"] != "assistant":
            result.append(messages[i])
            i += 1
            continue
        end = i + 1
        while end < latest and messages[end]["role"] in ("assistant", "tool"):
            end += 1
        block = messages[i:end]
        note = _summary(block)
        if note is not None:
            saving = sum(costs[i:end]) - (8 + _estimate(note))
            if saving > 0:
                block = [note]
                estimate -= saving
        result.extend(block)
        i = end
    if estimate + output > window:
        raise ValueError("Pinned context exceeds budget")
    result.extend(messages[i:])
    return deepcopy(result), window, estimate
