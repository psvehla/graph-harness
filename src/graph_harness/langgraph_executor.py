"""Optional in-memory LangGraph runtime for harness plans."""
import operator
import sys
from functools import cached_property
from time import monotonic_ns
from typing import Annotated, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Overwrite, Send

from .executor import (
    ExecContext, Executor, RunReport, _mark_running, _safe_call, _verify_batch,
    plan_is_complete,
)
from .plan import NodeConfig, Plan, Result
from .recovery import RecoveryLayer
from .scheduler import is_stuck, promote_ready, ready_set
from .states import NodeState
from .trace import Trace


class _State(TypedDict):
    report: RunReport
    recovery: RecoveryLayer
    batch: list[str]
    results: Annotated[list[tuple[int, str, Result]], operator.add]
    culprit: Optional[str]
    replanned: bool


class _Work(TypedDict):
    name: str
    config: NodeConfig
    context: ExecContext


def _dispatch(state: _State):
    run = state["report"]
    if state["batch"]:
        return [
            Send("execute", _Work(name=v, config=run.plan.nodes[v], context=run.context))
            for v in state["batch"]
        ]
    if not plan_is_complete(run.plan, run.state) and is_stuck(run.plan, run.state):
        return "replan"
    return END


def _execute(work: _Work):
    result = _safe_call(work["config"], work["context"])
    # LangGraph merges parallel updates in dispatch order. The reference
    # verifier processes completions in arrival order, including failures.
    return {"results": [(monotonic_ns(), work["name"], result)]}


def _verify(state: _State):
    run = state["report"]
    results = {v: result for _, v, result in sorted(state["results"])}
    run.plan, culprit = _verify_batch(
        run.plan, results, run.state, run.trace, run.context, state["recovery"])
    return {"report": run, "culprit": culprit, "results": Overwrite([]),
            "recovery": state["recovery"]}


class LangGraphExecutor(Executor):
    """Run a versioned task DAG through a fixed LangGraph control graph."""

    def _schedule(self, state: _State):
        run = state["report"]
        for v in promote_ready(run.plan, run.state):
            run.trace.record(plan_version=run.plan.version, node=v,
                             frm=NodeState.PENDING, to=NodeState.READY)
        batch = self._schedule_batch(run.plan, ready_set(run.plan, run.state))
        _mark_running(run.plan, batch, run.state, run.trace)
        return {"report": run, "batch": batch}

    def _replan(self, state: _State):
        run = state["report"]
        culprit = state["culprit"]
        run.plan, run.state, recovery, run.replans, ok = self._try_replan(
            run.plan, run.state, state["recovery"], run.trace, run.context, run.replans,
            reason="frontier empty, plan stuck" if culprit is None else
                   f"{culprit} exhausted local recovery",
            culprit=culprit or "")
        if not ok and culprit is not None:
            run.state[culprit] = NodeState.ABORTED
            run.trace.record(plan_version=run.plan.version, node=culprit,
                             frm=NodeState.FAILED, to=NodeState.ABORTED,
                             reason="no replanner or replan budget exhausted")
        return {"report": run, "recovery": recovery, "replanned": ok, "culprit": None}

    @cached_property
    def _graph(self):
        graph = StateGraph(_State)
        graph.add_node("schedule", self._schedule)
        graph.add_node("execute", _execute)
        graph.add_node("verify", _verify)
        graph.add_node("replan", self._replan)
        graph.add_edge(START, "schedule")
        graph.add_conditional_edges("schedule", _dispatch, ["execute", "replan", END])
        graph.add_edge("execute", "verify")
        graph.add_conditional_edges(
            "verify", lambda s: "replan" if s["culprit"] is not None else "schedule",
            ["replan", "schedule"])
        graph.add_conditional_edges(
            "replan", lambda s: "schedule" if s["replanned"] else END, ["schedule", END])
        return graph.compile()

    def run(self, plan: Plan, context: Optional[ExecContext] = None) -> RunReport:
        report = RunReport(plan, {v: NodeState.PENDING for v in plan.nodes},
                           Trace(), context or ExecContext())
        initial = _State(report=report, recovery=RecoveryLayer(dict(plan.nodes)),
                         batch=[], results=[], culprit=None, replanned=False)
        # DAG dependencies and retry/replan budgets bound execution. A fixed
        # superstep ceiling would truncate valid long chains or larger replans.
        config = {"max_concurrency": self.max_workers, "recursion_limit": sys.maxsize}
        return self._graph.invoke(initial, config)["report"]
