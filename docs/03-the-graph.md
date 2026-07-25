# The Graph Model

**Stop growing a transcript; start building a structure — nodes do the work, edges route between them, typed state flows along the edges.**

The Agent Loop hands you a transcript: an append-only scroll where every decision is buried in prose and every dependency is implicit. The graph model hands you an artifact instead. Work becomes a DAG you can read, diff, and replay — where routing is a first-class object, not a guess the model makes on turn 47.

### Nodes are the only place work happens
A node is a bounded unit: it takes typed input, does one thing (a tool call, an LLM judgment, a transform), and emits typed output. That's it. No node reasons about "the whole task" — that's the graph's job. This is what kills unbounded recovery loops: a node either produces its output type or fails to a defined edge. It cannot spin forever rationalizing, because it has nowhere to spin *to* except an edge you drew.

### Edges carry authority, not just control flow
An edge isn't a `goto`. It encodes *who trusts whom*: which node may hand work to which, under what condition, at what cadence. A verifier node's edge back to a generator is a trust boundary — the generator can't skip it. Make edges explicit and "who approved this?" becomes a lookup, not an archaeology dig through context.

### Typed state is the contract between nodes
State flows along edges as declared types, not as free-floating conversation. A node can't accidentally read a field three steps upstream that it was never handed. Implicit dependencies — the loop's quiet killer — become impossible to express: if node B needs A's output, there's an edge, or B doesn't get it.

### Every output keeps its provenance
Because state moves along edges, each claim or artifact carries where it came from. When output is wrong, you walk the edges backward to the exact node and input that produced it. The history is immutable and inspectable — a real debugging surface, not a summary you have to trust.

> **In practice:** In CLAUDE.md, define one verifier subagent and a hard rule that any `passes: true` flip must arrive via that subagent's output — one explicit edge, not the main loop's self-assessment.
