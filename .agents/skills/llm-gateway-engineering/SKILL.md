---
name: llm-gateway-engineering
description: Use for authenticated gateway, FastAPI, admission, cancellation, Ollama JSON or NDJSON, OpenAI SSE, tool-call fidelity, provider aliases and 9Router or Kilo protocol conformance.
---

# Gateway and protocol review

Check docs/implementation-plan.md §§4 and 9, docs/p0.3-verification.md and src/ollama_ngrok/{gateway,protocols}.py. Verify current route scope before changing it. Keep the external harness responsible for tools and history.

1. Reproduce with tests/test_gateway.py and synthetic clients first. Check auth before inference, exact tag and digest, generation, allowlisted operations, chunked body limits, credential isolation and sanitized errors. Public liveness stays minimal. Never forward the raw backend.
2. Compare input and upstream bytes plus parsed ordered output. Vary UTF-8 boundaries, multiple tool calls, IDs, argument fragments, schemas, multimodal content, finish reasons, usage and truncation. Require protocol-appropriate completion. Reject unsupported requests explicitly. Never replay ambiguous execution.
3. For lifecycle changes pair with ollama-runtime-engineering. Trace queue, deadlines, disconnect, upstream closure, termination evidence and capacity separately. Test drain and cancellation during queueing, dispatch and streaming. Avoid blocking the worker loop.
4. Consult fastapi for framework behavior or async-python-patterns for cancellation as needed. Check advice against pinned dependencies. Skip cloud deployment, telemetry exports and example package installs. Use unittest. Separate simulated upstream, live backend, actual router alias and coding evaluation results. Rebuild the Server export after source edits.
