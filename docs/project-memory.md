# Ollama-Ngrok memory index

[Knowledge database](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff) · [Original project home and historical fallback](https://app.notion.com/p/424fb68a907081efa5ccef1a6110dec7) · [Policy](../AGENTS.md) · [Schema, workflow and evaluation](project-memory-proposal.md)

[Default view](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff?v=436fb68a9070812a8593000c7f4a1ce5) · [Current state](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff?v=436fb68a9070818cbf8a000c943a2864) · [Decisions and rules](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff?v=436fb68a907081a6a353000c575990c1) · [Working knowledge](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff?v=436fb68a90708112892f000c4ad6e4ad) · [Failure prevention](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff?v=436fb68a907081789b33000c9c6edc90) · [Evidence library](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff?v=436fb68a9070812d93f0000c2326f9cd) · [Review queue](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff?v=436fb68a90708128aea0000ce7d56f92) · [History](https://app.notion.com/p/436fb68a9070814fa008f2535d1785ff?v=436fb68a9070815e9908000cd12673ee)

## First read

Select the Main workspace connection. Use Notion MCP query_data_sources in view mode with the view IDs above (view:// followed by the hyphenated UUID). Data source collection://436fb68a-9070-81d5-8f6d-000b3639ba52. Prefer visible fields, fetch individual records by URL for evidence or relations. Read Current state and Decisions and rules before relevant supporting views. Inspect Review queue for matching conflicts only. Default view is the unfiltered inventory for reconciliation. Use the historical record selectively when a topic has no mapping. Never assume a missing view result proves absence.

Route by module and symptom. Lifecycle covers locks, startup and ownership. Server covers deployment. Playground covers catalogue and inventory. Evaluation covers test scope. Policy and Memory cover binding rules. Start with five supporting summaries, depth two, eight unique dependencies and 6,000 characters of assembled summaries. Paginate mandatory rules, decisions and checkpoints to exhaustion before ranking. Unknown applicability requires validation. See the acceptance corrections in the protocol for quota recovery. See the protocol for overflow and authority checks.

[Checkpoint 24](https://app.notion.com/p/438fb68a907081d599d0c8e2bc9198b2) supersedes 18. [P0.1 and P0.2](p0.1-verification.md) accepted. [P0.3](p0.3-verification.md) accepted at 41c37bf after hosted run 49857800905. [Audit 23](https://app.notion.com/p/438fb68a9070813dbe81c781f75aff6e) supersedes 22 and preserves prior failures. [P0.4 managed sessions](p0.4-verification.md) implemented locally at a92e53f. [Source review 25](https://app.notion.com/p/438fb68a907081b1b91cd85746f39cc6) covers 6a885f4 and local corrections 090fc30. [Checkpoint 28](https://app.notion.com/p/43efb68a90708182b772e09324896d41) and [audit 27](https://app.notion.com/p/43efb68a9070815289a9cee80212c8f0) supersede 24 and 25 respectively. Hosted run 49862863705 covers 7b939b2 only. Local 0fdedf1 passed 124 tests.

[P0.4 acceptance 29](https://app.notion.com/p/43ffb68a907081199bc2fabfb0b01683) supersedes 27 after hosted run 50942597788 on dc13b5d. [Roadmap decision 30](https://app.notion.com/p/43ffb68a9070817c9abfc2f5ab20cf7b) complements [managed knowledge routing 26](https://app.notion.com/p/438fb68a9070814e8338fb60eee29ebe). [Checkpoint 31](https://app.notion.com/p/43ffb68a907081f19a32f0401c5d86de) supersedes 28. [P0.5 local evaluation](p0.5-verification.md) at f011ec5 passed 156 offline tests. [Checkpoint 32](https://app.notion.com/p/43ffb68a9070812999f3e1256053dd04) supersedes 31. Hosted 51392950914 covers e33b7e5. Local c56718d passed 169 tests. Only scoped observations and independently reverified exports may count. Check actual occupancy and randomized recall. No live qualification. Stop at independent review before P0.6. [Checkpoint 36](https://app.notion.com/p/443fb68a907081d185d2de1c6bec0e96) supersedes 32. Hosted 51395684746 covers 3fc8673. [L1](p0.5-l1.md) at local 3986fd5 verified loopback preflight only. Follow [change control 35](https://app.notion.com/p/442fb68a907081a5a972de96fe7bd4ea) and [API decision 33](https://app.notion.com/p/442fb68a9070819883c9d5f8768dc803). Test the API directly. Optional client compatibility requires actual client runs. Memory Phase 1 and lightweight Phase 2 accepted. Keep independent unseen evaluation open. Check HEAD and [the plan](implementation-plan.md). No push authorization. Edit [shared modules](../src/ollama_ngrok/), regenerate [Playground](../agent-ready-ollama.ipynb), [Server](../agent-server.ipynb) and [legacy manager](../ollamaNgrokDemo.ipynb). Validate JSON and compile all changed cells, use offline mocks and separately qualify live frontends.

## Migration inventory

Original section → disposition and numeric Memory IDs. Mapped entries cover named claims only. Preserve the entire original page for the remaining detail.

| Original headings | Coverage |
|---|---|
| Secrets | Migrated core restrictions → 4 |
| Runtime setup | Consolidated current ownership and deployment → 1, 5, 6. Installer details pending |
| Agent-model catalogue | Pending |
| Changes and validation | Consolidated constraints and evidence → 4, 9, 10. Historical checks pending |
| Continuous learning | Consolidated → 12, 13 and protocol |
| Catalogue pagination implementation | Pending |
| ngrok tunnel recovery | Conflicting historical guidance resolved → 3 superseded by 5 |
| Chat with downloaded models | Pending |
| Manage models from the catalogue | Pending |
| 2026-12-13 · Notebook and agent handoff | Partial → 1, 5. Other client details pending |
| 2026-12-13 · Master plan review | Partial → 1. Research register stays in Git |
| 2026-12-13 · Master plan refinement | Pending detailed migration. Preserve approved roadmap |
| 2026-12-14 · Architecture review before P0.1 | Consolidated → 1, 6 |
| 2026-12-14 · P0.1 local review | Migrated checkpoint and limits → 2, 8, 9, 10. Review notes retained |
| Dated inventory incident within project history | Observation → 7. Unconfirmed explanation → 11 |

Memory pilot evidence → 14. Hosted CI scope correction → 15 supersedes 10. [Offline runtime run 49280746678](https://github.com/DZT711/Ollama-Ngrok/actions/runs/49280746678) passed on a6486b6 only. IDs 1, 4, 5 and 12 are known decisions, never an exhaustive allowlist. Read current views for additions. Independent unseen-task evaluation is outstanding.

The original inventory incident is within the Master plan review section. The seven filtered views and the complete Default view were read back on 14 December 2026.

## Pending Notion sync

If blocked, use local evidence and mark missing scope. Queue only authorized unresolved writes as UTC date | topic key / ID | operation | evidence pointer | blocker | next verification. Reconcile against latest edits and read back before clearing. No pending items after checkpoint 36.
