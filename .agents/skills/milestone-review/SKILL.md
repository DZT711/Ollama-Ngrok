---
name: milestone-review
description: Use for milestone acceptance, independent source review, regression and differential security review, dependency changes, CI reconciliation and comparing an implementation to approved requirements.
---

# Review by evidence

Read docs/implementation-plan.md §§7 and 9 and the applicable verification report. Establish the exact base, HEAD, branch, staged and unstaged changes. Separate unrelated edits. Review changed behavior and callers before summaries.

- Map each approved criterion to its enforcing symbol, a positive and negative test, evidence revision and remaining gap. Check removed guards, ownership, data exposure, recovery and affected generated notebooks. Compare dependency changes with the prior manifest, upstream license, supported versions, install hooks and applicable advisories. Use approved sources without uploading private code.
- Use GitHub for exact CI checkout, job outcomes and coverage. Use the local runner for current changes. Run PYTHONPATH=src python -m unittest discover -s tests, deterministic export checks and python scripts/scan.py where relevant. Record skipped checks and failures separately.
- Report findings by severity with file locations, impact and reproducible evidence. Separate source inspection, mocked, loopback, live model, GPU and real client results. Successful checks do not authorize the next milestone, a push or deployment. Consolidate material changes through project-memory-learning.
