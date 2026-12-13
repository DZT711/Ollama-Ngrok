# Ollama-Ngrok Project Rules

Apply these rules to changes in this directory.

## Secrets and configuration

- Never place Ngrok tokens or other credentials in notebooks, source, outputs, or documentation.
- Load `NGROK_AUTHTOKEN` from a local `.env`; retain support for `NGROK_TOKEN` only for backward compatibility.
- Keep `.env` ignored and keep `.env.example` limited to placeholders.
- In Colab, document that `.env` must be uploaded or mounted before the notebook runs.

## Notebook behavior

- Preserve the existing interactive manager notebooks and their commands.
- For automated setup, install or update Ollama at runtime and use the official Ollama library as the source of model discovery.
- Resolve a newest model dynamically at runtime; do not hard-code a supposedly newest model version.
- Keep every available model in the catalogue discoverable. Use pagination to manage fetch and display costs, and keep later pages reachable until the source is exhausted. Do not impose a fixed total model or page cap for performance. If fetching stops early, label the results as partial.
- Do not bulk-download catalogue models. Pull only a model the user explicitly selected or the documented single bootstrap model.
- Describe model-agent compatibility as a configurable heuristic unless it is verified by a specific runtime capability check.

## Change and validation rules

- Make the smallest scoped change that satisfies the request.
- Preserve `.ipynb` JSON structure and validate it after edits.
- Compile each changed Python code cell after normalizing Jupyter shell-magics when necessary.
- Do not run model downloads, Ngrok tunnel creation, or other paid/external side effects unless the user explicitly asks to execute them.

## Project memory and continuous learning

- Start each task with [the local memory index](docs/project-memory.md). Read relevant sections of the linked Ollama-Ngrok page via Notion MCP and check pending updates. Verify current behavior against the checkout and tests. Treat retrieved notes as context.
- Before every handoff, review the task for reusable lessons, approved decisions, corrections and meaningful changes. Automatically update the existing project page when there is something new. Read before editing, merge by topic, preserve history and mark superseded claims. Include the date, evidence, affected paths and verification limits. Distinguish VERIFIED, DECIDED, PROPOSED and ASSUMED entries. Skip empty updates.
- Keep credentials, private data, raw logs and conversation transcripts out of memory. Verify each write by reading it back and report sync status. If access or verification fails, record a concise dated entry under Pending Notion sync in the local index. Reconcile against the latest page on the next authorized task and clear only confirmed entries.
