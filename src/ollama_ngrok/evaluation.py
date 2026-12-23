"""Offline-first evaluation. Reports are evidence summaries, never serving permissions."""

from collections import defaultdict
from dataclasses import asdict, dataclass, replace
import json
import math
import random
import re
from statistics import median

from .resources import hardware

SUITE = "p05.1"
MATRIX = tuple(f"T{i:02d}" for i in range(1, 24))
BASIC = {*MATRIX[:5], "T20", "T21", "T23"}
ASSISTANT = BASIC | {"T13", "T14", "generation", "comprehension"}
TOOLS = BASIC | set(MATRIX[5:13]) | {"T22"}
REQUIRED = {
    "basic": BASIC,
    "assistant": ASSISTANT,
    "tools": TOOLS,
    "agent": ASSISTANT | TOOLS | {"coding", "alias", "kilo", "gateway"},
    "multimodal": BASIC | {"T17", "T18"},
    "web": TOOLS | {"T19", "egress"},
}
RATES = {"selection", "arguments", "recovery", "retention"}
METRICS = RATES | {
    "duration",
    "prompt_tokens",
    "output_tokens",
    "prompt_seconds",
    "generation_seconds",
    "ttft",
    "queue_seconds",
    "cancellation_recovery",
    "peak_ram",
    "peak_vram",
    "iterations",
    "tool_seconds",
    "allocated_context",
    "effective_context",
    "estimated_tokens",
}


@dataclass(frozen=True)
class Profile:
    tag: str
    digest: str
    backend: str
    quantization: str | None
    template: str | None
    hardware: str
    generation: str
    advertised: int | None
    start: int
    ceiling: int
    predict: int
    fingerprint: str
    client: str | None = None
    router: str | None = None
    gateway: str | None = None
    fixture: str | None = None
    temperature: float = 0


def windows(profile, validated=0):
    """Candidate windows only. Caller supplies a separately validated host ceiling."""
    ceiling = min(profile.advertised or 0, profile.ceiling, max(profile.start, validated))
    return [4096 << i for i in range(6) if 4096 << i <= ceiling]


def budget(parts, *, generation=0, reasoning=0, tokenizer=None, ratio=1):
    """Use an injected local encode function for the pinned template, else UTF-8 bytes."""
    if set(parts) - {"template", "system", "tools", "results", "history", "attachments", "prompt"}:
        raise ValueError("Unknown context component")
    if (
        any(type(n) is not int or n < 0 for n in (generation, reasoning))
        or not math.isfinite(ratio)
        or ratio < 1
    ):
        raise ValueError("Invalid reserves")
    count = sum(len(tokenizer(v) if tokenizer else v.encode()) for v in parts.values())
    return dict(
        input=count,
        total=math.ceil(count * ratio) + generation + reasoning,
        method="tokenizer" if tokenizer else "bytes",
        estimated=True,
    )


def calibration(samples):
    """Compare estimates with prompt_eval_count from the same digest and template."""
    ratios = []
    for estimated, measured in samples:
        if any(type(n) is not int or n <= 0 for n in (estimated, measured)):
            raise ValueError("Expected positive token counts")
        ratios.append(measured / estimated)
    return dict(
        n=len(ratios),
        max_ratio=max(ratios, default=None),
        median_ratio=median(ratios) if ratios else None,
    )


def retention_prompt(window, reserve, seed):
    if window not in {4096 << i for i in range(6)} or not 0 <= reserve <= window - 256:
        raise ValueError("Invalid recall budget")
    rng = random.Random(seed)
    keys = [f"{rng.getrandbits(64):016x}" for _ in range(3)]
    instruction = "Return only the three marked codes in order.\n"
    markers = [f"\ncode={key}\n" for key in keys]
    size = (window - reserve - len(instruction) - sum(map(len, markers))) // 2
    return instruction + (" data" * (size // 5)).join(markers), keys


def statistics(values):
    result = dict(n=len(values), median=median(values), maximum=max(values))
    if len(values) >= 20:
        result["p95"] = sorted(values)[math.ceil(0.95 * len(values)) - 1]
    return result


def summarize(rows):
    rows = sorted(rows, key=lambda r: r["trial"])
    attempts = [r for r in rows if r["state"] in ("PASS", "FAIL", "WARNING")]
    wins = sum(r["state"] == "PASS" for r in attempts)
    result = dict(
        n=len(rows),
        attempts=len(attempts),
        successes=wins,
        infrastructure_failures=sum(r["failure"] == "infrastructure" for r in rows),
        first_pass=rows[0]["trial"] == 1 and rows[0]["state"] == "PASS",
        success_rate=wins / len(attempts) if attempts else None,
        consistent_pass=len(rows) >= 3 and wins == len(rows),
    )
    values = defaultdict(list)
    tokens = []
    for row in attempts:
        m = row["metrics"]
        for key, value in m.items():
            values[key].append(value)
        for kind, name in (("prompt", "prompt"), ("generation", "output")):
            if m.get(kind + "_seconds") and name + "_tokens" in m:
                values[kind + "_tps"].append(m[name + "_tokens"] / m[kind + "_seconds"])
        if {"prompt_tokens", "output_tokens"} <= m.keys():
            tokens.append(m["prompt_tokens"] + m["output_tokens"])
    for key, data in values.items():
        result[key] = statistics(data)
        if key in RATES:
            result[key]["mean"] = sum(data) / len(data)
    pairs = [
        (r["metrics"]["estimated_tokens"], r["metrics"]["prompt_tokens"])
        for r in attempts
        if r["metrics"].get("estimated_tokens") and r["metrics"].get("prompt_tokens")
    ]
    if pairs:
        result["calibration"] = calibration(pairs)
    if wins and len(tokens) == len(attempts):
        result["tokens_per_success"] = sum(tokens) / wins
    return result


class Report:
    def __init__(self, profile):
        if (
            not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", profile.digest)
            or ":" not in profile.tag.split("/")[-1]
        ):
            raise ValueError("Exact model identity required")
        if not re.fullmatch(r"[A-Za-z0-9_./:-]{1,256}", profile.tag) or any(
            v and (len(v) > 128 or not re.fullmatch(r"[A-Za-z0-9_.:+/-]+", v))
            for v in (
                profile.backend,
                profile.quantization,
                profile.client,
                profile.router,
                profile.gateway,
                profile.template,
                profile.fixture,
                profile.fingerprint,
                profile.generation,
            )
        ):
            raise ValueError("Invalid metadata")
        self.profile = profile
        self._rows = {}

    def add(self, layer, case, state, metrics, *, source="fixture", trial=1, failure=None):
        key = (layer, case, source, trial)
        if (
            layer not in {"model", "managed", "gateway", "router", "harness", "verifier"}
            or case not in set(MATRIX) | REQUIRED["agent"] | {"egress"}
            or state not in {"PASS", "FAIL", "WARNING", "UNSUPPORTED", "UNTESTED"}
            or source not in {"live", "metadata", "fixture"}
            or type(trial) is not int
            or trial < 1
            or key in self._rows
            or failure not in {None, "model", "infrastructure", "protocol", "policy", "fixture"}
            or (state == "PASS" and failure)
        ):
            raise ValueError("Invalid or duplicate observation")
        for k, v in metrics.items():
            if (
                k not in METRICS
                or type(v) not in (float, int)
                or not math.isfinite(v)
                or v < 0
                or (k.endswith("_tokens") and type(v) is not int)
                or (k in RATES and v > 1)
            ):
                raise ValueError("Invalid measurement")
        self._rows[key] = dict(
            layer=layer,
            case=case,
            state=state,
            metrics=dict(metrics),
            source=source,
            trial=trial,
            failure=failure,
        )

    def _record(self, layer, case, required, rows, trial, source):
        states = {}
        for key, state, data in rows:
            if key in states:
                raise ValueError("Duplicate probe")
            self.add(
                layer,
                key,
                state,
                data,
                trial=trial,
                source=source,
                failure=(
                    "protocol"
                    if state == "FAIL"
                    else ("infrastructure" if layer == "gateway" and state == "UNTESTED" else None)
                ),
            )
            states[key] = state
        outcome = "UNTESTED"
        if "FAIL" in states.values():
            outcome = "FAIL"
        elif all(states.get(k) == "PASS" for k in required):
            outcome = "PASS"
        self.add(layer, case, outcome, {}, trial=trial, source=source)

    def _record_route(self, rows, *, trial=1, source="fixture"):
        self._record("router", "alias", ("T01", "T20", "T21", "T04", "T10", "T16"), rows, trial, source)

    async def record_gateway(
        self, client, *, context, generation, default_generation=None, trial=1, source="fixture"
    ):
        from .qualification import gateway

        p = self.profile
        if context > p.ceiling or (p.advertised and context > p.advertised):
            raise ValueError("Context outside profile")
        stream = gateway(
            client,
            p.tag,
            p.digest,
            context=context,
            generation=generation,
            default_generation=default_generation,
            expected_owner=(p.generation, p.backend),
        )
        rows = [row async for row in stream]
        self._record("gateway", "gateway", ("T01", "T03", "T04", "T10", "T21"), rows, trial, source)

    def check_clients(
        self, evidence, *, alias, provider, gateway_url, router_url, trial=1, source="fixture"
    ):
        from .qualification import client_checks

        p = self.profile
        route = evidence.get("route", {})
        if (
            not p.client
            or not p.router
            or (route.get("kilo_version"), route.get("router_version"), route.get("generation_before"))
            != (p.client, p.router, p.generation)
        ):
            raise ValueError("Stale route observation")
        rows = client_checks(
            evidence,
            tag=p.tag,
            digest=p.digest,
            alias=alias,
            provider=provider,
            gateway_url=gateway_url,
            router_url=router_url,
        )
        self._record_route(rows, trial=trial, source=source)

    def record_coding(self, artifacts, trace, *, pins, trial=1, source="fixture"):
        """Require independent verifier outputs and separate observed runner events."""
        tasks = {"repair", "refactor", "handoff"}
        if source == "live" and (
            self.profile.fixture != "ledger-v1"
            or trace.get("generation") != self.profile.generation
            or trace.get("digest") != self.profile.digest
        ):
            raise ValueError("Unbound coding trial")
        complete = set(artifacts) == tasks == set(pins) and all(
            artifacts[k].get("baseline") == pins[k]
            and artifacts[k].get("suite") == "ledger-v1"
            and artifacts[k].get("task") == k
            and artifacts[k].get("status") == "PASS"
            and re.fullmatch("[a-f0-9]{64}", artifacts[k].get("baseline", ""))
            for k in tasks
        )
        flags = (
            "clean_runner",
            "protected",
            "git_scope",
            "local_only",
            "test_added",
            "diagnosed",
            "interrupted",
            "resumed",
            "independent_rerun",
        )
        recovered = trace.get("test_exits") == [1, 1, 0] and all(trace.get(k) is True for k in flags)
        self.add("verifier", "coding", "PASS" if complete else "FAIL", {}, source=source, trial=trial)
        for case in ("generation", "comprehension", "kilo"):
            ok = complete and recovered and trace.get(case) is True
            self.add(
                "harness",
                case,
                "PASS" if ok else "FAIL",
                dict(trace.get("metrics", {}), recovery=int(recovered)) if case == "kilo" else {},
                source=source,
                trial=trial,
                failure=None if ok else "fixture",
            )

    def missing(self, target, *, enabled=()):
        p = self.profile
        needed = set(REQUIRED[target]) | set(enabled)
        if not all((p.template, p.quantization, p.backend, p.hardware, p.generation, p.fingerprint)):
            return sorted(needed)
        special = dict(
            coding="verifier",
            generation="harness",
            comprehension="harness",
            alias="router",
            kilo="harness",
            gateway="gateway",
            egress="verifier",
        )
        for case in tuple(needed):
            layer = special.get(case)
            if layer and not all((p.client, p.router, p.gateway, p.fixture)):
                continue
            if case == "T20" and not (p.router and p.client and p.gateway):
                continue
            if case == "T21" and not p.gateway:
                continue
            if not layer:
                layer = {
                    "T21": "gateway",
                    "T20": "router",
                    "T23": "managed",
                    "T22": "managed",
                    "T09": "managed",
                    "T12": "managed",
                    "T18": "managed",
                    "T19": "managed",
                }.get(case, "model")
            rows = [
                r
                for r in self._rows.values()
                if r["case"] == case and r["source"] == "live" and r["layer"] == layer
            ]
            if rows and all(r["state"] == "PASS" for r in rows):
                if any(
                    {1, 2, 3} <= {r["trial"] for r in rows if r["layer"] == name}
                    for name in {r["layer"] for r in rows}
                ):
                    needed.remove(case)
        return sorted(needed)

    def export(self):
        groups = defaultdict(list)
        for row in self._rows.values():
            groups["/".join(row[k] for k in ("layer", "case", "source"))].append(row)
        return json.dumps(
            dict(
                suite=SUITE,
                profile=asdict(self.profile),
                results=list(self._rows.values()),
                summary={k: summarize(v) for k, v in groups.items()},
                missing={k: self.missing(k) for k in REQUIRED},
            ),
            allow_nan=False,
            sort_keys=True,
        )


def _profile(runtime, tag, snapshot, context):
    device = dict(
        cpu=snapshot["effective_upper_bounds"]["cpu"],
        ram=snapshot["ram"]["total"],
        limit=snapshot["container"].get("memory_limit"),
        gpu=[(d["name"], d["total"]) for d in snapshot["gpu"]] if snapshot["gpu"] is not None else None,
    )
    adapter = runtime.adapter()
    row = adapter.inspect(tag, hardware=device, suite=SUITE, options={"context": context})
    cfg = runtime.settings.copy()
    start = min(cfg["APP_CONTEXT_START"], row["native_context"] or cfg["APP_CONTEXT_START"], 131072)
    if context is not None:
        if type(context) is not int or not 0 < context <= start:
            raise ValueError("Context exceeds configured start")
        start = context
    return Profile(
        tag,
        row["digest"],
        row["version"],
        row["quantization"],
        row["template_hash"],
        json.dumps(device, sort_keys=True),
        adapter.generation,
        row["native_context"],
        start,
        cfg["APP_CONTEXT_MAX"],
        min(256, cfg["APP_GENERATION_MAX"]),
        row["key"],
    )


def _usage(snapshot):
    result = {}
    ram = snapshot["ram"]
    if ram["total"] is not None and ram["available"] is not None:
        result["peak_ram"] = ram["total"] - ram["available"]
    if snapshot["gpu"]:
        result["peak_vram"] = sum(d["used"] for d in snapshot["gpu"])
    return result


def measure(
    runtime,
    tag,
    *,
    trials=1,
    cases=MATRIX,
    context=None,
    source="fixture",
    client=None,
    router=None,
    gateway=None,
    fixture=None,
):
    """Opt-in probes on the installed exact tag. No pulls, restarts or configuration changes."""
    from .benchmark import run, MANAGED

    if type(trials) is not int or not 1 <= trials <= 20 or source not in ("live", "fixture"):
        raise ValueError("Invalid trial settings")
    cases = tuple(cases)
    snap = hardware()
    profile = _profile(runtime, tag, snap, context)
    report = Report(replace(profile, client=client, router=router, gateway=gateway, fixture=fixture))
    revision = runtime.inventory_revision()
    for trial in range(1, trials + 1):
        readings = [_usage(snap)]
        pending = []
        for case, state, metrics in run(
            runtime, tag, digest=profile.digest, context=profile.start, cases=cases
        ):
            snap = hardware()
            readings.append(_usage(snap))
            for key in readings[-1].keys() & readings[-2].keys():
                metrics[key] = max(readings[-1][key], readings[-2][key])
            pending.append((case, state, metrics))
        if revision != runtime.inventory_revision() or profile != _profile(runtime, tag, snap, context):
            raise RuntimeError("Changed trial identity. Discard results.")
        for case, state, metrics in pending:
            report.add(
                "managed" if case in MANAGED else "model",
                case,
                state,
                metrics,
                trial=trial,
                source=source,
                failure="model" if state == "FAIL" else None,
            )
    return report
