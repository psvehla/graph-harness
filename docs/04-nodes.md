# Designing Nodes

**A node is the smallest chunk of work you can name, type, and re-run without fear — everything else in the graph is routing.**

The loop fails because "the agent" is one giant node that does planning, tool calls, recovery, and judgment in a single opaque pass. Break that open. A node takes typed input, produces typed output, and does exactly one job. If you can't write its signature in a sentence, it's two nodes.

### One job, one node
A node is a specialized agent, a tool call, or a check — not a workflow. "Fetch the PR diff" is a node. "Review the PR and fix it and merge it" is three nodes plus edges. Single-purpose nodes are the unit of retry, the unit of caching, and the unit you'll actually read in a trace. When a node starts needing an internal to-do list, you've rebuilt the loop inside one box.

### Type the boundaries
Inputs and outputs are contracts, not vibes. Declare the shape a node consumes and the shape it emits, and validate at the edge. Typed I/O turns "the agent got confused" into "node C rejected node B's output" — a fixable, locatable failure. It also lets you swap a node's implementation (LLM → deterministic function) without touching its neighbors.

### Idempotent where you can
Prefer nodes that produce the same output for the same input and cause no side effects on re-run. Idempotent nodes are safe to replay, safe to parallelize, and cheap to test. For nodes that must mutate the world (write a file, post a comment), isolate the side effect and make it the *only* thing that node does — never bury a write inside a reasoning step.

### Keep judgment out of the muscle
Separate nodes that *do* from nodes that *decide*. A worker that also chooses whether to continue re-hides the routing logic you were trying to expose on the edges.

> **In practice:** In CLAUDE.md, define each subagent with an explicit input contract and a single output artifact (one file, one JSON blob) — and forbid it from deciding what runs next. Routing lives on edges, not inside the worker.
