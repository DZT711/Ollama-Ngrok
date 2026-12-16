---
name: ollama-runtime-engineering
description: Use for Ollama process ownership, startup, stale kernels, model store mismatches, adapter leases, settings rollback, local resource probes and capability evidence. Pair with gateway work when a request crosses a runtime generation.
---

# Local runtime

Read the project index and the relevant ownership or resource contract in docs/implementation-plan.md §§2, 3, 5. Check the current code in src/ollama_ngrok/{lifecycle,config,backend,resources}.py before trusting historical behavior.

- Trace the owner, PID identity, listener, generation, backend version and resolved store together. Compare exact tags and digests before diagnosing missing models. An empty inventory alone cannot establish deletion.
- Exercise changes first with disposable loopback ports, temporary HOME and empty storage using tests/test_runtime.py. Verify stale owners, queued and active leases, read-only inspection, Stop, failure recovery and unrelated process survival as applicable. Keep ownership locks out of inference I/O.
- Validate settings before restart. Distinguish host totals, visible container limits, available memory, estimates and actual allocation. Preserve unknowns. Scope qualification to the exact model, template, backend, configuration, options, hardware and suite.
- Use tests/test_config.py and tests/test_platform.py for affected paths. Regenerate embedded modules via standalone-notebook-engineering. Preserve existing stores and credentials. Record the environment, retries, cleanup and evidence limits.
