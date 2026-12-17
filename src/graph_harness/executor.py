"""The harness executor — the control layer that turns a Plan into a run
(paper §6, "constructive parallelism"; Principle 1 three-layer separation).

Layers, kept strictly separate:

    control    (this file)      decides *what runs when*  — the ready-set loop
    execution  (NodeConfig.action)   does the work        — a pure-ish unit
    recovery   (RecoveryLayer)  decides *how to recover*   — the escalation ladder

The executor never contains business logic and the actions never contain
scheduling logic. That separation is the property the Agent Loop lacks: in a
loop all three collapse into one opaque LLM step.
"""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional

from .plan import Plan, NodeConfig, Result
from .recovery import RecoveryLayer
from .scheduler import promote_ready, ready_set, is_stuck
from .states import NodeState, Outcome, RecoveryAction, SideEffect, TERMINAL
from .trace import Trace


class ExecContext:
    """Shared blackboard passed to every node action. The paper's shared state:
    read by all, written through a small typed surface so writes are auditable."""

    def __init__(self) -> None:
        self._store: Dict[str, object] = {}
        self.outputs: Dict[str, object] = {}   # node name -> its Result.output

    def get(self, key: str, default=None):
        return self._store.get(key, default)

    def put(self, key: str, value) -> None:
        self._store[key] = value

    def output_of(self, node: str):
        return self.outputs.get(node)


@dataclass
class RunReport:
    plan: Plan
    state: Dict[str, NodeState]
    trace: Trace
    context: ExecContext
    replans: int = 0

    @property
    def completed(self) -> bool:
        return all(s is NodeState.EXECUTED for s in self.state.values())

    @property
    def aborted(self):
        return [v for v, s in self.state.items() if s is NodeState.ABORTED]

    def summary(self) -> str:
        done = sum(1 for s in self.state.values() if s is NodeState.EXECUTED)
        return (
            f"{self.plan!r}\n"
            f"  executed: {done}/{len(self.state)}   "
            f"aborted: {self.aborted}   replans: {self.replans}\n"
            f"  status: {'COMPLETE' if self.completed else 'INCOMPLETE'}"
        )


# A replanner is a user-supplied function: given the failed plan, the node that
# forced escalation, and the run context, return a NEW plan (version+1) or None
# to give up. This is where an LLM would plug in — and *only* here, never inside
# execution or recovery. Level 3 is the single sanctioned place for open-ended
# reasoning.
Replanner = Callable[[Plan, str, ExecContext], Optional[Plan]]


class Executor:
    def __init__(
        self,
        max_workers: int = 8,
        replanner: Optional[Replanner] = None,
        max_replans: int = 3,
        allow_parallel_external: bool = False,
    ) -> None:
        self.max_workers = max_workers
        self.replanner = replanner
        self.max_replans = max_replans
        # Principle 4: EXTERNAL side effects are serialized by default so a
        # crash mid-fan-out can't fire an irreversible action twice.
        self.allow_parallel_external = allow_parallel_external

    def run(self, plan: Plan, context: Optional[ExecContext] = None) -> RunReport:
        ctx = context or ExecContext()
        state = {v: NodeState.PENDING for v in plan.nodes}
        trace = Trace()
        recovery = RecoveryLayer(dict(plan.nodes))
        replans = 0

        while True:
            # 1. Promote everything whose predecessors are done.
            for v in promote_ready(plan, state):
                trace.record(plan_version=plan.version, node=v,
                             frm=NodeState.PENDING, to=NodeState.READY)

            frontier = ready_set(plan, state)
            if not frontier:
                if plan_is_complete(plan, state):
                    break
                if is_stuck(plan, state):
                    # Nothing can advance. Escalate to Level 3 if we can.
                    plan, state, recovery, replans, ok = self._try_replan(
                        plan, state, recovery, trace, ctx, replans,
                        reason="frontier empty, plan stuck")
                    if ok:
                        continue
                break

            # 2. Dispatch the WHOLE frontier (constructive parallelism, §6.2).
            batch = self._schedule_batch(plan, frontier)
            results = self._dispatch(plan, batch, state, trace, ctx)

            # 3. Fold results; hand failures to the recovery layer.
            plan, need_replan_node = _verify_batch(
                plan, results, state, trace, ctx, recovery)

            if need_replan_node is not None:
                plan, state, recovery, replans, ok = self._try_replan(
                    plan, state, recovery, trace, ctx, replans,
                    reason=f"{need_replan_node} exhausted local recovery",
                    culprit=need_replan_node)
                if not ok:
                    state[need_replan_node] = NodeState.ABORTED
                    trace.record(plan_version=plan.version, node=need_replan_node,
                                 frm=NodeState.FAILED, to=NodeState.ABORTED,
                                 reason="no replanner or replan budget exhausted")
                    break

        return RunReport(plan=plan, state=state, trace=trace, context=ctx,
                         replans=replans)

    # --- helpers -------------------------------------------------------------
    def _schedule_batch(self, plan: Plan, frontier):
        """Decide which ready nodes actually run *together* this tick. EXTERNAL
        side effects run one at a time unless explicitly allowed."""
        if self.allow_parallel_external:
            return list(frontier)
        externals = [v for v in frontier if plan.nodes[v].side_effect is SideEffect.EXTERNAL]
        if externals:
            # Run a single external node this tick; the rest wait.
            non_ext = [v for v in frontier if plan.nodes[v].side_effect is not SideEffect.EXTERNAL]
            return non_ext + externals[:1] if non_ext else externals[:1]
        return list(frontier)

    def _dispatch(self, plan, batch, state, trace, ctx) -> Dict[str, Result]:
        _mark_running(plan, batch, state, trace)
        results: Dict[str, Result] = {}
        if len(batch) == 1:
            v = batch[0]
            results[v] = _safe_call(plan.nodes[v], ctx)
            return results
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futs = {pool.submit(_safe_call, plan.nodes[v], ctx): v for v in batch}
            for fut in as_completed(futs):
                results[futs[fut]] = fut.result()
        return results

    def _try_replan(self, plan, state, recovery, trace, ctx, replans,
                    reason, culprit=""):
        if self.replanner is None or replans >= self.max_replans:
            return plan, state, recovery, replans, False
        new_plan = self.replanner(plan, culprit, ctx)
        if new_plan is None:
            return plan, state, recovery, replans, False
        replans += 1
        # Executed nodes keep their results; new/altered nodes start PENDING.
        new_state = {}
        for v in new_plan.nodes:
            if v in state and state[v] is NodeState.EXECUTED:
                new_state[v] = NodeState.EXECUTED
            else:
                new_state[v] = NodeState.PENDING
        trace.record(plan_version=new_plan.version, node=culprit or "*",
                     frm=NodeState.FAILED, to=NodeState.PENDING,
                     recovery=RecoveryAction.REPLAN, reason=reason)
        return new_plan, new_state, RecoveryLayer(dict(new_plan.nodes)), replans, True


def _mark_running(plan, batch, state, trace):
    for v in batch:
        state[v] = NodeState.RUNNING
        trace.record(plan_version=plan.version, node=v,
                     frm=NodeState.READY, to=NodeState.RUNNING)


def _verify_batch(plan: Plan, results: Dict[str, Result], state: Dict[str, NodeState],
                  trace: Trace, ctx: ExecContext,
                  recovery: RecoveryLayer) -> tuple[Plan, Optional[str]]:
    """Commit verified outputs and apply local recovery in completion order."""
    need_replan_node = None
    for v, res in results.items():
        cfg = plan.nodes[v]
        contract_ok = res.ok and (cfg.contract is None or cfg.contract(res.output))
        if contract_ok:
            ctx.outputs[v] = res.output
            state[v] = NodeState.EXECUTED
            trace.record(plan_version=plan.version, node=v,
                         frm=NodeState.RUNNING, to=NodeState.EXECUTED,
                         outcome=Outcome.SUCCESS)
        else:
            reason = res.error or "contract violation"
            state[v] = NodeState.FAILED
            trace.record(plan_version=plan.version, node=v,
                         frm=NodeState.RUNNING, to=NodeState.FAILED,
                         outcome=Outcome.FAILURE, reason=reason)
            action = recovery.decide(v)
            if action in (RecoveryAction.RETRY, RecoveryAction.PATCH):
                if action is RecoveryAction.PATCH:
                    plan = _with_patched_node(plan, v, recovery.patched_config(v))
                # Back to READY: the node re-enters the frontier next tick.
                state[v] = NodeState.READY
                trace.record(plan_version=plan.version, node=v,
                             frm=NodeState.FAILED, to=NodeState.READY,
                             recovery=action)
            else:  # REPLAN
                need_replan_node = v
                trace.record(plan_version=plan.version, node=v,
                             frm=NodeState.FAILED, to=NodeState.FAILED,
                             recovery=RecoveryAction.REPLAN)

    return plan, need_replan_node


def plan_is_complete(plan: Plan, state) -> bool:
    return all(state[v] in TERMINAL for v in plan.nodes) and \
        any(state[v] is NodeState.EXECUTED for v in plan.nodes)


def _safe_call(cfg: NodeConfig, ctx: ExecContext) -> Result:
    try:
        return cfg.action(ctx)
    except Exception as exc:  # a raising action is just a FAILURE outcome
        return Result(ok=False, error=f"{type(exc).__name__}: {exc}")


def _with_patched_node(plan: Plan, v: str, new_cfg: NodeConfig) -> Plan:
    """Level-2 patch: same structure (V, E), one node's config swapped. This is
    NOT a replan — the plan version is unchanged because the graph didn't."""
    nodes = dict(plan.nodes)
    nodes[v] = new_cfg
    patched = Plan(id=plan.id, nodes=nodes, edges=plan.edges,
                   contract=plan.contract, version=plan.version)
    return patched
