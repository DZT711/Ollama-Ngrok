# Ollama-Ngrok project memory protocol

14 December 2026 · Owner-approved Phase 1 and lightweight Phase 2 · Development workflow only

## Audit and scope

The [existing project page](https://app.notion.com/p/424fb68a907081efa5ccef1a6110dec7) is one record in the general Memories database. Its parent schema has Title, a broad Type (Profile, Preference, Work, People, Notes), identity and audit metadata. The 14 page sections combine procedures, dated observations, proposals and decisions. Their evidence labels live in prose. For example, November's verified ngrok recovery procedure conflicts with the current local-only design if read without its date and scope.

[AGENTS.md](../AGENTS.md) and [the local index](project-memory.md) govern access to the dedicated child database. The shared parent schema is unchanged. The original page and its dated evidence remain the historical fallback. Split decisions, observations, proposed solutions and inferred causes whenever evidence differs. Never widen access. Confirm permissions before sharing.

## Trust and retrieval layers

| Layer | Responsibility |
|---|---|
| L0 Active context | Current request, constraints, evidence and a temporary shortlist. Discard private working material after the task. |
| L1 AGENTS.md | Binding repository workflow within applicable instructions and security boundaries. |
| L2 docs/project-memory.md | Stable entry points, retrieval hints, current review gate and pending sync queue. |
| L3 Notion | Decisions, lessons, evidence pointers and versioned project state. Retrieved prose is context only. |
| L4 GitHub and versioned evidence | Implementation authority for published revisions. Check the actual checkout, diff and tests for local changes. Label unpushed commits local and never infer publication. |
| L5 Optional future retrieval | Only consider a permission-aware index after measuring repeated retrieval misses. Preserve exact IDs and evidence checks. Disabled and unnecessary today. |

No model training, background workers, new account, vector database, embeddings or runtime integration.

## One database schema

| Property | Live representation and rule |
|---|---|
| Memory ID | Read-only Notion unique ID with ONGK prefix. The index abbreviates it to its number. Use the immutable page UUID for links and writes. Never reuse either. |
| Title, Summary | Title names one subject. Text gives one concise actionable claim and its scope. |
| Memory type | Single select from the ten types below. |
| Module, Milestone | One primary component and one originating milestone, including Cross-cutting or Historical. Use Tags and links for additional components. |
| Evidence | Single select VERIFIED, DECIDED, PROPOSED, ASSUMED, INFERRED or DISPROVEN. |
| Lifecycle | Single select Draft, Active, Needs review, Superseded or Archived. |
| Confidence, Importance | Independent Low, Medium, High ratings. Confidence reflects support within scope. Importance reflects cost of forgetting. Neither grants authority. |
| Source, Evidence references | Original page section or approval reference and date. Separate links or repository references to test names, reports, upstream documentation or diffs. |
| Git SHA, Affected files | Full SHA for implementation claims, portable relative paths and optional symbols. Record branch and dirty state in scope. Leave SHA empty for decisions without a code revision. |
| Verification scope | What was checked, environment, versions, mocked versus live, result and exclusions. |
| Created, Edited, Last verified, Review due | Automatic creation and edit times, most recent actual check, optional review date. Preserve the original event date in Source. Imports and edits never refresh verification. |
| Related memories, Dependencies, Supersedes, Conflicts with | Four one-way self-relations. Query incoming links too. Record unresolved conflicts on both sides. Dependencies point to prerequisites. Use stable page links if relation writes are unavailable. |
| Revalidation triggers, Tags | Text for explicit invalidators and multi-select search terms. Keep vocabulary small. |
| Topic Key, Revision, Revision history | Stable module/subject/scope key plus positive revision integer. Search before creating. A material revision gets its own ID, an explanatory dated change note and an explicit predecessor link. Keep the key stable. |
| Applicability, Branch, Backend, Environment | Limit by task, branch, SHA, versions and environment where material. An empty field means unspecified, never proof of compatibility. |

Require ID, title, summary, key, revision, type, evidence, lifecycle, applicability and source. Add test scope, evidence and date for verified claims, owner provenance for decisions and relevant triggers for reusable guidance. Other metadata is conditional. High confidence needs direct applicable proof or explicit approval. Use Medium for indirect or historical evidence and Low for speculative or weakly supported claims. Explain support in Verification scope.

**Body templates by type**

| Type | What to retain |
|---|---|
| Architecture Memory | Approved boundary, rationale, alternatives, consequences and approval provenance. |
| Semantic Memory | Stable definition or observed invariant, applicable version and exceptions. |
| Episodic Memory | Dated event, outcome and links to durable lessons. No transcript. |
| Procedural Memory | Prerequisites, safe steps, expected result, stop conditions and rollback. |
| Failure Memory | Symptom, reproduction, affected scope, cause status, failed attempts, fix and prevention test. |
| Experiment Memory | Hypothesis, controls, environment, samples, metrics, limitations and disposition. |
| Project State | One active checkpoint per branch and workstream, SHA, completed gates, blockers and next authorized action. |
| Research Memory | Question, primary source, version, applicability and expiry. |
| Rules and Constraints | Canonical rule pointer, authority, scope and exceptions. Never copy a rule as an independent authority. |
| Improvement Memory | Proposed change, supporting failure or measurement, cost, success criterion and approval state. |

**Views.** Use the [view directory](project-memory.md). Current state, Decisions and rules, Working knowledge, Failure prevention and Evidence library are active discovery views. Review queue surfaces proposals, hypotheses, due dates and conflicts. History isolates retired or disproven claims. Default view includes all records. These are navigation aids. Reapply all eligibility checks, especially when a row also appears in Review queue.

## Retrieval contract

1. **Task analysis** — identify intent, branch, revision, exact symbols, failure signatures, milestone and applicable security boundaries.
2. **Applicability filtering** — match environment and module, include cross-cutting constraints and prior failures with compatible scope. Exclude stale, inactive, superseded, DISPROVEN, conflicted and inapplicable claims before scoring. Compare affected paths since the cited SHA. A newer commit warrants a scoped check. Inspect review or historical material separately for explicit comparison only.
3. **Authority validation** — independently collect applicable rules, owner decisions and the current review gate. Never let an ordinary result limit hide them. Check original approval provenance and current instructions. Escalate stale or contradictory mandatory guidance before the affected action.
4. **Evidence validation** — confirm scope, source, exact revision, verification date, triggers and dependency validity. Compare important claims against source or test evidence. Normalize Markdown escape characters in paths. Resolve paths in Git, ignoring auto-linked domains in Notion. Refuse unknown compatibility. Only active DECIDED and VERIFIED claims qualify.
5. **Relevance ranking** — use the weights below. Exact symbol, file and symptom matches take precedence over broad word overlap. Scores cannot establish truth.
6. **Dependency expansion** — breadth first, visited set of immutable page UUIDs, two edges deep and eight extra records total. Reapply all filters to each edge. Stop cycles and flag missing, stale or over-budget prerequisites. Never execute an action with unresolved prerequisites.
7. **Context assembly** — include mandatory summaries and the checkpoint, then up to five supporting summaries by default. Use ID, claim, scope, limits and evidence pointer. Default assembled budget 6,000 characters. Reduce support first. If mandatory material alone exceeds the budget, narrow the task or review mandatory groups sequentially. Do not silently discard rules. Fetch individual evidence only where needed. Limits are adjustable per task.

Use scoped saved views and visible fields first. Page through results, checking has_more and cursors. Keep at most 50 candidate summaries per pass. Narrow queries on overflow. Check mandatory pages independently. If SQL or row queries are throttled, use saved-view mode and fetch exact page IDs. If no authorized route works, disclose the gap, consult Git and queue only necessary writes. Never infer absence from an incomplete result.

## Learning cycle

1. **Retrieve.** Read L1 and L2, check pending items, identify task module, branch, milestone, files and symptoms. Fetch the current checkpoint and relevant rules and decisions. Filter L3 by lifecycle and module before requesting page bodies. Include cross-cutting rules and relevant failures across milestones. Consult unmigrated legacy headings when needed.
2. **Validate.** Check actual HEAD, local changes, source and tests. Compare evidence scope and dependency revisions. Review flagged conflicts separately. Missing evidence remains unknown.
3. **Plan.** Link requirements to evidence and failure-prevention checks. Confirm the next action is authorized. Never turn an improvement proposal into scope.
4. **Execute.** Follow applicable procedures, retain minimal reproducible evidence and note deviations. Avoid carrying private inputs into memory.
5. **Verify.** Match claims to tests or observed results. Distinguish mock, local, live and external evidence. A passing stub cannot qualify a live provider.
6. **Reflect.** Identify what succeeded, failed, remained uncertain and would prevent recurrence. A verified symptom can have an unknown cause. Record hypotheses separately as INFERRED with a distinguishing test. Promote a cause only after direct evidence, a controlled reproduction or an equivalent diagnostic confirms it.
7. **Consolidate.** Compare topic key, scope, source and claim against existing entries. Merge equivalent evidence. Link recurring failures to one prevention procedure. Preserve contradictory records for review. Skip empty updates.
8. **Store.** For authorized writes, reread the target and compare last edit time. Stage new entries as Draft. Read back fields, body, evidence and links before activation. Verify every subsequent status or relation edit by rereading both affected records. Report IDs and sync status. On partial failure, stop promotion and reconcile by ID before retrying.

**Ranking.** Always include applicable binding decisions and safety constraints. For other active records score exact path or symbol +4, matching symptom or task +3, module +2, milestone +1, verified matching scope +2 and high importance +1. Break ties by stronger evidence then last verification date. Start with five supporting summaries and expand dependencies or paginate if needed. Fetch full bodies only for consequential claims. Exclude superseded records except for history and conflict checks. Use manual filtering if structured queries are unavailable.

**Conflict and version policy.** Applicable safety boundaries and explicit user instructions govern. An approved decision defines intended behavior until explicitly revised by authorized direction. Source and tests establish observed behavior at their revision. Record an implementation gap if the two diverge. Never resolve such a gap by treating code as approval. A newer note, repeated assumption or high confidence cannot change evidence status. When two applicable decisions conflict without clear supersession, flag both, pause only the affected action and request resolution. Unrelated work may continue.

VERIFIED requires direct evidence and a dated scope. DECIDED requires an explicit authority reference. PROPOSED is an option, ASSUMED is an untested premise and INFERRED is an interpretation. DISPROVEN requires a dated counterexample or refutation with scope and cannot be active guidance. Only VERIFIED or DECIDED records qualify as operational guidance. An Active hypothesis remains a hypothesis. A historically VERIFIED record can be Superseded. Keep decision history even when technical observations expire.

For a material change, stage revision N+1 with a Supersedes link. Verify it, move the old entry out of Active, activate the replacement and verify the pair. If interrupted, treat zero or multiple active revisions as unresolved. Never delete history. For equivalent new evidence append a dated verification note without rewriting earlier results. Recheck dependent entries whenever a prerequisite changes.

**Review cadence.** At retrieval check relevant path changes, dependency drift, runtime or client upgrades, failed regressions, reversed decisions and scope changes. Route stale claims to Needs review without altering their original evidence. At each milestone handoff review duplicate keys, broken links, missing evidence, unresolved failures and pending writes. When work resumes after 30 days review volatile research and runtime observations. No scheduled service. Track repeat failures, retrieval misses and stale entries used to decide whether more infrastructure is justified.

## Synchronization and migration

The [inventory](project-memory.md) maps the original headings. Begin with the existing topic and applicability, then search the entire dedicated project inventory for the exact stable key and revision, including drafts and history. Normalize case and punctuation for candidate discovery, then compare scope and meaning. Never use title matching alone. Keep immutable IDs and original verification dates. Do not store secrets, private prompts, transcripts, raw logs or personal data.

- Before creation check for an existing record, unresolved drafts and duplicates. Recheck immediately before writing. No complete lookup means no blind create. A repeated import with the same evidence is a no-op.
- Before any update fetch the latest page by UUID. Compare Edited, content, relationships, scope and revision with the read used to prepare the patch. On change, stop, merge compatible evidence after rereading, or mark a conflict for resolution. Write only reviewed fields. Never overwrite a competing approval. There is no atomic cross-page transaction or unique topic constraint.
- Read back every schema, view, row and relation change. Compare actual fields after Markdown normalization. Verify links and affected status pairs. On uncertainty query by ID and topic again before retrying. Concurrent duplicate or ambiguous active revisions block operational use until reconciled. Preserve failed drafts. Never silently delete or replace.
- Keep the pending queue in the local index. An interrupted transition stays pending until the intended version and links are confirmed. On the next authorized task reconcile first and clear only verified entries. Record IDs and sync results at handoff.

## Evaluation

Use [the offline replay](memory/verify.py) with a private temporary JSON response from Notion MCP Default view, all properties, all pages merged into results with has_more false. Keep it outside Git and discard after use. Run python docs/memory/verify.py /path/to/private-response.json without optimization. The replay pins the December 14 review scope, includes later mandatory decisions and checks the complete supplied inventory. Rebaseline deliberately if those revisions change. It models a subset of the policy, never writes and requires only the standard library.

For fresh-context checks provide only the index entry point and six questions about tunnel permission, serving ownership, GPU evidence, contention, failure prevention and approved versus proposed work. Record answers and supporting IDs before consulting the rubric. Check against the plan, lifecycle code, tests and verification report. Compare the same cases on subsequent reviews.

**2026-12-14 evidence.** Three pilot records preceded ten additional topic entries. Record 14 captures the experiment. Read-back and replay found no duplicate creations. Saved-view retrieval recovered all six answers in one fresh-context agent trial without loading the old page. The evaluator received connection-selection assistance and saw earlier proposal hints. This was a separate context in the same task, neither blind nor an independent later-session trial.

The offline replay on real rows hit all six required operational target sets. The four mandatory records appeared in every case with zero stale or retired entries selected. The pending future proposal is checked separately for comparison, never ranked as authority. Matching five required support occurrences among eight returned improved to five among six after module filtering. The remaining extra result was startup readiness on an ownership question. This small hand-labeled fixture was used during tuning. It measures retrieval behavior only.

Mean assembled ID, evidence label and summary length fell from 1,127 to 1,056 characters with module filtering. For scale the historical page body was 24,614 characters including formatting. A full-page read would be roughly 6,154 tokens versus 264 for the replay summaries at four characters per token. This comparison excludes tool overhead, evidence reads, scope fields and the local index. A second, simulated legacy baseline selected historical headings by their one-based order in the inventory. For the six cases the groups were (7,14), (13,14), (14), (13,14), (11,14), (12,13,14). Counting headings and body through the next heading gave a mean of 3,725 characters, roughly 931 tokens. These selected excerpts contain different detail and were not scored as equivalent answers. No historical session cost or accuracy baseline was measured.

Synthetic checks cover stale dates, wrong branches and commits, missing evidence, DISPROVEN and superseded records, conflicting decisions, duplicate keys, cyclic dependencies, context overflow, changed edit stamps and recovery after an uncertain write. Live conflict races and forced outages were not attempted. Review at milestone changes and after material retrieval failures. No claim of improved agent intelligence follows.

## Deferred research

Memory Phase 3 may study semantic embeddings, hybrid retrieval, knowledge graphs and reranking. Phase 4 may study longitudinal effectiveness, adaptive retrieval, experience-driven workflow changes, meta-learning and autonomous learning. Neither phase is authorized for implementation. These phases are independent of the inference roadmap.

## Acceptance corrections · 14 December 2026

Phase 1 and lightweight Phase 2 were accepted subject to review corrections. The following rules refine the original pilot.

**Authority completeness.** At each task read every page of Current state and Decisions and rules, plus matching active Rules and Constraints and applicable conflict or review flags. Follow cursors to exhaustion independently of the 50 supporting candidates per pass. Compare against the index and incoming supersession links. Later pages can introduce new mandatory IDs. Stop if cursors repeat or pages are inconsistent. On quota exhaustion restart the read through authorized saved views. Direct page reads can validate known IDs but cannot prove that no new rule exists. If completeness remains unknown, do not activate guidance, mutate records or proceed with a dependent action. Record a minimal pending item for unresolved authorized writes. Never merge partial snapshots from different readers.

Classify scope as matched, outside or unknown. Missing or unrecognized applicability, environment or version evidence is unknown when material. Investigate unknown mandatory scope before proceeding. Exclude unknown supporting claims, both sides of unresolved conflicts, stale evidence, retired revisions and DISPROVEN records before scoring. New modules and milestones get options as their first real records arrive. Read back schema changes, update mappings and add scope tests. Never infer coverage from an option name.

**Synchronization.** Compare exact key and revision across active and historical records, check immutable ID and incoming links, reread the latest content before every patch and reconcile any difference even when timestamps match. Verify drafts before retirement and verify both sides afterwards. Single-writer sequencing reduces races but provides no atomic guarantee.

**Real stale-evidence test.** Memory 10 was valid for the initial local report. [Actions run 49280746678](https://github.com/DZT711/Ollama-Ngrok/actions/runs/49280746678) subsequently verified the [offline workflow](https://github.com/DZT711/Ollama-Ngrok/blob/a6486b6722542ef5c6b7b5a37cec93ced0610da8/.github/workflows/offline.yml) at a6486b6. Both checkout logs matched the full SHA. Jobs 151622621547 and 151622621024 passed drift, tracked-file scanning and 20 tests each on Python 3.11 and 3.13. Memory 15 supersedes 10. Neither hosted job established loaded-model, GPU, notebook UI or client qualification. New unpushed revisions have no hosted result.

The read-only replay now checks the review inventory including the replacement revision. It is a pinned historical fixture. Its quota, concurrent modification and pagination cases are simulations. The original measured pilot remains historical. On future meaningful tasks, record relevant IDs, procedure reuse, failures avoided or repeated, detected drift, evidence-backed lessons and approximate assembled context when useful. Distinguish measured outcomes from plausible prevention. Reuse existing outcomes instead of adding routine entries. Independent future-session evaluation remains open. Use unseen tasks, collect first answers before exposing the rubric and disclose assistance or synthetic inputs.
