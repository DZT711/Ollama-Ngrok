# Development routing

Use the current task and [memory index](project-memory.md) to establish applicability. For a simple question use a direct read. For a significant change choose the smallest useful sequence below. Load only the relevant local SKILL.md and upstream references. Resolve local skill names under .agents/skills/ at the repository root. Use the live session catalogue before assuming any plugin is callable.

| Task or symptom | Start with | Add when needed |
|---|---|---|
| Stale listener, conflicting owner, unexpected store, runtime settings | ollama-runtime-engineering | Systematic debugging and lease tests |
| Gateway authentication, tool fragments, slow clients, disconnect | llm-gateway-engineering | fastapi for framework details, async-python-patterns for task lifetime, runtime skill for shared ownership |
| Widget failure, catalogue pagination, notebook drift or embedded code | standalone-notebook-engineering | Runtime or gateway skill according to changed source |
| Review a diff, CI result, dependency change or milestone | milestone-review | GitHub for jobs and source, security-threat-model for a scoped defensive threat model |
| Contradictory evidence, pending sync, reusable outcomes | project-memory-learning | Notion project views, Git and relevant verification reports |
| Parser or state invariants | property-based-testing | Vary partitions, ordering and failure timing with existing unittest fixtures. Keep minimized counterexamples |

For complex fixes plan against the approved criteria, reproduce with a failing test, investigate the cause, change the smallest responsible component, then review and verify the exact revision. Select one available provider for each stage. Superpowers and SkillQuiver overlap on planning, TDD, review and verification. Use systematic-debugging or diagnose-systematically for failures. Fall back to the evidence-first repository workflow and project tests. Delegate disjoint read-only investigations when beneficial. Assign one writer per file or Notion topic. Reevaluate routing when scope, evidence or availability changes.

Use GitHub for remote revision and job evidence, Notion for project knowledge, Context7 or primary upstream docs for version-specific behavior and the workspace shell for local checks. Use a connected desktop or browser only for an authorized target. Never send private source, prompts, secrets or internal identifiers to discovery or research services. Tool availability does not imply login, permission or evidence of success. If a connector fails, use an authorized alternative, state what is missing and defer only dependent work.

## Discovery and learning

Before significant work compare current skills, connectors and prior relevant outcomes. Use find-skills and skills.sh with generic search terms for missing expertise. Prefer a previously reviewed match for unchanged needs. Compare alternatives beyond the initial repository list. Inspect immutable source, license, recent maintenance, frontmatter, referenced content, scripts, hooks, symlinks, permission changes, network and dependency behavior. Check for installed equivalents and workflow conflicts. Prefer the Codex installer with an exact revision or the supported marketplace. Install only missing, reviewed instruction-only material. Read back, validate, test a representative task and record revisions. Never execute example commands by default. Separate approval is needed for elevated privileges, unreviewed executables, paid services and sensitive external access.

If a gap remains, use skill-creator for a narrow project skill. Test routing from an unnamed request including one negative control. Check real outcomes against the prior workflow before claiming gains. Consolidate significant signals with the existing Notion outcome under the memory protocol. Include failures and fallback, unnecessary context, evidence limits and whether the result came from an independent session. Skip trivial entries. No separate memory store or background automation.

## Milestone selection

Consult [the roadmap](implementation-plan.md) §9 for current authorization. These are candidates only.

| Stage | Selection |
|---|---|
| P0.1–P0.3 | Runtime, standalone export and gateway skills, async, invariant tests, trust boundaries and review |
| P0.4 | Notebook and runtime skills for responsive controls, cancellation and shared context |
| P0.5 | Review and gateway skills. Reassess evaluation and coding-agent integration against actual client versions |
| P0.6 | Review, runtime and gateway skills. Require fresh host eligibility, security checks and manual authorization |
| P1 | Reassess resource optimization and protocol adapters against native baselines. Use measured comparisons |
| P2 | Reassess embedding and retrieval engineering only for approved indexing work |
| P3 | Compare backend-specific and scheduling expertise only when an engine is selected for benchmarking |
| P4 | Reassess data governance, consent, evaluation and training skills before any approved experiment |

## Selection audit · 16 December 2026

A local snapshot found 91 remote plugin install markers and 552 cached SKILL.md files, including bundled material. These counts do not establish activation. This session exposed 67 provider prefixes through Codex Apps plus two account-related MCP namespaces. GitHub and Notion have been used for this project. Context7, Remote Desktop Commander and browser capabilities require target-specific checks. No additional plugin or MCP server was installed.

The user-level additions below were installed via the system Codex skill installer using download mode. They are optional developer guidance and are absent from production and CI requirements. To reproduce a missing skill, supply the repository, exact revision and directory below as --repo, --ref and --path to skill-installer/scripts/install-skill-from-github.py. Inspect again before updating. On another machine, use the local routes and current source if optional skills are unavailable.

| Reviewed source and pin | Directory or decision |
|---|---|
| [FastAPI](https://github.com/fastapi/fastapi/tree/fa942656050bc6f5db4b0191f8edb54cabc8a7af/fastapi/.agents/skills/fastapi) · MIT | fastapi/.agents/skills/fastapi for framework and streaming guidance. Avoid deployment and telemetry examples |
| [wshobson](https://github.com/wshobson/agents/tree/ec7a90c03fcb6a453bf79e14de611b23d04c1c53/plugins/python-development/skills/async-python-patterns) · MIT | plugins/python-development/skills/async-python-patterns for asyncio. Adapt testing examples to unittest |
| [Trail of Bits](https://github.com/trailofbits/skills/tree/c8b882174a4a67ef0ff56ea9eb1f02fd62e764e5/plugins/property-based-testing/skills/property-based-testing) · CC BY-SA 4.0 | plugins/property-based-testing/skills/property-based-testing. Move the rejected top-level effort field into metadata.upstream-effort for Codex validation and retain attribution. No PBT library required for deterministic cases |
| [OpenAI skills](https://github.com/openai/skills/tree/49f948faa9258a0c61caceaf225e179651397431/skills/.curated/security-threat-model) · Apache-2.0 | skills/.curated/security-threat-model for dedicated defensive reviews. Check authorization before creating a report |
| [Vercel Labs](https://github.com/vercel-labs/skills/tree/aa68c188ed117887708f51c7cc051a837e2f955f/skills/find-skills) | Existing lock revision. Global and project instructions matched. No reinstall |
| [Superpowers](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195) · MIT | Reuse cached 7.1.0 or SkillQuiver 2.1.0. Eleven shared skill names. No assumption that cached bytes match upstream HEAD |
| [Jeffallan](https://github.com/Jeffallan/claude-skills/tree/06f89ecb6b66044e720cc2d8c082546ee1c1e038/plugin/skills) · MIT | Python Pro overlaps async guidance. FastAPI Expert adds unrelated database and authentication conventions |
| [OpenAI plugins](https://github.com/openai/plugins/tree/b81fd9eb0c96f5cfa06cab4479560bdec4c52592) | Existing workflow coverage. Plugin-specific terms and integrations need separate review |

The selected directories contained instructions, references and static metadata or assets. No executable hooks or scripts were installed. Examples involving remote HTTP, cloud services or dependency changes remain examples. Skip Trail of Bits differential-review and spec-to-code-compliance for now because their report and agent workflows require additional conventions. The local milestone review covers the relevant checks. Its supply-chain auditor bundles Python tooling and a lockfile. Use reviewed dependency changes and published advisories until a separate tool is justified.

Find Skills and [skills.sh](https://skills.sh/) also surfaced deployment, indexing, evaluation, alternative-engine and training candidates. Defer these to their gates. Search rank carries no authority.

### Routing check

A separate agent given four unnamed scenarios selected gateway, runtime and async for a disconnected tool stream, notebook engineering for incomplete pagination, milestone review and memory with GitHub and Notion for CI drift, and direct reading for a README heading. It reported catalogue visibility. This was an assisted read-only selection exercise. Repeat with unseen tasks after changing descriptions or the session environment.

A temporary property probe replayed tests/test_gateway.py SSE and ND fixtures through protocols.frames at every internal byte boundary. All 365 SSE and 43 NDJSON two-part splits preserved bytes and produced one terminal event. Removing the last 14 bytes from each fixture raised ValueError. No external requests were made by this probe. This measures coverage of two samples. It establishes neither general protocol correctness nor improved agent performance.
