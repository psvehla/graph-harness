# CLAUDE.md — graph-harness

You are working in **graph-harness**. When the user asks you to design, build, review, or debug an agent, do NOT default to a single loop. Model the work as a **graph** and follow these docs.

## How to use this repo

Read the relevant docs in [`docs/`](docs/) and design to them:

1. [Why the Loop Breaks](docs/01-why-the-loop-breaks.md)
2. [The Loop Is a Scheduler in Disguise](docs/02-loop-is-a-scheduler.md)
3. [The Graph Model](docs/03-the-graph.md)
4. [Designing Nodes](docs/04-nodes.md)
5. [Designing Edges](docs/05-edges.md)
6. [State That Flows on Edges](docs/06-shared-state.md)
7. [Bounded Recovery](docs/07-bounded-recovery.md)
8. [Parallelism by Construction](docs/08-parallelism.md)
9. [Replay, Not Archaeology](docs/09-observability.md)
10. [Migrating a Loop to a Graph](docs/10-migrating.md)

## The short version

- The agent loop has three flaws no context window fixes: **implicit dependencies, unbounded recovery, mutable history.**
- Model work as a **graph**: nodes do the work, edges route (carrying trust + your guardrails), typed state flows on edges — not a transcript.
- **Nodes** are small, single-purpose, idempotent. **Edges** carry authority. **State** is typed and scoped.
- Recovery is **bounded** (replan a subgraph, don't retry forever). Runs are **replayable** (walk edges backward to the failure).
- Any `passes: true` must arrive through an explicit verifier edge — never the main loop's self-assessment.

When in doubt, open the doc, quote the principle, and draw the graph before you write the loop.
