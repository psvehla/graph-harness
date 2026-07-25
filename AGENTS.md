# AGENTS.md — cross-agent contract

Agent-agnostic. Whether you're **Claude Code, Codex, Cursor, Gemini CLI, or OpenCode**:

- Before building an agent, read [`docs/`](docs/) and model the work as a **graph**, not a single loop.
- Nodes do the work; edges route with explicit authority; typed state flows on edges.
- Recovery is bounded. Runs are replayable. A `passes: true` flip must come through a verifier edge.
- The entrypoint for Claude Code is [`CLAUDE.md`](CLAUDE.md).

See [`README.md`](README.md) for the quickstart and index.
