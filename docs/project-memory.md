# Ollama-Ngrok project memory

[Ollama-Ngrok configuration rules](https://app.notion.com/p/424fb68a907081efa5ccef1a6110dec7) in the Main workspace is the primary project record. Use Notion MCP to fetch this page directly. Follow the learning workflow in [AGENTS.md](../AGENTS.md).

## Local reference

- The repository root contains [the setup and chat notebook](../agent-ready-ollama.ipynb). Cell 3 handles local setup, Cell 5 manages models and Cell 6 handles chat. Preserve the [interactive manager](../ollamaNgrokDemo.ipynb).
- Check notebook JSON and compile edited cells offline. Use mocked API responses for catalogue, chat and web fetch checks. Verify frontend behavior separately in the target notebook client.
- When Notion is unavailable, consult this index and the current checkout. Use only documented, authorized fallback integrations for this project.
- P0.1 separates [Server](../agent-server.ipynb) from Playground. Edit [shared modules](../src/ollama_ngrok/) and regenerate the notebooks. See [verification and limitations](p0.1-verification.md).

## Pending Notion sync
