# The Loop Is a Scheduler in Disguise

**Every agent loop is a scheduler that runs one unit at a time and picks the next by opaque inference instead of a policy you can read.**

Strip the mystique off the agent loop and you find a scheduler with a queue depth of one. Each turn it selects a single ready action, executes it, folds the result back into context, and re-selects. That framing is not a metaphor — it's the actual control structure, and naming it tells you exactly what to fix.

### One ready unit, always

A scheduler's job is to choose among runnable units. The loop always has many candidates — call this tool, retry that one, ask the user, give up — but it commits to exactly one before considering the rest. There is no parallelism and no lookahead, so independent subtasks that could run concurrently get serialized behind whatever the model happened to pick first.

### The scheduling policy is an LLM call

In a real scheduler the policy is inspectable: priorities, deadlines, fairness. In the loop the policy is a forward pass over an ever-growing prompt. You cannot diff it, unit-test it, or explain why turn 40 chose retry over escalate. The selection logic and the work are fused into the same opaque call, which is why loop bugs are so hard to localize.

### Continuum, not a dichotomy

Loops and graph engines aren't opposites — they're the same machine at different settings. A graph is a scheduler whose ready-set can hold more than one node, whose edges are an explicit routing policy, and whose queue is durable state you can print. Moving from loop to graph doesn't add a new abstraction; it makes the one you already have honest and observable.

### Make the policy a first-class object

The payoff is debuggability: when routing lives on edges instead of inside inference, "why did it do that" becomes a lookup, not a re-run.

> **In practice:** In CLAUDE.md, name the decision points your agent actually faces (retry, escalate, hand off, done) and write the routing rule for each as plain text — turn the implicit next-step guess into an explicit policy you can point at.
