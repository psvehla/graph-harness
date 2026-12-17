```
 ██████╗ ██████╗  █████╗ ██████╗ ██╗  ██╗
██╔════╝ ██╔══██╗██╔══██╗██╔══██╗██║  ██║
██║  ███╗██████╔╝███████║██████╔╝███████║
██║   ██║██╔══██╗██╔══██║██╔═══╝ ██╔══██║
╚██████╔╝██║  ██║██║  ██║██║     ██║  ██║
 ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝     ╚═╝  ╚═╝
     H A R N E S S  ·  run your agent as a graph, not a loop
```

**Every AI agent is built on a loop. The loop is the problem. This is the graph that replaces it.**

The agent loop — one model reading an ever-growing context window, picking the next step forever — has three flaws you can't prompt your way out of: **hidden dependencies** between steps, **recovery loops that never end**, and a **mutable history you can't debug**. Under the hood it's just a *single-ready-unit scheduler*: at most one thing runs, and an opaque LLM call decides what.

Model the work as a **graph** instead and all three go away. Nodes do the work. Edges route between them and carry trust, authority, and cadence. Typed state flows along edges — not a transcript. The result is inspectable, bounded, and replayable.

```mermaid
flowchart LR
  subgraph LOOP["❌ the loop"]
    direction LR
    L["model"] -->|pick next step| L
  end
  subgraph GRAPH["✅ the graph"]
    direction LR
    IN([input]) --> P[plan]
    P --> A[build]
    P --> R[research]
    A --> V{verify}
    R --> V
    V -->|pass| OUT([done])
    V -->|fail| P
  end
```

---

## 30-second quickstart

```bash
curl -fsSL https://raw.githubusercontent.com/Graite0x/graph-harness/main/install.sh | bash
# drops the 10 docs into ./.graph-harness and wires one line into your CLAUDE.md
```

Your agent now designs the work as a graph — before it wanders off in a loop.

---

## Not just docs — a running harness

The 10 docs are the *why*. `src/graph_harness/` is the *how*: a small,
**zero-dependency** (stdlib-only) reference implementation of the paper's
formalism. An immutable plan (a DAG of nodes), a ready-set scheduler that
dispatches every eligible node at once, a bounded recovery ladder, typed shared
state, and an append-only replayable trace.

```python
from graph_harness import Plan, NodeConfig, Executor, Result, contracts

def fetch(ctx): return Result(ok=True, output=[1, 2, 3])
def total(ctx): return Result(ok=True, output=sum(ctx.output_of("fetch")))

plan = Plan(
    id="demo",
    nodes={
        "fetch": NodeConfig("fetch", fetch, contract=contracts.non_empty()),
        "total": NodeConfig("total", total),
    },
    edges=(("fetch", "total"),),          # fetch ──▶ total
)

report = Executor().run(plan)
print(report.summary())                   # executed: 2/2  status: COMPLETE
print(report.context.output_of("total"))  # 6
print(report.trace.replay())              # every state transition, replayable
```

Run the two worked examples — a fan-out/join pipeline and the full recovery
ladder — and the tests:

```bash
git clone https://github.com/Graite0x/graph-harness && cd graph-harness
python examples/01_research_pipeline.py   # three searches run in parallel — from the graph, not threads
python examples/02_bounded_recovery.py    # retry → patch → replan, live
python -m pytest -q
```

The paper-to-code map is in [`THEORY.md`](THEORY.md): every construct — the
tuple `E=(S,U,P,O,∆)`, the ready set `U(S)`, the plan `Π`, the escalation
invariant — points at the exact function that implements it.

### Optional LangGraph executor

On Python 3.10+, install with `python -m pip install -e ".[langgraph]"`.
Use the same plan, constructor options, context and report as above.

```python
from graph_harness.langgraph_executor import LangGraphExecutor

report = LangGraphExecutor().run(plan)
print(report.trace.replay())
```

The compiled control graph schedules ready tasks, fans them out with
`Send`, then joins their results at a verifier before scheduling more work
or replanning. The task DAG lives in run state, so a replanner can replace
it without recompiling the control graph. Both executors share the contract
checks, recovery ladder and external-action policy. Both keep state in memory.
Trace replay displays recorded events. It cannot resume an interrupted run.

Run `uv run --locked --extra dev --extra langgraph pytest -q` to exercise
both executors. The suite compares exact traces for sequential runs.
Parallel tasks can finish in different orders across runs.

---

## The 10 docs

| # | Doc | The one-liner |
|---|---|---|
| 01 | [Why the Loop Breaks](docs/01-why-the-loop-breaks.md) | three flaws a bigger context window can't fix |
| 02 | [The Loop Is a Scheduler in Disguise](docs/02-loop-is-a-scheduler.md) | one opaque call picks the next step, always |
| 03 | [The Graph Model](docs/03-the-graph.md) | nodes do work, edges route, typed state flows |
| 04 | [Designing Nodes](docs/04-nodes.md) | small, single-purpose, idempotent — no god-nodes |
| 05 | [Designing Edges](docs/05-edges.md) | edges carry trust, authority, and your guardrails |
| 06 | [State That Flows on Edges](docs/06-shared-state.md) | kill the ever-growing context window |
| 07 | [Bounded Recovery](docs/07-bounded-recovery.md) | replan a subgraph, not an infinite retry |
| 08 | [Parallelism by Construction](docs/08-parallelism.md) | the graph runs every independent node at once |
| 09 | [Replay, Not Archaeology](docs/09-observability.md) | replay a failure like a video |
| 10 | [Migrating a Loop to a Graph](docs/10-migrating.md) | promote your loop into a graph, step by step |

Start at [`docs/01-why-the-loop-breaks.md`](docs/01-why-the-loop-breaks.md).

---

## Why this exists

Loop engineering defined how agents were built through mid-2026. Then the field started asking the obvious question: *are we still talking loops, or did we shift to graphs?* This repo is the working answer — the case against the loop and the graph that replaces it, distilled into short, agent-readable docs.

Grounded in the scheduler-theoretic paper [*From Agent Loops to Structured Graphs*](https://arxiv.org/abs/2604.11378) and the loop→graph shift the agent community is living through right now. Rewritten in original form as a drop-in for the tool actually doing the building.

- `CLAUDE.md` — entrypoint for Claude Code
- `AGENTS.md` — cross-agent contract
- `docs/` — the 10 principles
- `src/graph_harness/` — the runnable reference implementation (stdlib only)
- `examples/`, `tests/`, `THEORY.md` — worked runs, 19 tests, paper-to-code map

MIT. Fork it, wire it into your harness, stop looping.
