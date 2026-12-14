# Ollama Model Playground and Agent Server

P0.1 provides a **local-only Linux runtime**. Neither notebook opens a tunnel. The authenticated gateway and 9Router + Kilo Code qualification are later milestones in the [roadmap](docs/implementation-plan.md).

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
