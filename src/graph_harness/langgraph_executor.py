"""LangGraph control graph shared by in-memory and checkpointed runs."""
import operator
import sys
from dataclasses import dataclass
from functools import cached_property
from time import monotonic_ns
from typing import Annotated, Optional, TypedDict

from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import Overwrite, Send

from .executor import (
    ExecContext, Executor, RunReport, _mark_running, _verify_batch, plan_is_complete,
)
from .plan import Plan, Result
from .recovery import RecoveryLayer
from .scheduler import is_stuck, promote_ready, ready_set
from .states import NodeState
from .trace import Trace


@dataclass
class _Live:
    report: RunReport
    recovery: RecoveryLayer


class _State(TypedDict):
    run: _Live | str
    batch: list[str]
    results: Annotated[list[dict], operator.add]
    culprit: Optional[str]
    replanned: bool
    stuck: bool


class _Work(TypedDict):
    name: str
    run: _Live | str


def _dispatch(state: _State):
    if state["batch"]:
        return [Send("execute", _Work(name=v, run=state["run"])) for v in state["batch"]]
    return "replan" if state["stuck"] else END


class _Workflow:
    """Only the controller and verifier update the report, never parallel workers."""

    def __init__(self, executor):
        self.executor = executor

    def pack(self, live: _Live) -> _Live | str:
        return live

    def unpack(self, value) -> _Live:
        return value

    def initial(self, plan, context):
        report = RunReport(plan, {v: NodeState.PENDING for v in plan.nodes},
                           Trace(), context or ExecContext())
        live = _Live(report, RecoveryLayer(dict(plan.nodes)))
        return _State(run=self.pack(live), batch=[], results=[], culprit=None,
                      replanned=False, stuck=False)

    def config(self):
        # DAG dependencies and retry/replan budgets bound execution.
        return {"max_concurrency": self.executor.max_workers, "recursion_limit": sys.maxsize}

    def schedule(self, state: _State):
        live = self.unpack(state["run"])
        run = live.report
        for v in promote_ready(run.plan, run.state):
            run.trace.record(plan_version=run.plan.version, node=v,
                             frm=NodeState.PENDING, to=NodeState.READY)
        batch = self.executor._schedule_batch(run.plan, ready_set(run.plan, run.state))
        _mark_running(run.plan, batch, run.state, run.trace)
        stuck = (not batch and not plan_is_complete(run.plan, run.state)
                 and is_stuck(run.plan, run.state))
        return {"run": self.pack(live), "batch": batch, "stuck": stuck}

    def execute(self, work: _Work):
        run = self.unpack(work["run"]).report
        name = work["name"]
        try:
            result = run.plan.nodes[name].action(run.context)
        except GraphBubbleUp:
            # Native interrupt() is control flow, never a failed attempt.
            raise
        except Exception as exc:
            result = Result(ok=False, error=f"{type(exc).__name__}: {exc}")
        item = {"name": name, "finished": monotonic_ns(), "ok": result.ok,
                "output": result.output, "error": result.error}
        return {"results": [self.worker_result(item, run.context)]}

    def worker_result(self, item, context):
        return item

    def verify(self, state: _State):
        live = self.unpack(state["run"])
        run = live.report
        results = {}
        for item in sorted(state["results"], key=lambda i: i["finished"]):
            for key, value in item.get("writes", {}).items():
                run.context.put(key, value)
            results[item["name"]] = Result(item["ok"], item["output"], item["error"])
        run.plan, culprit = _verify_batch(
            run.plan, results, run.state, run.trace, run.context, live.recovery)
        return {"run": self.pack(live), "culprit": culprit, "results": Overwrite([])}

    def replan(self, state: _State):
        live = self.unpack(state["run"])
        run = live.report
        culprit = state["culprit"]
        run.plan, run.state, live.recovery, run.replans, ok = self.executor._try_replan(
            run.plan, run.state, live.recovery, run.trace, run.context, run.replans,
            reason="frontier empty, plan stuck" if culprit is None else
                   f"{culprit} exhausted local recovery",
            culprit=culprit or "")
        if not ok and culprit is not None:
            run.state[culprit] = NodeState.ABORTED
            run.trace.record(plan_version=run.plan.version, node=culprit,
                             frm=NodeState.FAILED, to=NodeState.ABORTED,
                             reason="no replanner or replan budget exhausted")
        return {"run": self.pack(live), "replanned": ok, "culprit": None}

    def compile(self, **options):
        graph = StateGraph(_State)
        graph.add_node("schedule", self.schedule)
        graph.add_node("execute", self.execute)
        graph.add_node("verify", self.verify)
        graph.add_node("replan", self.replan)
        graph.add_edge(START, "schedule")
        graph.add_conditional_edges("schedule", _dispatch, ["execute", "replan", END])
        graph.add_edge("execute", "verify")
        graph.add_conditional_edges(
            "verify", lambda s: "replan" if s["culprit"] is not None else "schedule",
            ["replan", "schedule"])
        graph.add_conditional_edges(
            "replan", lambda s: "schedule" if s["replanned"] else END, ["schedule", END])
        return graph.compile(**options)


class LangGraphExecutor(Executor):
    """Run a versioned task DAG through a fixed LangGraph control graph."""

    @cached_property
    def _graph(self):
        return _Workflow(self).compile()

    def run(self, plan: Plan, context: Optional[ExecContext] = None) -> RunReport:
        workflow = _Workflow(self)
        result = self._graph.invoke(workflow.initial(plan, context), workflow.config())
        if result.get("__interrupt__"):
            raise RuntimeError("interrupt() requires a checkpointed thread")
        return result["run"].report

    def thread(self, plan: Plan, thread_id: str, checkpointer, **options):
        """Bind a plan to a durable thread. See DurableThread for resume options."""
        from .durable import DurableThread
        return DurableThread(self, plan, thread_id, checkpointer, **options)
