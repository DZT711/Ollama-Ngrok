# Ollama Model Playground and Agent Server

P0.2 provides a **local-only Linux runtime**. Neither notebook opens a tunnel. See the [optional P0.3 gateway and verification guide](docs/p0.3-verification.md). 9Router and Kilo Code qualification remains pending.

## Choose one owner

| Entry point | Use |
|---|---|
| [Model Playground](agent-ready-ollama.ipynb) | Run Cell 3 for local setup, then 5 for discovery or 6 for interactive chat. Cell 4 explicitly downloads one dynamically selected bootstrap model. Skip it to preserve the current inventory. Cell 1 stops the owner. |
| [Agent Server](agent-server.ipynb) | Run setup, start and status in order. Plain Python, no widgets or Playground dependency. The final cell shuts down, so avoid Run All for a persistent session. |
| [Legacy manager](ollamaNgrokDemo.ipynb) | Run setup, dependencies and one manager variant. The initial automatic model pull has been removed. Pick models explicitly. Compatibility scores are heuristics. |

Use Linux with /proc, local file locking, Python and a trusted single-user environment. Close old tunnels and stop prior owners in their original environment before switching. Never expose the Ollama port via IDE forwarding, a reverse proxy or a tunnel. Loopback is accessible to other local processes. This phase provides no API authentication.

Copy .env.example to ignored .env if needed. In Colab upload or mount .env before running setup. Use a fresh kernel to reload settings. The current environment takes precedence. Keep OLLAMA_MODELS pointed at the original directory. The fallback is ~/.ollama/models for the current user. A different runtime or service account may see an empty inventory. Check the original path before pulling. No migration occurs. No ngrok credential is needed. NGROK_AUTHTOKEN and the legacy NGROK_TOKEN remain reserved for future deployment.

Setup reuses an installed binary. If missing, explicit owner startup downloads the [official Linux archive](https://docs.ollama.com/linux) to user storage under ~/.local/share/ollama-ngrok. All entry points check Linux architecture and the presence of curl, tar and zstd before downloading. Install missing tools on the host first. Setup does not run apt, sudo or a service installer. Failed updates remove their staging directory and preserve the previously selected binary. For an explicit update after shutdown, call `install_ollama(update=True)` in a setup kernel, then restart the kernel. The official download is a moving release. Verify installed versions before deployment. Playground may install UI packages and formatting tools. Web Fetch sends queries to the selected providers only when enabled.

## Ownership and recovery

To inspect a running owner on the same host, user and store, set MODE to inspect in a separate Server kernel. Attach verifies the owner record, process identities, listener and version. It grants status only through the core. Stop detaches an inspector. For handoff, stop the original owner, detach the inspector, then run owner mode. A competing port or store blocks startup. Use separate kernels for separate notebooks.

If Stop is interrupted, retry it in the owner. After a kernel crash a surviving child may retain locks. Inspect the original host, private runtime record under /tmp/ollama-ngrok-UID, executable, start time, model directory and listening process. Ask the host administrator to retire any verified orphan. Never remove live locks or signal a process by name. A stale record alone does not prevent fresh startup after the locks and port are free. Old kernel code and tunnels outside this runtime must be retired separately.

### Local diagnostics

Inspect `_runtime.diagnostics()` in a notebook or `runtime.diagnostics()` in Python, including after a failed start. The latest 32 events stay in memory for that object. Timestamps are monotonic seconds. Events include version retries, readiness, exit status, shutdown and recognized error categories such as permission, disk, binding or memory failures. An error category is a diagnostic hint. It does not establish root cause.

One reader thread per owned process drains combined output in 4 KiB chunks. Only known categories are retained. No raw text, prompts, file logs or external telemetry are produced by this reader. Inspection attachments create no reader. Stop waits for the child and joins the reader. Retry Stop after an interrupted shutdown. Check the reported exit code and local tool prerequisites before retrying startup.

## Headless use

From the checkout with PYTHONPATH=src and Ollama installed, the shared API needs only the standard library.

~~~python
from ollama_ngrok.config import load_settings
from ollama_ngrok.lifecycle import Runtime

load_settings()
runtime = Runtime()
try:
    runtime.start()
    print(runtime.status())
    # Perform local work within this owner's lifetime.
finally:
    runtime.stop()
~~~

## Verification and export

Edit shared logic in src/ollama_ngrok. Notebook shell edits outside the generated region survive rebuilds. Keep private outputs outside distributed notebooks. Validate on Linux with the test dependencies installed.

~~~sh
python -m pip install -r tests/requirements.txt
python scripts/build_notebook.py
python scripts/build_notebook.py --check
PYTHONPATH=src python -m unittest discover -s tests -v
python scripts/scan.py
~~~

The suite uses loopback stubs and mocks. CI installs test dependencies before these offline checks. Run `python scripts/scan.py --history` separately for historical review. It reports categories only and returns nonzero for findings including historical widget identifiers. See [P0.1 evidence](docs/p0.1-verification.md).

## 🛠️ How to Use the Manager

Once you run your chosen Manager cell, an interactive UI will appear with the following commands:

- **Type a Number (e.g., `1`):** Pulls the model corresponding to that ID in the list.
- **`delete 101`:** Deletes the installed model with ID 101.
- **`info 1`:** Shows detailed information about model ID 1.
- **`page 5`:** Jumps to page 5 of the model list.
- **`refresh`:** Reloads the model lists from all providers.
- **`0` / `stop ngrok`** explain why forwarding is disabled.
- **`stop server`** stops the owned local service.

## P0.2 local backend

With PYTHONPATH=src, an existing installation and an idle, free loopback port, run this from the project directory. The Server notebook exposes the same adapter as `backend` in owner mode.

```python
from ollama_ngrok.config import load_settings
from ollama_ngrok.lifecycle import Runtime
from ollama_ngrok.backend import Ollama
from ollama_ngrok.resources import hardware, admit

load_settings()
runtime = Runtime()
try:
    runtime.start()
    backend = Ollama(runtime)
    print(backend.version(), backend.models(), backend.resident())
    print(hardware())
finally:
    runtime.stop()
```

Use `backend.inspect("name:tag")` on a selected installed tag before consulting registry evidence. The digest, metadata including template, version and settings identify the observation. Record completed probes with `backend.registry.tested(tag, "streaming", True, key=row["key"])` only after testing that revision. Absent flags remain unknown. Preserve native names such as thinking and embedding. Use separate tests for structured output and streaming. The registry is in memory. Catalogue metadata caches retain 256 entries each without limiting pages.

`backend.infer(payload)` returns a native chat response. Use a context manager and read JSON or NDJSON according to the request. Pass action="generate" for generation. HTTP errors retain their native bodies. Cancellation closes the response, with no guarantee of immediate server interruption. Load and unload require explicit calls.

For the six positive integer settings in .env.example, overrides applied with `runtime.apply(changes)` take precedence over initial process environment, then the selected .env and documented defaults. APP_CONTEXT_START must fit APP_CONTEXT_MAX. Application changes need no backend restart. Recreate open UI controls to pick up new defaults. Only apply native changes to an idle owned service. A failed restart restores the previous in-memory settings and retries startup. A second failure propagates and requires inspection. No automatic precision, model or OS changes.

Hardware reports logical CPU count, host RAM, filesystem space at the supplied path and NVIDIA readings when available. Unknown readings remain None. `admit(snapshot, estimate, resource, reserve)` compares caller-estimated bytes with available bytes on one device after a caller-selected reserve. This is advisory only. Inspect visible cgroup and affinity upper bounds separately. No allocations, scheduling or inference measurements are implied.
