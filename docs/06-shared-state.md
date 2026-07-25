# State That Flows on Edges

**Stop pouring everything into one context window; route typed, scoped payloads along edges so each node sees only what it needs.**

The Agent Loop has exactly one memory: an append-only log that every step reads in full. That log is both the state store and the failure point — one 40k-token tool dump evicts the plan, the constraints, and the last three decisions. A graph flips this: state is not a shared pool, it's a payload that travels edge to edge, shaped for the node receiving it.

### Type the payloads, don't dump the log
Give each edge a schema — `{plan, diff, test_results}`, not "the whole conversation so far." A node that writes code doesn't need the CI logs from four steps back; a reviewer node needs the diff and the acceptance criteria, nothing else. Typed edges make missing inputs a loud error instead of a silent context-window gamble.

### Scope kills bloat by construction
When state flows on edges, context size is bounded by what a node actually consumes, not by wall-clock history. A 200-step run no longer means a 200-step prompt. The planner's reasoning never leaks into the formatter's window unless an edge explicitly carries it.

### Diffable state is debuggable state
Every payload crossing an edge is a snapshot you can log, diff, and replay. When output goes wrong, you inspect the exact input that node received — not a 40k-token transcript you have to reverse-engineer. This is the difference between "re-run and pray" and "replay node 7 with the recorded payload."

### Beware the god-object edge
The lazy move is one fat `state` blob passed everywhere — that's just the context window with extra steps. Split payloads by consumer. If two nodes need disjoint fields, give them disjoint edges.

> **In practice:** In CLAUDE.md, define a small typed hand-off block (e.g. `## HANDOFF: {task, files_touched, decisions, open_questions}`) and require every subagent to emit only that — not its full scratch reasoning — so the next agent reads a scoped payload, not a transcript.
