# Ollama-Ngrok | Coding-agent platform implementation plan

**Roadmap approved · Three-layer amendment approved · 14 December 2026**

Audit baseline a1ca921 on main. The immediate release test is a real Kilo Code task through 9Router that finds a bug, edits two files in an isolated repository, runs tests, corrects an error and produces a verified diff. Prioritize that path over adding more engines or rebuilding a coding harness.

## 1. Audit and decision

**P0.1 review.** See [verification evidence](p0.1-verification.md). The audit below describes the pre-migration baseline. Local ownership, independent notebooks, deterministic generation and CI are now implemented. Raw ngrok startup is disabled. Review corrections include shared installation preflight and bounded local diagnostics. The hosted baseline and subsequent local checks have separate evidence. Later milestones remain planned.

| Area | Observed in the working tree | Required change |
|---|---|---|
| Cells 1–3 | Stop control, optional nvidia-smi, Ollama installer, process management and ngrok reconnect. Cell 3 sets OLLAMA_HOST to 0.0.0.0:11434, wildcard origins and auto-start. The monitor checks /api/version. | Close direct exposure first. Bind loopback, remove wildcard origins, revoke old tunnel ownership, check gateway readiness on start and reconnect. |
| Cells 4–5 | Dynamic versioned Llama bootstrap, official library HTML discovery, page navigation, cached six-worker heuristic filtering, parameter variants, local pulls and confirmed exact-tag removal. Index reads a single page and some metadata caches are unbounded. | Follow source pagination to exhaustion with deduplication, cycle detection and partial labels on failure. Bound caches without losing later pages. Add exact-digest verified results alongside family estimates. |
| Cell 6 | 1,349 source lines in one cell, nested synchronous functions, per-tag history, warm-up, streaming text, reasoning, hybrid Web Fetch, optional clipboard bridge, attachments up to 1 GiB, context ring, manual compaction. | Extract runtime and transport. Tool follow-up drops tools, stored history omits calls/results, stream reconstruction keeps text only. Auto Grow uses a rough byte estimate, 80% threshold and 16K ceiling without memory admission. UI cancellation needs a responsive event loop. |
| Deployment and tests | No tracked gateway, reusable package, dependency lock, Cells 7–8 or tracked test suite. The current file ends at Cell 6. Earlier ad hoc pull and list cells were diagnostics. | Move diagnostics into Cell 2/3. Preserve legacy manager commands. Add reproducible offline tests and explicit live modes. |
| Evidence | JSON inspected, six code cells. Earlier saved pull/list output disagreed with live local and tunneled inventories. Prior project notes record mocked tests and a browser widget failure. | Live GPU performance, real clipboard behavior, model quality, client compatibility and tunnel authorization remain unverified. |

**Baseline audit.** Only .env is ignored. The tracked ollama.log has local changes. Both notebooks contain wildcard binding and process-name termination. The legacy manager repeats startup logic across command variants. Preserve its commands and constrain edits to unsafe lifecycle paths. Updating files cannot retire previously downloaded copies or active kernels.

Both notebooks parsed and all 15 Python cells compiled after IPython transformation without execution. The playground has 11 saved output records and the legacy manager has 7. A preliminary pattern scan across 20 locally reachable commits and 36 unique file blobs found historical tunnel URLs in saved outputs and IP addresses in logs. No confirmed credential was identified by this limited check. Metadata, attachments, widget state and external copies need further review.

**Deployment constraint.** Google lists remote proxies among prohibited activities on managed Colab and further limits free runtimes. Use managed Colab for interactive local development within provider rules. Disable tunnel controls there by default. Use a self-managed machine or permitted VM for external serving. Check provider policy before enabling Codespaces forwarding or tunnels. Never use a paid subscription as proof of authorization. [Colab FAQ](https://research.google.com/colaboratory/faq.html)

### Priority and ownership matrix

Read top to bottom when work or resources conflict. Priority ranks product outcomes. Milestones specify delivery order. Existing P0 gates stand even when every optional feature is off.

| Rank | Outcome | Audit and scope | Gate |
|---|---|---|---|
| 1 | Reliable coding inference | Notebook chat exists. Gateway isolation, cancellation and live model identity checks remain planned. | P0 |
| 2 | 9Router + Kilo Code | Existing client and router own tools and routing. Qualify the deployed pair. | P0 |
| 3 | Coding accuracy and reliable calls | Extend planned coding and protocol fixtures to guard every optimization. | P0 onward |
| 4 | Resource efficiency | Warm-up, retention and context growth exist. Ollama handles placement and KV. Admission, accounting and rollback are planned endpoint work. | P0 safety, P1 tuning |
| 5 | Embeddings and indexing | Native APIs exist upstream. No tracked endpoint validation or indexing tests. Kilo owns indexing. Reuse routing where verified. | Early P1, optional providers later |
| 6 | General agents | Preserve managed API and MCP work. Endpoint RAG, vector stores, hybrid retrieval, reranking and durable knowledge stay optional. | P1 managed, P2 extensions |
| 7 | Advanced backends and distributed systems | Experimental engine integrations only. Exclude generic VRAM compression and duplicate serving stacks. | P3 |
| 8 | Fine-tuning and continuous model improvement | Retain separate, consented evaluation pipeline. | P4 |

**Runtime identity gate.** P0.1 records local runtime identity even with an empty store. Once the gateway exists, Server setup, evaluation and deployment compare a fresh gateway instance ID, origin, backend version and selected tag/digest against the active owner. Playground results alone cannot authorize deployment. Verify the serving inventory locally before manual Start. Check the authenticated public route after Start and on reconnect. An empty list, stale instance or digest mismatch blocks readiness and closes any owned exposure. Show the failing hop and refresh instructions. Saved notebook outputs cannot establish live state. Never trigger a pull as recovery.

## 2. Ownership and request flow

```mermaid
flowchart TB
 P[Model Playground] -->|Local experiments| C[Shared Python core]
 S[Agent Server notebook] --> H[Headless serving entry point]
 F[Future CLI or container] -.-> H
 H --> C
 C --> L[Single runtime owner]
 L --> O[Loopback Ollama and existing model store]
```

Both notebooks run independently. The request paths below span later milestones. P0.1 creates the local runtime boundary only.

```mermaid
flowchart LR
 K[Kilo Code and its tools] --> R[9Router]
 K --> I[Kilo indexer and vector store]
 I -->|Embedding requests via router| R
 I -->|Direct local qualification| G
 G -->|Early P1| Q[Embedding validation and background queue]
 Q --> B
 R --> N[ngrok HTTPS]
 N --> G[Loopback gateway]
 G --> P[Protocol validation and pass-through]
 P --> B[Backend adapter]
 G -->|Managed API only| A[Managed loop]
 U[Playground Cell 6] --> A
 A --> B
 A --> T[Approved tools and MCP clients]
 B --> O[Ollama on loopback]
 E[Server evaluation] --> G
 E --> A
```

- **Kilo** owns repository access, user approvals, tool execution, history and planning. **9Router** owns aliases, provider choice, credentials for upstreams and any necessary client conversion. Disable provider fallback, rewriting and prompt compression for conformance runs so another model cannot pass the test.
- **Gateway** authenticates, constrains routes and resources, correlates requests and streams results. **Protocol adapters** validate the supported feature subset and preserve the wire format whenever possible. **Ollama** owns templates, inference, residency, KV allocation and native scheduling.
- **Managed runtime** alone assembles notebook prompts and tool results, controls budgets and maintains managed state. **MCP** connects approved tools with explicit location and permissions. A standard API request never invokes a notebook tool. No sharing of notebook histories with API clients.
- **Backend contract** exposes version, list, describe, running, load, unload, streaming inference, cancellation and optional early P1 embeddings. Return typed capability and error records. Missing backend functions remain unavailable. Raw pass-through requests do not round-trip through a lossy common message schema.
- **Registry** joins reported metadata, measured resources, test evidence and client versions. Separate native, managed and harness results. Record exact tag/digest, architecture, quantization, template hash, native and tested context, output limit, modalities, reasoning levels, single/multiple tools, structured output, embeddings, streaming and provenance. Unknown fields stay unknown.

```mermaid
stateDiagram-v2
 [*] --> LocalOnly
 LocalOnly --> Evaluating : explicit test run
 Evaluating --> LocalOnly : failed or incomplete
 Evaluating --> Eligible : required local checks pass
 Eligible --> Exposed : server only, permitted host and manual Start
 Exposed --> Eligible : Stop
 Exposed --> LocalOnly : stale evidence or failed readiness
 Eligible --> LocalOnly : relevant change
```

Separate **local eligibility** from **verified public integration**. A first tunnel cannot depend on tests that require that tunnel. Run a scoped external smoke test after manual start and close the tunnel if it fails. A local pass never awards a public client badge.

## 3. Delivery structure and portability

### Three layers and delivery sequence

| Layer | P0.1 scope | Later responsibilities |
|---|---|---|
| Model Playground · agent-ready-ollama.ipynb | Preserve cell IDs and UI. Cell 1 detaches or stops owned work, 2 diagnoses hardware, 3 starts or attaches locally. Cell 4 remains the optional single bootstrap. Cell 5 retains discovery, pagination, download and confirmed removal. Cell 6 retains chat, attachments, vision, reasoning, generation and Web Fetch. | Local capability and quality experiments, Stop, regenerate, copy, system settings, session import/export, inspector and evaluation. Link to Server without deployment controls. Separate benchmarks only if evaluation outgrows the interface. |
| Agent Endpoint · agent-server.ipynb | Independent plain Python setup, inspect, start, attach, status and stop for local Ollama. No widgets, playground globals, model pulls, gateway or tunnel required. | Configure gateway, protocols, auth, scheduling, caching, memory, embeddings, telemetry and deployment through core APIs. Server evaluation and deployment take the former Cells 7 and 8 roles. Qualify 9Router + Kilo first. |
| Shared Python Core · src/ollama_ngrok/ | Extract validated configuration and lifecycle first. Keep display code at the edges. | Share transport, model operations, budgets, evaluation and telemetry. CLI and Docker can invoke the same functions without executing notebooks. |

Keep Advanced Runtime Settings in Playground Cell 3 and expose the same schema in Server setup with noninteractive overrides. Server evaluation selects installed digest, profile and suite, runs, stops, compares and exports evidence against a loopback gateway. Deployment shows prerequisites and blockers, starts or stops the gateway, tests the endpoint and copies base URL and redacted examples. Manual tunnel Start remains gated by §7.

| First use | Source files and boundary |
|---|---|
| P0.1 | config.py resolves loopback, model store and nonsecret settings. lifecycle.py provides headless start, attach, inspect and stop. scripts/build_notebook.py packages both notebooks. Add focused tests and lightweight offline CI. |
| P0.2 | backend.py and resources.py centralize transport, registry, probes and budgets. Extract reusable operations from Cells 4–6 incrementally behind existing UI callbacks. |
| P0.3–6 | gateway.py and protocols.py serve requests. agent.py and tools.py handle managed execution. evaluation.py, storage.py and telemetry.py support evidence. Add deployment code only at the gated serving milestone. |
| As needed | Populate tests/{unit,contracts,fixtures,integration}/, pyproject.toml, dependency locks and runbooks alongside working features. No empty modules, Docker build or separate CLI in P0.1. |

**Standalone export.** Keep editable notebook shells outside tagged generated regions. Bundle reviewed modules in stable path order with normalized text, a content hash and schema version. Exclude environment files, logs, paths and timestamps. Replace only owned regions and reject unexpected edits there. Load bundled modules without a checkout or remote code loader. Reject incompatible live versions until clean restart. Preserve user cells and local outputs separately from sanitized release copies. Compare two builds byte for byte, verify manifests against source and fail CI on drift. Test both exports outside the checkout. Keep Cell 5 usable without Cell 4 and chat usable without a bootstrap pull.

**Ownership contract.** Default to one owner per runtime. Use private OS locks across kernels for both bind address and canonical store. Under lock probe the port, reconcile state and publish status atomically. Record random generation ID, origin, process ID and start time, executable, store identity and backend version. Keep the process handle and stop authority in the owner. Repeated start reuses a healthy matching runtime. Foreign listeners, unverifiable orphans, incompatible settings or missing lock support block launch with diagnostics. Never adopt or kill an unknown process. Recheck identity before signaling and wait for shutdown before releasing locks.

A second kernel may explicitly attach to a matching verified owner for read-only inspection. Detach releases only that client's resources. Until shared admission exists, inference and model mutation stay with the owner. Hand off by stopping the playground owner before starting Server against the same store. Later route shared inference through the single serving scheduler. Defer simultaneous isolated instances until separate ports, locks, writable stores and device budgets are enforceable.

Invalidate generation callbacks on Stop or rerun, disable reconnect, cancel and join owned monitors and close only verified owned tunnels. Require confirmed retirement of legacy controllers before replacement. Block ambiguous handoffs and show manual recovery. P0.1 starts zero tunnel workers. At P0.6 check generation before and after connect and close stale results. Never kill a shared ngrok agent.

Target Python 3.11–3.13 initially, subject to a clean install matrix. Keep P0.1 lifecycle standard-library first. Playground alone needs ipywidgets. Later shared dependencies include stdlib SQLite, HTTPX async, Pydantic, jsonschema, psutil, and existing HTML parsing. Limit pyngrok to deployment. Install FastAPI/Uvicorn for gateway tests or serving. Keep optional clipboard, FFmpeg, GPU probes, SDK tests, MCP and observability separate. Use one gateway worker with a dedicated owned loop and pooled connections. Marshal UI events to the notebook loop. Pin tested versions with hashes per environment after clean-room resolution. Never replace a working Colab accelerator stack just to satisfy an optional plugin. Record actual Ollama versions on every run and requalify updates.

## 4. Contracts and integration

| Priority | Routes | Required behavior |
|---|---|---|
| P0 native | GET /api/version, /api/tags and POST /api/show, /api/chat, /api/generate | Filter discovery and model metadata, validate exact allowed tags, preserve native JSON and NDJSON. Restrict load/unload controls to local administration. |
| P0 OpenAI | GET /v1/models and POST /v1/chat/completions | Preserve SSE, finish reasons, tool IDs, ordered argument fragments, usage, roles, schemas, supported multimodal and reasoning fields. |
| P0 operations | /health, /ready, /capabilities | Minimal public liveness. Authenticate readiness and filtered capability discovery. Keep metrics, docs, traces and detailed diagnostics local. |
| P1 | /v1/responses, /v1/messages | Qualify direct upstream stateless Responses and supported Anthropic subsets. Explicitly reject unsupported state, blocks, tools or budgets. Validate each protocol’s streaming and error events. |
| P1 managed | POST /agent/chat | Authenticated principal plus opaque session ID, model, message, approved tool subset and optional stream. Ordered status, tool, text, usage, completion/error events. Enforce per-session locking and independent histories. |
| Early P1 | POST /api/embed and POST /v1/embeddings | Separate opt-in permission, model allowlist and quota. Return ordered native embeddings or indexed OpenAI data. Apply §4.1. |

Use native Ollama compatibility where tested. Preserve user messages, prompts, tools and settings for external clients. Reject over-budget requests explicitly. Preserve upstream error semantics, return correlation IDs, and fail unsupported parameters before generation. Handle errors after stream start in protocol-native form. Validate the original and forwarded requests using synthetic fixtures. [OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility) · [Anthropic limitations](https://docs.ollama.com/api/anthropic-compatibility)

**Primary route.** Configure a custom OpenAI-compatible upstream in 9Router at the gateway HTTPS base plus /v1. Store the gateway credential only in that provider. Configure Kilo against the actual 9Router base, commonly http://localhost:20128/v1, using its separate router credential and discovered alias. Generate examples only with verified model IDs, context and output budgets. Test direct gateway, local router, actual Kilo, then public route independently. Do not assume localhost is the same machine in a remote IDE. [9Router](https://github.com/decolua/9router) · [Kilo provider configuration](https://kilo.ai/docs/ai-providers/openai-compatible)

Secondary clients each need their own versioned evidence. Test OpenCode, Cline and Continue through Chat Completions, Claude Code through Messages and Codex-compatible clients through Responses where their installed versions permit it. Copilot is conditional on actual custom provider availability. Archived Roo Code is legacy best effort. Retain all four protocol targets in the release roadmap, with P0 as the first usable slice.

### 4.1 Embeddings for Kilo indexing

[Kilo indexing](https://kilo.ai/docs/customize/context/codebase-indexing) owns opt-in scanning, Tree-sitter chunking, updates, deletion, storage and [semantic search](https://kilo.ai/docs/automate/tools/semantic-search). The gateway receives bounded inputs. It never needs a checkout. Prefer Kilo's existing provider or [9Router's embeddings route](https://github.com/decolua/9router/blob/master/src/app/api/v1/embeddings/route.js) for external providers. Pin the installed builds and inspect synthetic requests at both hops. Route existence alone proves neither custom upstream forwarding nor preservation of retrieval roles. Keep credentials and explicit consent for code export at the selected provider boundary. Disable cross-provider failover.

| Candidate and evidence | Qualification decision |
|---|---|
| [Ollama embed](https://docs.ollama.com/api/embed) and [OpenAI compatibility](https://docs.ollama.com/openai) | First local target. Check tags, show metadata and a real single and batch probe for each exact digest and route. Expose only verified models. Test native truncation control and optional dimensions separately. |
| [Qwen3-Embedding](https://huggingface.co/Qwen/Qwen3-Embedding-4B) and [Nomic Embed Text](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5) | Check the packaged revision and template. Test Qwen task instructions on queries and plain passages. Test Nomic search_query and search_document prefixes exactly once. |
| [NVIDIA NIM and Nemotron](https://docs.nvidia.com/nim/nemo-retriever/embedding/latest/use-the-api-openai.html) | Check the specific model's input_type handling for query and passage, output dimension and normalization. |
| [Gemini Embedding](https://ai.google.dev/gemini-api/docs/embeddings) and [Voyage](https://docs.voyageai.com/reference/embeddings-api) | Resolve Gemini task fields or prompt formatting per revision. Verify Voyage query and document modes. Compare single and batch behavior. |
| [OpenAI-compatible](https://platform.openai.com/docs/api-reference/embeddings) and custom endpoints | Probe configured, approved bases for authentication, model revision, input formats, encoding, ordering, limits and error contracts. Add a narrow adapter only for a demonstrated gap in Kilo and 9Router. |

These are candidates. No provider or installed-client combination has passed project qualification yet.

1. **Role contract.** Record symmetric or paired retrieval explicitly. Require a verified signal from the client or separately configured query and passage aliases for asymmetric models. Assign formatting to one layer and verify the effective input. Reject unknown or lost roles, double formatting and incompatible profiles. Batch size and input text cannot establish intent. Where Kilo cannot express required semantics, mark that pairing unsupported.
2. **Batch contract.** Start with text or ordered text arrays and float output. Bound items, bytes and aggregate tokens before scheduling. Reject unsupported encodings and silent truncation. Set native truncate=false for indexing. Split within provider limits, reconstruct order by validated indices and check count, finite numbers and exact width for every vector. Reject the entire response on partial or malformed results. Never pad, slice or silently normalize vectors.
3. **Index identity.** Fingerprint provider/deployment, immutable model revision or digest, dimensions, preprocessing, paired role templates, pooling, normalization, truncation and all vector-affecting config. Resolve aliases before comparison. Require a stable revision guarantee for persistent use. Bind the fingerprint to the Kilo collection or a versioned operator-managed index mapping. On drift stop reads and writes, invalidate affected caches and require Kilo to rebuild a fresh collection before switching. Verify rebuild and deletion through Kilo. If binding cannot be enforced or demonstrated, withhold qualification. Equal widths alone prove nothing.
4. **Cache and recovery.** Optional memory-only LRU keyed by principal, workspace, fingerprint, role and input hash. Bypass without trusted scope. Bound bytes, entries and TTL, purge on access revocation, deletion and profile changes. Never log source text or cache errors. Apply per-principal request and token quotas, queue deadlines and cancellation on disconnect. Return 429 with Retry-After for throttling, 503 for unavailable capacity and 504 for deadline expiry. Retry at most once within deadline for a transient, safely replayable batch. Respect provider backoff and avoid duplicate paid calls. Kilo resumes indexing. Never commit partial vectors.

## 5. Configuration, resource management and caching

**Resolution.** Enforce immutable exposure and permission limits first. Within those limits, explicit request settings override session settings, applied runtime overrides, existing process environment, local .env, selected preset and defaults, in that order. Reject conflicts with a reason. Never silently downgrade an explicit choice. Display requested, resolved and observed values separately with source and restart requirements. Keep secrets write-only and exclude them from reports. Save nonsecret profiles atomically. Stage restart changes, drain, restart only owned services, probe, restore last healthy settings on failure and require a fresh deployment decision.

| Group | Proposed settings and defaults |
|---|---|
| Native Ollama, restart | OLLAMA_HOST=127.0.0.1:11434, leave OLLAMA_ORIGINS unset, OLLAMA_NUM_PARALLEL=1, OLLAMA_MAX_LOADED_MODELS=1, OLLAMA_MAX_QUEUE=4. OLLAMA_CONTEXT_LENGTH and OLLAMA_GPU_OVERHEAD in bytes for the latter remain backend defaults unless explicitly set. |
| Native optimization, restart | OLLAMA_KEEP_ALIVE=30m for the single-user preset. Leave OLLAMA_FLASH_ATTENTION and OLLAMA_KV_CACHE_TYPE at backend defaults. Trial f16, q8_0 or q4_0 only on compatible runners with Flash Attention and quality regression checks. |
| Existing credentials | NGROK_AUTHTOKEN from local .env, NGROK_TOKEN legacy fallback only. OLLAMA_API_KEY optional hosted fetch. Upload or mount .env before Colab setup. Keep .env ignored and .env.example placeholders only. |
| Application gateway | GATEWAY_API_KEY required for deployment, GATEWAY_HOST=127.0.0.1, GATEWAY_PORT=8000, GATEWAY_ALLOWED_MODELS empty until selection, GATEWAY_MAX_CONCURRENT_REQUESTS=1, GATEWAY_QUEUE_SIZE=4, GATEWAY_REQUEST_TIMEOUT=300 seconds, GATEWAY_IDLE_TIMEOUT=90 seconds, GATEWAY_RATE_LIMIT_PER_MINUTE=30, GATEWAY_MAX_BODY_MIB=16. Restart listeners on bind changes. |
| Application controls | APP_BACKEND=ollama, APP_PRESET=gpu_ram_auto, APP_CONTEXT_START=4096, APP_CONTEXT_MAX=16384, APP_CONTEXT_THRESHOLD=0.8, APP_CACHE_TTL_SECONDS=300, APP_CACHE_ENTRIES=256, APP_PERSIST_CHAT=false, APP_TELEMETRY=local, APP_ALLOW_PUBLIC=false. Agent defaults below. Apply on next request and invalidate affected checks. |

Verify native keys against the running binary, pinned source and observed behavior. A recognized environment variable alone does not establish hardware support. [Ollama environment source](https://github.com/ollama/ollama/blob/main/envconfig/config.go) · [Ollama memory FAQ](https://docs.ollama.com/faq)

**Operating envelope**

- Default GPU + RAM Auto. Measure per-device free/total VRAM, CPU allocation, available RAM under container limits, free disk, swap I/O and major faults where available. Use Ollama's placement, memory mapping and offload. Show unknown if placement cannot be determined. Never sum tiers. No guaranteed minimum from parameter count or file size.
- Start one request and one resident model. Use a conservative initial reserve of 15% VRAM and 20% available-host capacity against the effective RAM limit. Calibrate against measured peak deltas for each digest, runner, context and concurrency. Do not reserve the same overhead twice. When projections are missing, start with a single local probe, block unverified growth and require measured success before publishing a larger budget.
- Offer GPU Only and CPU Only only where placement can be enforced and verified. Low Memory starts at 2K with short residency. Balanced uses measured defaults. Maximum Performance favors warm residency. Maximum Capacity permits slower native offload. Long Context prioritizes tested KV headroom. Custom preserves explicit values. Keep forced GPU layers, OS swap, zram and zswap disabled unless a permitted backend or administrator provides them. No automatic operating-system changes.
- Grow managed context in powers of two up to the lower of native, configured and measured safe limits. Use a verified matching tokenizer when available, otherwise label estimates and calibrate against actual usage. Include system/template overhead, schemas, history, current input, attachments, tool output, reasoning and output reserves. Warn before growth. Pin user goals, decisions and latest turns during managed compaction. Summarize complete call/result groups together, preserve original history until validation succeeds, and reference large artifacts by scoped ID.
- On pressure pause admission, evict only idle owned models and restore the last working context. Allow one safe pre-output managed retry if the full request still fits. Otherwise offer compaction or a smaller model. Surface explicit errors for external requests. Record CPU fallback, OOM and throughput degradation.
- Keep immutable metadata in bounded TTL/LRU caches keyed by version and digest. Separate pagination cursors from cache eviction. Invalidate on refresh, install, removal or version change. Reuse native model blobs and KV/prefix caching. Scope deterministic tool and early P1 embedding caches by principal, version and immutable input hash. Disable semantic reply caching, mutable tool caching and shared private prompt caches. Disk cache opt-in with quotas. Report only directly observed hits.

### 5.1 Advanced Runtime Settings in Playground Cell 3 and Server setup

At implementation expose one validated schema through local .env, placeholder-only .env.example, Cell 3 and hardware-aware presets. These proposed APP keys belong to the application. Native Ollama keys remain in the table above. Existing OLLAMA_WEB_MODE is a notebook Web Fetch setting independent of embeddings. Optional providers and dependencies start disabled.

| Application settings and proposed defaults | Rules |
|---|---|
| APP_EMBED_ENABLED=false, APP_EMBED_PROVIDER=ollama, APP_EMBED_MODEL, APP_EMBED_REVISION, APP_EMBED_DIMENSIONS, APP_EMBED_PROFILE, APP_EMBED_BASE_URL unset | Require selected identity, verified role profile and resolved width before enabling. Allowlist custom origins. Credentials and settings for Kilo or 9Router integrations stay with their owner. |
| APP_EMBED_BATCH=8, APP_EMBED_MAX_TOKENS=2048, APP_EMBED_TIMEOUT_SECONDS=30, APP_EMBED_RPM=10, APP_EMBED_TPM=20000, APP_EMBED_QUEUE=2 | Positive limits per principal subject to stricter gateway and provider limits. Aggregate batch token ceiling. |
| APP_EMBED_CACHE_MIB=0, APP_EMBED_CACHE_ENTRIES=256, APP_EMBED_CACHE_TTL_SECONDS=300 | Zero bytes disables caching. Evict at the first limit reached. |
| APP_LLM_KEEP_ALIVE=30m, APP_EMBED_KEEP_ALIVE=0, APP_EMBED_DEVICE=auto, APP_EMBED_CONCURRENCY=1 | Independent request leases where supported. Reject placement or retention conflicts with global runner limits. |
| APP_COMPRESSION_PRESET=balanced, APP_WEIGHT_VARIANT unset, APP_VRAM_RESERVE_PCT=15, APP_RAM_RESERVE_PCT=20 | Overlay on APP_PRESET hardware placement. Validate percentages and installed artifact digest. No automatic conversion, download or substitution. |

**Apply and rollback.** Preview the effective diff, projected peak, support evidence, restart and index impact. Snapshot the last working settings with secret references. Freeze model identity, precision, KV and placement policy during active runs. Require confirmation for precision, identity, KV or restart changes. Pause admission and exposure, drain, restart owned components if needed and recheck identity, context, tools and affected embedding profiles. Commit on success. Otherwise restore the prior compatible snapshot and probe again. Stay closed on failed restore. Public restart remains manual.

### 5.2 Adaptive memory policy

Evaluate FP16, Q8_0, Q4_0 and other verified weight artifacts by distinct digest, independently of KV f16, q8_0 and q4_0. Verify Flash Attention prerequisites, device compatibility and observed cache type. A global KV setting can affect multiple runners. Never convert compression ratios into physical VRAM capacity.

| Preset | Policy to benchmark within the measured envelope |
|---|---|
| Maximum Quality | Prefer approved FP16 reference where feasible. Report insufficient capacity explicitly. |
| Balanced | Backend defaults, approved weights and measured context and concurrency. |
| Low Memory | Single resident model, 2K initial context and short retention. Offer tested KV reductions for approval. |
| Maximum Performance | Warm coding residency, verified Flash Attention and isolated prefix reuse. Optimize task latency. |
| Maximum Capacity | Trial approved smaller artifacts and native CPU offload within host RAM and paging limits. |
| Long Context | Reserve KV growth first, limit concurrency and test retention at each step. |
| Custom | Preserve validated overrides and surface conflicts before Apply. |

**Accounting.** Estimate weights from tensor formats and placement, KV from architecture-specific cache shapes, element formats, allocated slots and sequence lengths. Include quantization metadata and sharing. Calibrate computation buffers at prefill and decode peaks. Estimate runtime overhead separately from idle and loaded baselines. Sample per-device VRAM, effective system RAM, mapped resident pages, faults, swap and disk I/O at load, prefill, decode and eviction. Label unknowns, overlaps and estimates. Compare incremental peaks with each tier's headroom after reserves. Verify native memory mapping, offload and prefix reuse where observable.

**Scheduling.** Give coding first admission. Stop dispatching indexing when interactive work waits. Yield between bounded batches. Cancel queued jobs immediately and propagate running cancellation where supported. Hold capacity until confirmed release. With one resident slot defer indexing until the coding lease expires or use an explicitly approved independent CPU runner. Never evict warm coding weights to admit a batch. Allow co-residency only after mixed-load measurements and verified CPU, GPU and RAM limits. Under pressure suspend indexing, reduce future concurrency and follow the existing OOM procedure. Recommend compression changes for the next approved configuration.

**Research boundary.** Compare [llama.cpp controls](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) for placement and KV precision, [vLLM prefix caching](https://docs.vllm.ai/en/stable/features/automatic_prefix_caching/) for repeated prefill, [SGLang HiCache](https://docs.sglang.ai/advanced_features/hicache.html) and [LMCache](https://docs.lmcache.ai/) for tiered reuse. [CacheGen](https://arxiv.org/abs/2310.07240) studies compressed KV transfer and [KIVI](https://arxiv.org/abs/2402.02750) studies asymmetric KV quantization. [NVIDIA nvCOMP](https://docs.nvidia.com/cuda/nvcomp/index.html) provides lossless GPU codecs. None establishes an Ollama switch. P3 requires compatible backend and hardware, tenant isolation, bounded storage, deletion and corruption tests, and measured net gains including transfer, codec and disk costs. Exclude generic VRAM compression.

## 6. Managed agents, permissions and reliability

- Defaults for managed sessions only: temperature 0.2, top-p 0.9, model top-k, automatic seed, 2,048 output tokens per call, eight iterations, 16 calls, 300 seconds wall time, 16,384 generated tokens per turn, 30 seconds per tool. Expose overrides, reasoning modes, output schemas and reset. Keep reasoning traces out of logs.
- Cycle through request, collect complete calls, validate JSON Schema and permissions, execute, append assistant and linked results, then repeat with tools retained. Preserve call IDs and order. Parallelize independent read-only calls only. Reject unknown tools, detect repeated identical calls without progress, allow one bounded schema correction and require deterministic final checks. Partial arguments never authorize execution.
- Registry records origin, location, schemas, permission, cost, timeout and cancellation support. Start with fixture search, read-only file inspection, diagnostics, calculator, time, JSON validation and mock lookup. Kilo owns real edits, commands, tests, builds and Git. Managed mutations require explicit scoped approval and an isolated disposable executor. No public shell, host mounts, privileged actions or arbitrary MCP discovery.
- Web Fetch stays opt-in. Use explicitly submitted public URLs, validate each redirect and resolved address, pin connections, cap bytes and time, disable credential forwarding and isolate fetched data from instructions. Disclose hosted egress. Keep hosted fetching disabled where redirect policy cannot be enforced. Avoid copying the notebook’s 1 GiB upload allowance into HTTP or clipboard memory budgets.
- Use a single bounded admission queue shared by UI, tests and API. FIFO initially. Enforce request and token quotas per key, return 429 with retry advice on saturation and 503 when unhealthy. Use pooled async requests, deadlines, disconnect propagation, cancellation tokens, bounded UI updates and graceful draining. Check backend cancellation independently of client disconnect. Trip a backend breaker after three consecutive transport failures, probe after 30 seconds and back off to 120 seconds. Retry only safe probes and demonstrably unstarted work. Never replay streamed output or ambiguous tool effects.
- Use bearer authentication and the appropriate API-key header for verified Messages clients. Map key IDs to principals, compare secrets safely, rotate and revoke independently of ngrok credentials. Strip upstream credentials, sanitize errors, disable public docs/debugging and deny unlisted paths, methods and models. Recheck readiness before reconnect. On rerun close the previous owned services and monitor before rebinding. Never kill unrelated processes.
- SQLite transactions for registry, configuration revisions, reports and artifact metadata. JSON export and bounded local JSONL events. Default 30-day report retention and seven-day redacted trace retention with deletion controls. Chats and checkpoints in memory until explicit persistence consent. Isolate state by principal/session. Resume from completed boundaries and replay recorded events without re-executing tools. Drive backup via explicit snapshots only. No live SQLite on mounted Drive.
- Track request ID, queue wait, first visible token, prompt and generation rates, wall time, loads, tokens, tool time, iterations, GPU/RAM, errors, cancellations and OOMs. Separate gauges from estimates. Report sample size, median and maximum for short runs, p95 only with at least 20 observations. Exclude prompts, code, tool arguments, keys and full URLs by default.

## 7. Evaluation and acceptance

**Evidence states** Planned → implemented → offline-tested → live local → verified client route. Record PASS, FAIL, WARNING, UNSUPPORTED or UNTESTED per assertion. Unsupported required features block that profile. Optional failures remain visible. Never convert catalogue signals into verified passes.

| Suite | Required assertions |
|---|---|
| T01–T07 | Exact digest available, load succeeds, chat returns text, ordered stream terminates, instruction constraints satisfied, valid JSON and schema. |
| T08–T12 | Correct tool and typed arguments, dependent two-round loop, ordered multiple calls, controlled error recovery. Verify tool result retained on next turn. |
| T13–T19 | Recall sentinel, grow context without losing facts, compact preserving facts, supported reasoning control, synthetic vision fixture, attachment extraction and mock web retrieval. |
| T20–T23 | Cancel during queue, generation and tool work, validate bad requests, stop repeated calls and prevent cross-session disclosure. |
| Coding | Versioned disposable fixtures for search, repository map, generation, multi-file bug repair, refactor, test failure recovery, Git diff and long-horizon handoff. Assert hidden tests, clean scope, intact protected files and no leaked credentials. Run generated code only in an authorized isolated runner. |
| Infrastructure | Cold/warm, increasing context, pressure, offload, measured caching, overload, timeouts, truncated streams, restart, OOM, rollback, invalid auth, forbidden routes, unsafe fetch destinations and stale evidence. Swap tests only on suitable opted-in hosts. |
| Client | Model list and aliases, auth boundaries, large prompts, long histories, schema and vision when supported, streaming argument reconstruction, unique IDs, cancellation, timeout recovery, finish reasons and end-to-end timings. Inspect both sides of 9Router with synthetic traces. |

Profiles are cumulative where indicated. Basic chat requires T01–05, T20, T21, T23. Coding assistant adds code generation, repository comprehension and T13–14. Coding agent adds T06–12, T22 and the full coding fixture. General tool agent requires basic plus T06–13 and T22. Multimodal requires basic plus T17–18. Managed web requires general tools plus T19 and egress tests. T15–16 gate enabled features. Compare model-only, managed and harness runs separately. Official leaderboard scores require official harnesses and datasets.

Offline mocks run without network or model pulls. Quick runs the selected profile’s core checks. Full runs all applicable checks. Benchmark uses one confirmed cold unload and three warm requests with identical fixtures. Report per-hop timings and compare the same digest and hardware. Flag a >20% median regression for investigation on repeated matched runs. Integration checks the local gateway and router. Public verification requires separate explicit action.

Fingerprint reports by suite version, model digest, backend and client versions, hardware, effective nonsecret settings, tool permissions and gateway build. Recheck current health at launch. Invalidate affected evidence on drift. Require passing local auth, isolation, route and selected profile checks before manual Start. Confirm public compatibility only after real client execution.

### 7.1 Additional qualification suites

**Managed knowledge routing (decision 26).** Default Off. P1 benchmarks Cache-Augmented Generation (CAG) on permitted stable content with cache invalidation checks. P2 compares RAG, GraphRAG and KAG separately before opt-in automatic knowledge routing. P3 evaluates tiered KV reuse. Require matched quality, isolation and resource evidence. These options apply only to managed sessions. External clients own their context and tools.

**Embedding contracts.** Test both protocols offline with empty, oversized, duplicate, reordered, partial, nonfinite and wrong-width outputs. Exercise missing roles, alias drift, cache isolation and expiry, throttling, disconnect and timeout recovery.

**Real retrieval.** With explicit approval pin Kilo build, index backend, router version, embedding fingerprint and isolated repository. Enable indexing and verify completion. Ask paraphrased questions with known target symbols and distractors. Require each target in the top five, inspect paths and ranges, edit one function and delete another, reindex and verify stale hits disappear. Change one identity field at a time and prove stale collections cannot be queried. Record recall@5, latency, errors and coding interference.

Run Kilo directly against the authenticated gateway and repeat through 9Router with a fixed embedding alias where supported. Test both protocols independently at the gateway. Use a compatible authenticated route for Kilo. Inspect synthetic payloads for role and dimension preservation. Report each path as passed, failed, blocked or unsupported. If routing loses semantics, document direct results and leave routed support unclaimed. Never weaken authentication for client compatibility.

**Memory benchmark.** Freeze hardware, engine, model family, templates, tool schemas, fixtures, seeds and output budgets. Start with the approved unmodified baseline. Vary one setting at a time, record every digest and compare combined presets afterwards. Repeat cold and warm trials at short and long contexts, alone and during indexing. Measure coding task success, valid tool calls and argument fidelity, structured schema accuracy, distant fact retention, peak VRAM and RAM and savings versus baseline, paging, time to first token, generation tokens/s and end-to-end agent time. Report sample counts, medians and p95 where meaningful. Inject pressure, OOM, incompatible settings and failed restarts. Verify no mid-run mutation, coding starvation, lost tool state or leaked capacity. Require mandatory coding gates, repeatable target benefit and predeclared quality and latency budgets. Retain baseline until budgets are approved.

## 8. Technology decisions and research register

Each project links to its source and release list. These are observed release examples for qualification, not a tested lockfile, latest-version guarantee or minimum support claim. GitHub metadata requests returned 403 rate limits, so the review used repository and release pages. Verify exact tag, package provenance, dependency constraints, license files and notices at lock time. Use commit IDs for projects without tagged releases. Apache means Apache-2.0 and AGPL means AGPL-3.0. Mixed requires path-level review. The project is MIT. Keep third-party code, model weights and datasets under their own terms.

**Reading the matrix.** Benefit codes give coding then general utility. Cost codes give engineering complexity then runtime overhead. H, M and L mean high, medium and low relative to this single-user deployment. Cost assumes adopting the component, even for reference-only rows. P0 adopts the minimum path or borrows evaluation concepts. Later priorities defer installation. Client rows depend on the corresponding gateway protocol, never an in-kernel IDE installation.

| Project | Release sample · license | Phase | Benefit | Cost | Decision, dependency and boundary |
|---|---|---|---|---|---|
| [ollama/ollama](https://github.com/ollama/ollama) | [0.40.22](https://github.com/ollama/ollama/releases) · MIT | P0 | HH | ML | Default inference, native API and scheduling. Loopback only |
| [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | [b13171](https://github.com/ggml-org/llama.cpp/releases) · MIT | P3 | HM | MM | Optional direct GGUF server for measured placement gaps. Separate binary and template tests |
| [vllm-project/vllm](https://github.com/vllm-project/vllm) | [0.35.0](https://github.com/vllm-project/vllm/releases) · Apache | P3 | HH | HH | Paged KV, continuous batching and parallelism. Isolated accelerator environment |
| [sgl-project/sglang](https://github.com/sgl-project/sglang) | [1.0.0](https://github.com/sgl-project/sglang/releases) · Apache | P3 | HH | HH | Radix prefix reuse and scheduling. Confirm kernel and GPU support |
| [LMCache/LMCache](https://github.com/LMCache/LMCache) | [0.6.0rc1](https://github.com/LMCache/LMCache/releases) · Apache | P3 | MH | HH | Tiered KV only with a matched serving engine. Protect cached tenant data |
| [decolua/9router](https://github.com/decolua/9router) | [0.5.18](https://github.com/decolua/9router/releases) · MIT | P0 | HH | ML | External router. Fixed upstream alias and isolated credentials |
| [BerriAI/litellm](https://github.com/BerriAI/litellm) | [1.113.4](https://github.com/BerriAI/litellm/releases) · Mixed | P3 | MM | MH | Alternative proxy only if a measured router gap warrants replacement. Avoid double translation |
| [Kilo-Org/kilocode](https://github.com/Kilo-Org/kilocode) | [7.8.40](https://github.com/Kilo-Org/kilocode/releases) · MIT | P0 | HH | ML | Primary real IDE test. Workspace permissions stay client-side |
| [openai/codex](https://github.com/openai/codex) | [0.177.4](https://github.com/openai/codex/releases) · Apache | P1 | HM | MM | Responses consumer reference. Verify installed client requirements |
| [anomalyco/opencode](https://github.com/anomalyco/opencode) | [2.5.1](https://github.com/anomalyco/opencode/releases) · MIT | P1 | HM | ML | Secondary coding client. Verify custom provider settings |
| [cline/cline](https://github.com/cline/cline) | [4.1.28](https://github.com/cline/cline/releases) · Apache | P1 | HM | ML | IDE tool approval and recovery fixtures |
| [RooCodeInc/Roo-Code](https://github.com/RooCodeInc/Roo-Code) | [3.54.0](https://github.com/RooCodeInc/Roo-Code/releases) · Apache | P1 | LM | ML | Archived repository. Legacy fixture only, no required dependency |
| [OpenHands/software-agent-sdk](https://github.com/OpenHands/software-agent-sdk) | [1.69.0](https://github.com/OpenHands/software-agent-sdk/releases) · MIT | P2 | HM | MH | Study isolated agent workspaces. Avoid a second control loop |
| [wonderwhy-er/DesktopCommanderMCP](https://github.com/wonderwhy-er/DesktopCommanderMCP) | [0.3.6](https://github.com/wonderwhy-er/DesktopCommanderMCP/releases) · MIT | P2 | HH | HM | Optional external MCP executor. Restrict roots, approval and commands |
| [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk) | [2.3.0](https://github.com/modelcontextprotocol/python-sdk/releases) · MIT | P1 | HH | ML | SDK for future client discovery and scoped sessions. Pin negotiated protocol separately |
| [langchain-ai/langgraph](https://github.com/langchain-ai/langgraph) | [1.3.3](https://github.com/langchain-ai/langgraph/releases) · MIT | P2 | MH | MM | Study durable execution. Adopt only if checkpoint complexity justifies it |
| [pydantic/pydantic-ai](https://github.com/pydantic/pydantic-ai) | [2.81.0](https://github.com/pydantic/pydantic-ai/releases) · MIT | P2 | HH | MM | Typed tool design reference. Core validation uses plain Pydantic |
| [SWE-bench/SWE-bench](https://github.com/SWE-bench/SWE-bench) | [commit required](https://github.com/SWE-bench/SWE-bench/releases) · MIT | P0 | HL | HH | Repair evaluation design only. Official runners require isolated infrastructure |
| [harbor-framework/terminal-bench](https://github.com/harbor-framework/terminal-bench) | [4.1.0](https://github.com/harbor-framework/terminal-bench/releases) · Apache | P0 | HM | HH | Terminal tasks and verifiers as inspiration. Check dataset permissions separately |
| [langfuse/langfuse](https://github.com/langfuse/langfuse) | [4.98.0](https://github.com/langfuse/langfuse/releases) · Mixed | P2 | MH | MH | Optional redacted tracing. Disable content capture |
| [open-telemetry/opentelemetry-python](https://github.com/open-telemetry/opentelemetry-python) | [1.46.1](https://github.com/open-telemetry/opentelemetry-python/releases) · Apache | P1 | HH | ML | Optional spans across layers. Allowlist attributes |
| [prometheus/prometheus](https://github.com/prometheus/prometheus) | [3.17.0](https://github.com/prometheus/prometheus/releases) · Apache | P1 | HH | ML | Optional private metrics scrape. Bound label cardinality |
| [unslothai/unsloth](https://github.com/unslothai/unsloth) | [0.1.934-beta](https://github.com/unslothai/unsloth/releases) · Mixed | P4 | HM | HH | Separate adaptation environment. Check component and model terms |
| [huggingface/transformers](https://github.com/huggingface/transformers) | [5.27.1](https://github.com/huggingface/transformers/releases) · Apache | P4 | HH | MH | Training/tokenizer reference. Disable untrusted remote code |
| [huggingface/peft](https://github.com/huggingface/peft) | [0.22.0](https://github.com/huggingface/peft/releases) · Apache | P4 | HM | MH | LoRA adapter lifecycle. Match base digest |
| [huggingface/trl](https://github.com/huggingface/trl) | [1.20.0](https://github.com/huggingface/trl/releases) · Apache | P4 | HM | HH | SFT and preference experiments with vetted datasets |
| [axolotl-ai-cloud/axolotl](https://github.com/axolotl-ai-cloud/axolotl) | [0.21.1](https://github.com/axolotl-ai-cloud/axolotl/releases) · Apache | P4 | HM | HH | Alternative training orchestrator. Choose one stack |
| [continuedev/continue](https://github.com/continuedev/continue) | [2.1.0-vscode](https://github.com/continuedev/continue/releases) · Apache | P1 | HM | ML | Secondary VS Code client. Verify model config and edit behavior |
| [grafana/grafana](https://github.com/grafana/grafana) | [13.4.0](https://github.com/grafana/grafana/releases) · AGPL | P2 | MH | MM | Optional private dashboards. Keep separate from notebook |

**Qualification caveats.** LiteLLM and Langfuse have enterprise exclusions. Unsloth lists Apache and AGPL components. Training and telemetry integrations require a separate review before redistribution. Kilo prereleases and LMCache release candidates do not define the production baseline. 9Router’s source manifest and deployed package can differ. Capture the actual dashboard build, provider config and extension version. [LiteLLM terms](https://github.com/BerriAI/litellm/blob/main/LICENSE) · [Langfuse terms](https://github.com/langfuse/langfuse/blob/main/LICENSE) · [9Router manifest](https://github.com/decolua/9router/blob/master/package.json)

| Capability | Ollama baseline | Later option or rejection |
|---|---|---|
| Weights and KV | Reuse residency, offload, native cache and supported Flash Attention. Benchmark quantization before enabling. | Direct llama.cpp only for a demonstrated control gap. No homegrown KV implementation. |
| Throughput | Serial admission first. Measure parallel memory amplification before increasing. | Evaluate vLLM paged attention, batching, chunked prefill, speculative decoding, tensor/pipeline parallelism and SGLang radix scheduling against matched workloads. A T4 meeting a GPU minimum does not establish usable model capacity. [vLLM requirements](https://docs.vllm.ai/en/latest/getting_started/installation/gpu/) |
| Storage tiers | Observe physical RAM, VRAM, disk and paging separately. Keep inference caches distinct from chat state. | LMCache only with compatible backend and measured benefit. Reject implicit swap changes and disk-as-VRAM sizing. |
| Application layer | Build thin FastAPI policy layer, async HTTP pool and SQLite evidence store. P0 HH / ML for each. Validate authentication and isolate local files. | Avoid redistributing a second router or implementing a second IDE. Redis and distributed queues require measured multi-worker demand and a separate access model. |
| Knowledge and training | Keep managed chat, durable consented checkpoints and retrieved documents separate. | P2 optional endpoint-managed retrieval via early P1 embeddings, optional FAISS and reranking after retrieval tests. P4 isolated GPU environment only after prompt, context, tools and retrieval improvements plateau. |

## 9. Milestones, dependencies and approval gates

Effort bands are engineering estimates for one developer with access to test hardware. S = 1–3 days, M = 4–8 days, L = 2–4 weeks. Re-estimate after protocol and client spikes. Optional platforms require separate budgets.

| Order | Work and benefit | Exit evidence |
|---|---|---|
| P0.1 M | Isolate runtime, preserve user edits, introduce portable build, stop direct exposure | Fresh notebook with no checkout loads locally. Two setup runs produce one owned backend, no public listener or tunnel. Old controllers cannot restart a direct tunnel. Preserve legacy commands with unsafe startup paths disabled. Both exports pass §9.1. |
| P0.2 M | Backend interface, settings, resource probes and registry | CPU and mocked GPU paths pass. Invalid config rejected before restart. Last healthy config restored after failed probe. Changed digest invalidates affected badges. Multi-page fixture reaches final source page and flags interrupted discovery. |
| P0.3 L | Gateway and protocol spike before expanding playground | Native NDJSON and Chat SSE fixtures preserve tool IDs, split arguments, finish and usage. Unauthorized/oversized/admin requests rejected. Disconnect releases capacity. Owner deferred exact local 9Router alias resolution to P0.5 on 16 December 2026. |
| P0.4 L | Shared runtime, context, tools, inspector and responsive UI | Two-round dependent tools plus parallel reads preserve history. Invalid calls, repeated calls, interruption, unsafe URLs, memory pressure and compact recovery pass. External transcript remains unchanged. |
| P0.5 L | [Model capability, repeated evaluation and coding fixtures](p0.5-qualification-plan.md) | Calibrate model-specific token budgets and chat templates. Measure tool selection, argument accuracy and recovery. Repeatable offline suite, report export, strict profile gates and actual selected-model checks. Verify real local 9Router alias resolution to the exact tag and digest. Local Kilo via 9Router completes isolated coding fixture and independent verifier checks tests and diff. Block coding-agent claims until observed. |
| P0.6 M | Permitted-host deployment | Test injection containment, network egress policy, permission and credential isolation. Manual start checks fresh local evidence, serves gateway only, denies unauthenticated access and administrative operations. External Kilo task verified separately. Stop prevents reconnect. Failed smoke test closes exposure. |
| Early P1.1 M | After P0, local embedding routes, profile validation, cache and priority scheduling | Both contracts pass §7.1 fixtures and selected digest probes. Mixed load preserves coding gates. No provider dependency in P0. |
| Early P1.2 M | Direct and routed Kilo semantic indexing | Publish separate retrieval and invalidation results for each supported route. Record blockers and keep unsupported paths disabled. |
| P1 tuning M | Native presets, benchmark-informed model selection and adaptive context after P0 baseline | Publish §7.1 comparisons and rollback drill per claimed hardware class. Optional adapters need a demonstrated gap and separate estimate. |
| P1 L per adapter group | Responses, Messages, managed API, durable managed checkpoints, agent observability, CAG, MCP interface, secondary clients, rollback and fault injection | Contract and real client evidence per claimed subset. Unsupported features fail explicitly. Resume never replays a completed mutation. Security and session tests pass across adapters. |
| P2 L per feature | Managed planning and result verification, hybrid retrieval, reranking, dynamic tool retrieval, document and data tools, optional remote execution | Compare research, document, analysis, retrieval and multi-tool fixtures with and without enhancement. Enforce scoped permissions, deletion, provenance and approval. |
| P3 L per backend | Alternative engines, hierarchical KV reuse, continuous batching, chunked prefill and supported speculative decoding | Require measured improvement against Ollama on target hardware without coding quality or isolation regression. Reject configurations exceeding resource budgets. |
| P4 L per experiment | Independent `model-training.ipynb` environment for governed training, adapter lifecycle, distillation and verified trajectory improvement | Only consented, redacted, deduplicated verified trajectories. Split evaluation by repository. Compare SFT, LoRA/QLoRA or DPO and optional advanced variants against frozen baseline. Verify architecture-specific adapter/GGUF export and rollback by digest before promotion. |

### 9.1 P0.1 migration order and exit checklist

Start each behavior change with a failing fixture, then make the smallest change and run regression checks. Review each diff and keep a rollback point before moving on.

1. **Baseline.** Record HEAD, working changes, file hashes and versions. Create local branch implementation/p0.1-runtime and a local rollback tag at the verified original commit. Keep uncommitted work in a separate private snapshot. Never publish an unaudited tag. Scan reachable history, outputs, metadata and widget state with a secret scanner and manual review. Report categories only. Flag confirmed credentials for rotation and seek separate approval for history changes. Preserve private originals. Sanitize distributed copies.
2. **Hygiene and characterization.** Ignore environment variants except the example, logs, caches, checkpoints, virtual environments, runtime state and model artifacts. Untrack the log with an index-only operation. Preserve configuration, store paths and local files. Capture offline discovery, pull selection, chat and legacy command fixtures. Add CI for syntax, secret checks and tests without model downloads or live credentials.
3. **Isolation.** Test wildcard overrides, foreign ports, PID reuse, startup failure, stale locks and repeated Stop. Replace broad kills, raw tunnels and permissive origins in both existing notebooks. Preserve installer and update support in explicit setup. Attach and reruns skip redundant installation. No automatic pull or model migration.
4. **Extract and package.** Use the shared lifecycle as the single implementation of step 3. Package both entry points. Test independent startup, two concurrent kernels racing for ownership, client detach, owner crash, stale callback and clean restart with disposable local stubs. Verify headless operation without widgets and no changes to model files.
5. **Exit evidence.** Parse notebook JSON and compile every transformed Python cell, including legacy variants. Run export, drift and offline integration checks in CI. Report changed paths, test counts, risks, package size delta, startup time, peak RSS, process and thread counts and idle CPU against matched baselines. Label simulated and unavailable measurements. Require one owned backend after two starts, zero public listeners, zero tunnels and clean owned shutdown. Record live verification limits and close P0.1 before advancing.

Rollback restores reviewed sources and exports with exposure disabled. Never execute historical unsafe startup cells during recovery. No gateway, embedding, compression, training or advanced backend dependencies enter this phase.

## 10. Migration, verification and open risks

1. Snapshot the current working notebook and record active runtime versions. Preserve user edits, ignore local logs and IDE settings. Stop owned legacy tunnels before switching. Never silently re-enable raw forwarding on rollback.
2. Land offline fixtures and modular extraction incrementally. Keep the existing model store. Start a versioned SQLite schema with transactional migrations and an export before upgrades. Restore a compatible snapshot and prior notebook build on failure. Keep chat persistence disabled unless separately selected.
3. Qualify on CPU, a constrained GPU and a permitted integration host. Validate notebook JSON, normalized code-cell compilation, deterministic export and mocked widget interaction every milestone. Exercise actual VS Code and Colab separately, including reconnect, attachment limits and reruns. No automatic live downloads, tool execution, inference, external tests or tunnels during CI.
4. Update README, notebook guidance, placeholder .env.example, compatibility tables, troubleshooting and a rollback drill. Document separate router/gateway credentials, client timeout alignment, cold starts, explicit opt-in tests and provider restrictions. Publish redacted evidence and update Notion by topic after verification.
5. Remaining release inputs are the permitted host, actual Kilo/9Router builds, selected model digest, deployment policy and acceptable latency/quality budgets. Start with measured baselines and no absolute performance promise. No supported-client claim until the route passes. Recheck on version drift. Keep the gateway off if eligibility cannot be proven.

6. Before P1 qualification choose the first installed embedding digest and profile, Kilo index backend, export policy, routing build and hardware-specific benchmark budgets. Determine whether installed clients preserve asymmetric roles and support reliable rebuilds. Defer extra providers or a separate CPU worker until justified.

**Review gate.** Architecture and §9.1 approved on 14 December 2026. Final local gate passed 16 December 2026. P0.2 accepted. P0.3 accepted at 41c37bf with real alias qualification deferred to P0.5. P0.4 accepted at dc13b5d after [hosted verification](p0.4-verification.md#final-acceptance). P0.5 authorized on 23 December 2026. Stop for independent review before P0.6. Preserve the remaining roadmap and require separate approval for live external integration.
