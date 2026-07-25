# THEORY — the formalism behind the code

`graph-harness` is a faithful, runnable implementation of the **Structured Graph
Harness**: the model that replaces the agent *loop* with an explicit *graph*.
This document maps every construct in the paper to the exact place it lives in
the code, so you can read one against the other.

The one-line thesis: **the agent loop is already a scheduler — just a degenerate
one, with a ready set of size 1 and an opaque policy.** Make the scheduler
explicit and three chronic failure modes (implicit dependencies, unbounded
recovery, mutable history) stop being possible by construction.

---

## 1. The execution as a tuple

The paper models a run as `E = (S, U, P, O, ∆)`:

| Symbol | Meaning | In the code |
|---|---|---|
| `S` | the state assignment `s_v` for every node | `state: Dict[str, NodeState]` in [`executor.py`](src/graph_harness/executor.py) |
| `U(S)` | the **ready set** — nodes eligible to run | [`scheduler.ready_set`](src/graph_harness/scheduler.py) |
| `P` | the policy that picks from `U(S)` | the executor's rule: *dispatch the whole set* |
| `O` | outcome space `{SUCCESS, FAILURE}` | [`Outcome`](src/graph_harness/states.py) |
| `∆` | the transition that folds an outcome back into `S` | the result-folding block of `Executor.run` |

The **Agent Loop is the special case** `|U(S)| = 1` where `P` is an LLM
inference. The Graph Harness keeps the same tuple but lets `|U(S)| ≥ 1` and makes
`P` a deterministic rule. That is the whole move.

---

## 2. The ready-set scheduler (§3, §6.1)

```
U(S) = { v ∈ V | s_v = READY  and  ∀ (u,v) ∈ E : s_u = EXECUTED }
```

is [`scheduler.py`](src/graph_harness/scheduler.py) verbatim. Two functions:

- `promote_ready` moves `PENDING → READY` once every predecessor is `EXECUTED`.
- `ready_set` returns `U(S)`.

Because the executor dispatches **all** of `U(S)` each tick, parallelism is
*constructive*: it falls out of the graph's shape, nobody hand-writes a thread.
`tests/test_scheduler.py::test_frontier_widens_to_both_branches` shows `|U(S)|`
reaching 2 on a diamond — the exact thing a loop cannot express.

---

## 3. The plan Π and stable execution (§5, Principle 2)

```
Π = (id, version, V, E, σ, κ)
```

is the [`Plan`](src/graph_harness/plan.py) class. `V` and `E` are frozen for the
lifetime of a version (`MappingProxyType` + `__slots__` + `object.__setattr__`).
`σ` (node config) is [`NodeConfig`](src/graph_harness/plan.py); `κ` (contracts)
lives per-node and plan-wide.

**Stable Execution Commitment (Principle 2):** you never mutate a live plan. The
only way to a different `(V, E)` is `Plan.replan()`, which mints `version + 1`
and leaves the prior version untouched — so "which plan governed which action"
stays reconstructible forever. `validate()` enforces that `(V, E)` is a DAG via
Kahn's algorithm; a cycle is rejected at construction time, which is what makes
termination provable (§6.4).

---

## 4. The node state machine (§6.1, Def. 6.1)

```
PENDING ─▶ READY ─▶ RUNNING ─▶ EXECUTED            (terminal, success)
                        └────▶ FAILED ─▶ (recovery) ─▶ READY | ABORTED
```

is [`NodeState`](src/graph_harness/states.py). A node reaches `EXECUTED` only if
its action returns `ok` **and** its contract `κ_v` holds — see the
`contract_ok` check in `Executor.run`. This is the repo's hard rule in code:
*a `passes: true` arrives through an explicit contract, never self-assessment.*

---

## 5. Bounded recovery (§6.3, Prop. 6.4, Principle 3)

The recovery action set `R = { retry (L1), patch (L2), replan (L3) }` is
[`RecoveryAction`](src/graph_harness/states.py). The **escalation invariant** —
level *i* must be exhausted before *i+1* — is enforced mechanically by a per-node
counter `recovery_state ∈ {PRISTINE, RETRIED, PATCHED}` in
[`recovery.py`](src/graph_harness/recovery.py):

| recovery_state | action returned | why |
|---|---|---|
| `PRISTINE`, retries left | `RETRY` | Level 1, bounded by `retry_limit` |
| `PRISTINE`, retries spent | `PATCH` (advances to `PATCHED`) | Level 1 exhausted |
| `RETRIED` | `PATCH` | Level 2 |
| `PATCHED` | `REPLAN` | Level 2 exhausted → Level 3 |

The counter only advances, so a node **cannot** spin forever in Level 1 (the
loop's unbounded-recovery flaw) and **cannot** jump straight to a replan.
`tests/test_recovery.py::test_ladder_climbs_in_order` pins the exact sequence;
`examples/02_bounded_recovery.py` shows it running, including the `v1 → v2` bump
when the ladder reaches Level 3.

---

## 6. Three-layer separation (Principle 1)

The loop collapses control, execution, and recovery into one opaque step. The
harness keeps them in three files that cannot see into each other:

| Layer | Decides | File |
|---|---|---|
| **control** | what runs when | [`executor.py`](src/graph_harness/executor.py) + [`scheduler.py`](src/graph_harness/scheduler.py) |
| **execution** | does the work | `NodeConfig.action` (user code) |
| **recovery** | how to recover | [`recovery.py`](src/graph_harness/recovery.py) |

Open-ended LLM reasoning is allowed in exactly **one** sanctioned place: the
`Replanner` at Level 3. Execution and recovery are deterministic.

---

## 7. Side-effect classification (Principle 4)

`PURE < LOCAL < EXTERNAL` ([`SideEffect`](src/graph_harness/states.py)) orders
nodes by blast radius. The executor serializes `EXTERNAL` nodes by default
(`_schedule_batch`) so a crash mid-fan-out can't fire an irreversible action
twice; `allow_parallel_external=True` opts out for independent reads.
`tests/test_executor.py::test_external_side_effects_serialized_by_default`
verifies at most one external action is ever in flight.

---

## 8. Replay, not archaeology (§6, mutable-history flaw)

The loop's third flaw is that history is a rewritten transcript. Here history is
an append-only [`Trace`](src/graph_harness/trace.py): every transition is an
immutable `Event` stamped with the plan version that governed it. `trace.replay()`
prints the run like a video; `trace.to_json()` serializes it. You debug a failure
by walking edges backward from it, never by reconstructing intent from a summary.

---

## 9. Where an LLM plugs in

Nothing here calls a model — it's the *harness*. A real agent supplies:

- **node actions** (`NodeConfig.action`) — often a single tool call or a single
  bounded LLM step;
- **the replanner** (`Replanner`) — the one place open-ended reasoning belongs,
  invoked only when local recovery is exhausted.

Everything between those two is structure the paper argues should *not* be left
to the model: dependency ordering, parallel dispatch, recovery escalation, and
the audit trail.
