"""graph-harness — run agents as structured graphs, not open loops.

A small, dependency-free reference implementation of the Structured Graph
Harness formalism: an immutable plan (a DAG of nodes), a ready-set scheduler
that dispatches every eligible node at once, a bounded recovery ladder
(retry -> patch -> replan), typed shared state, and an append-only replayable
trace.

Quick start
-----------
    from graph_harness import Plan, NodeConfig, Executor, Result, contracts

    def fetch(ctx):   return Result(ok=True, output=[1, 2, 3])
    def total(ctx):   return Result(ok=True, output=sum(ctx.output_of("fetch")))

    plan = Plan(
        id="demo",
        nodes={
            "fetch": NodeConfig("fetch", fetch, contract=contracts.non_empty()),
            "total": NodeConfig("total", total),
        },
        edges=(("fetch", "total"),),
    )
    report = Executor().run(plan)
    print(report.summary())
    print(report.context.output_of("total"))   # 6
"""
from .states import (
    NodeState, RecoveryState, SideEffect, Outcome, RecoveryAction, TERMINAL,
)
from .plan import Plan, NodeConfig, Result
from .trace import Trace, Event
from .scheduler import promote_ready, ready_set, is_stuck
from .recovery import RecoveryLayer
from .executor import Executor, ExecContext, RunReport, Replanner
from . import contracts

__all__ = [
    "Plan", "NodeConfig", "Result",
    "Executor", "ExecContext", "RunReport", "Replanner",
    "Trace", "Event",
    "RecoveryLayer",
    "promote_ready", "ready_set", "is_stuck",
    "NodeState", "RecoveryState", "SideEffect", "Outcome", "RecoveryAction",
    "TERMINAL", "contracts",
]

__version__ = "0.1.0"
