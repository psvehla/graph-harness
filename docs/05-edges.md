# Designing Edges

**An edge is not a jump — it's a policy: who is allowed to hand work to whom, on what condition, and how often.**

Nodes get the glory, but edges are where correctness lives. In a loop, routing is an implicit LLM guess buried in a growing context window. In a graph, routing is an explicit, typed decision you can read, test, and replay. Make edges dumb and legible so the interesting logic stays inspectable.

### Branch on types, not vibes

A conditional edge should switch on a typed result — `status: "blocked"`, `confidence < 0.7`, `diff.files.length == 0` — never on an LLM re-reading prose to decide where to go next. If a branch condition can't be written as a predicate over structured state, your upstream node isn't emitting enough structure. Fix the output contract before you fix the edge.

### Encode authority on the edge

Edges carry trust and authority, not just control flow. The edge from `generator` to `merge` should require that an `evaluator` node signed off; the edge to `deploy` should demand a passing-tests token in state. Put the guardrail on the transition, so an unauthorized node physically cannot reach a privileged one — you don't hope it behaves, you route it so it can't misbehave.

### Bound the retry edge

Back-edges are where loops smuggle themselves back in. Any edge that returns to an earlier node needs an explicit counter and a ceiling in typed state (`attempts`), plus a terminal edge for when it's exhausted — to a human, a dead-letter node, a downgraded path. An unbounded recovery cycle is the single-loop failure mode wearing a graph costume.

### Keep cadence explicit

Edges also encode *when*: fan-out to N workers, gate until a batch completes, throttle a polling node. Name these rather than letting a node decide its own pacing mid-run.

> **In practice:** In CLAUDE.md, forbid subagents from choosing their own next step — require each to end by emitting a typed `{status, next}` result, and route on that field alone.
