---
name: standalone-notebook-engineering
description: Use for notebook cells, interactive catalogue or chat, Colab portability, generated core drift, standalone exports and preserving legacy manager behavior.
---

# Notebook portability

Consult docs/implementation-plan.md §3 and scripts/build_notebook.py. Locate cells by identity or behavior before editing. Preserve user commands, IDs, outputs hygiene and notebook JSON formatting.

- Edit shared logic in src/ollama_ngrok. Keep UI changes in the appropriate shell. Preserve agent-ready-ollama.ipynb as Playground, widget-free agent-server.ipynb for serving and ollamaNgrokDemo.ipynb for legacy commands. Keep gateway imports optional. Investigate a generated-region hash mismatch before regenerating.
- Keep official catalogue pagination exhaustive and interrupted discovery explicitly partial. Use synthetic data for selection and pulls. Preserve attachments and chat behavior. Keep .env private and document Colab upload or mounting.
- Run python scripts/build_notebook.py after source changes, then repeat with --check. Review diffs and run tests/test_notebooks.py and applicable tests/test_runtime.py via unittest discovery with PYTHONPATH=src. Validate JSON, normalize magics, compile cells and verify exports without repository imports. Use isolated fixtures for execution. Report actual UI checks separately.
