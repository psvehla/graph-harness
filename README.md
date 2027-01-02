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
curl -fsSL https://raw.githubusercontent.com/psvehla/graph-harness/main/install.sh | bash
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
git clone https://github.com/psvehla/graph-harness && cd graph-harness
python examples/01_research_pipeline.py   # three searches run in parallel — from the graph, not threads
python examples/02_bounded_recovery.py    # retry → patch → replan, live
python -m pytest -q
```

The paper-to-code map is in [`THEORY.md`](THEORY.md): every construct — the
tuple `E=(S,U,P,O,∆)`, the ready set `U(S)`, the plan `Π`, the escalation
invariant — points at the exact function that implements it.

## Graph Factory

[Graph Factory](docs/graph-factory.md) uses independent Codex sessions and
LangGraph to turn a requirements brief into a local browser app. The dashboard
shows research, the file dependency graph, parallel implementation, acceptance
tests, recovery and release. Use a signed-in Codex CLI, Chrome and Python 3.10+.

```bash
uv run --locked --extra factory python -m graph_factory
```

Open [the factory dashboard](http://127.0.0.1:8787/) and select **New project**.

### Watch LangGraph run the examples

From the repository root with Python 3.10 or later, start the local viewer.

```bash
uv run --extra langgraph python -m examples.live_flows
```

Open the [Control room](http://127.0.0.1:8765/dashboard) to monitor all four
examples together. **Run all** starts them concurrently. The dashboard shows
worker activity, verified tasks, recovery attempts, SQLite checkpoint writes,
and review requests. Each control graph indicator corresponds to an example
row in order. Use the event log filter to focus on one example.

All tabs connected to this server share the dashboard. It shows each
example's latest run and any older runs still active or waiting. Reloading
the dashboard preserves the view while the server is running.

Open [Agent flows](http://127.0.0.1:8765/), choose an example and click
**Run example**. Switch between the task diagram and **Control graph** during
a run. Blue highlights mark active work, green marks completed work, and the
trace shows the actual LangGraph callbacks and verifier decisions.

- **Research** runs three simulated searches concurrently.
- **Recovery** lets you try a successful patch or force a replan.
- **Human review** pauses for approval or rejection. Keep the page open to
  answer, or respond in the control room. The viewer keeps its review database in a temporary directory
  until you stop the server with Ctrl+C.
- **Guided** and **Slow** add a delay at each phase start. Choose **Native
  speed** for unpaced execution. Very fast steps may finish between frames.

The server listens only on 127.0.0.1. Use `--port` to select a different port.
Opening [the HTML file](docs/agent-flows.html) directly provides offline
walkthroughs without running Python.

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
checks, recovery ladder and external-action policy. Calling `run()` keeps state in memory.
Use `thread()` for persistence and interrupts.

Run `uv run --locked --extra dev --extra langgraph pytest -q` to exercise
both executors. The suite compares exact traces for sequential runs.
Parallel tasks can finish in different orders across runs.

### Durable execution and human review

Try the [review example](examples/03_durable_review.py) in separate processes.
Run from the same directory each time so all three use the same SQLite file.

```bash
uv run --extra langgraph python examples/03_durable_review.py start
uv run --extra langgraph python examples/03_durable_review.py status
uv run --extra langgraph python examples/03_durable_review.py approve
```

Use `reject` to record a negative decision. Use a new `--thread` ID for a new
run. After a crash, use `resume` if no review is pending.

To persist the quickstart plan, supply a synchronous LangGraph checkpointer.
Keep the saver open while using the thread.

```python
from langgraph.checkpoint.sqlite import SqliteSaver
from graph_harness.langgraph_executor import LangGraphExecutor

with SqliteSaver.from_conn_string("runs.sqlite") as saver:
    thread = LangGraphExecutor().thread(plan, "demo-1", saver, revision="1")
    checkpoint = thread.start()  # optionally pass an initial ExecContext
    print(checkpoint.report.summary())
```

On restart, recreate the executor, plan and thread with the same database,
thread ID and code revision. Use one active driver per thread. Each control
graph superstep uses synchronous checkpointing.

- `thread.status()` reads the latest report, checkpoint ID, pending steps and
  interrupts. `thread.history()` yields saved checkpoints newest first.
- `thread.resume()` continues after a crash or static breakpoint. A finished
  run returns its existing checkpoint. Check `report.completed` for success.
- Inside an action, call `from langgraph.types import interrupt` and use
  `answer = interrupt({"question": "Approve?"})`. Respond with
  `thread.resume(True)` or `thread.resume(False)`. For parallel requests use
  `thread.resume({i.id: responses[i.id] for i in checkpoint.interrupts})`.
  The action decides what each answer means. Keep interrupt order stable.
- Pass `interrupt_before=["execute"]` or `interrupt_after=["verify"]` to
  `thread()` for static breakpoints. Available phases are `schedule`, `execute`,
  `verify` and `replan`. Use `on_event=print` to stream new trace events.
  Treat callbacks as observations that may repeat after failures.

#### Recovery boundaries

Checkpoints contain run data. Supply the same application code on restart.
The harness checks plan structure and policy. Bump `revision` when changing
actions, contracts or patch logic. For replanning, persist each new plan's
definition and pass `plan_resolver=lambda plan_id, version: ...` returning
the corresponding unpatched `Plan`. Keep patch transforms deterministic
and free of side effects because they can run again during restoration.

Use JSON-compatible values with string keys for durable context, outputs,
interrupts and answers. Each parallel worker reads a snapshot. Write via
`ctx.put()` with independent keys. Writes merge at verification and appear
in `checkpoint.report.context`. Protect the SQLite file like the underlying
data and plan for history growth, since checkpoints include the full trace.

An interrupted action restarts from its beginning. A crash can also repeat
an in-flight action. Give external writes stable idempotency keys and put
approval before the write. Serializing external actions alone cannot prevent
duplicate effects. Ordinary action exceptions follow the harness recovery
ladder. A process exit or infrastructure error can be resumed from disk.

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
