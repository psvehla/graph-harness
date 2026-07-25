# Bounded Recovery

**A loop retries until it gives up or runs out of context; a graph gives failure a budget and a route.**

When a step fails inside an agent loop, the model's only move is to try again with a bigger context window. There's no ceiling on that — no one decided how many attempts are allowed, because "attempts" isn't a concept the loop knows about. In a graph, failure is an edge you drew on purpose: a fallback node, a capped set of alternates, then a hard stop.

### Make the retry count a number, not a vibe

A loop's retry ceiling is emergent — it stops when tokens run out or the model talks itself into declaring victory. Put the ceiling in the topology instead: `max_attempts: 2` on a node, `max_depth` on any replan subgraph. Recovery that can't be counted can't be bounded.

### Route failure to a different node, not the same one

Retrying the identical node with the identical prompt is how loops burn an hour rediscovering the same wall. A fallback edge should point somewhere structurally different — a cheaper tool, a narrower query, a human-escalation node. Same input, same output; change the node or don't bother.

### Separate "retry" from "reroute"

Transient failures (network, rate limit) want a bounded retry on the same node. Semantic failures (the approach is wrong) want a reroute to an alternate. Loops conflate these and treat a wrong plan like a flaky socket. Type your errors so the edge can branch on them.

### Terminate loudly, not silently

The worst loop failure is the quiet one: budget exhausted, agent rationalizes the half-done work as complete. A graph's terminal failure node is explicit — it emits typed state saying *unrecovered, here's where*, which the next session can actually read.

> **In practice:** In CLAUDE.md, cap recovery: "On a failed step, retry at most twice; if still failing, stop and write the failure + last-good state to `claude-progress.txt` — do not keep improvising." Turn the unbounded spin into a two-strike rule with a written handoff.
