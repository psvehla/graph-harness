import pytest
from importlib.util import find_spec

import sys, pathlib, time, threading
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from graph_harness import (
    Plan, NodeConfig, Executor, Result, NodeState, SideEffect, contracts,
)


BACKENDS = [Executor]
if find_spec("langgraph") is not None:
    from graph_harness.langgraph_executor import LangGraphExecutor
    BACKENDS.append(LangGraphExecutor)
    if find_spec("langgraph.checkpoint.sqlite") is not None:
        from langgraph.checkpoint.sqlite import SqliteSaver

        class SQLiteThread(LangGraphExecutor):
            """Adapt a fresh checkpointed thread to the existing run tests."""

            def run(self, plan, context=None):
                with SqliteSaver.from_conn_string(":memory:") as saver:
                    checkpoint = self.thread(plan, "test", saver).start(context)
                    assert checkpoint.finished
                    return checkpoint.report

        BACKENDS.append(SQLiteThread)


@pytest.fixture(params=BACKENDS, ids=lambda cls: cls.__name__)
def executor_cls(request):
    return request.param


def ok(val):
    return lambda ctx: Result(ok=True, output=val)


def test_linear_chain_runs_and_passes_state(executor_cls):
    def a(ctx): ctx.put("x", 2); return Result(ok=True, output=2)
    def b(ctx): return Result(ok=True, output=ctx.output_of("a") * 10)
    plan = Plan("chain", {"a": NodeConfig("a", a), "b": NodeConfig("b", b)},
                (("a", "b"),))
    rep = executor_cls().run(plan)
    assert rep.completed
    assert rep.context.output_of("b") == 20


def test_contract_failure_then_abort_without_replanner(executor_cls):
    # contract never holds; no replanner -> node aborts, run incomplete
    plan = Plan("c", {"a": NodeConfig("a", ok(1), retry_limit=1,
                                      contract=contracts.in_range(10, 20))}, ())
    rep = executor_cls().run(plan)
    assert not rep.completed
    assert rep.state["a"] is NodeState.ABORTED


def test_replan_recovers_the_run(executor_cls):
    def bad(ctx): return Result(ok=False, error="nope")
    plan = Plan("r", {"a": NodeConfig("a", bad, retry_limit=0)}, ())

    def replanner(p, culprit, ctx):
        return p.replan(nodes={"a": NodeConfig("a", ok("fixed"))}, edges=())

    rep = executor_cls(replanner=replanner).run(plan)
    assert rep.completed
    assert rep.replans == 1
    assert rep.context.output_of("a") == "fixed"
    assert rep.plan.version == 2


def test_diamond_join_sees_both_branches(executor_cls):
    def a(ctx): return Result(ok=True, output=1)
    def b(ctx): return Result(ok=True, output=ctx.output_of("a") + 10)
    def c(ctx): return Result(ok=True, output=ctx.output_of("a") + 20)
    def d(ctx): return Result(ok=True, output=ctx.output_of("b") + ctx.output_of("c"))
    plan = Plan("diamond",
                {k: NodeConfig(k, f) for k, f in
                 [("a", a), ("b", b), ("c", c), ("d", d)]},
                (("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")))
    rep = executor_cls().run(plan)
    assert rep.context.output_of("d") == (11 + 21)


def test_independent_nodes_run_concurrently(executor_cls):
    # Two 0.2s sleeps with no edge between them should finish in ~0.2s, not ~0.4s.
    barrier = threading.Barrier(2, timeout=2)
    def slow(ctx):
        try:
            barrier.wait()          # only clears if both run at the same time
        except threading.BrokenBarrierError:
            return Result(ok=False, error="did not run concurrently")
        return Result(ok=True, output="done")
    plan = Plan("par",
                {"a": NodeConfig("a", slow), "b": NodeConfig("b", slow)}, ())
    rep = executor_cls(max_workers=2).run(plan)
    assert rep.completed  # barrier cleared => both were in flight together


def test_external_side_effects_serialized_by_default(executor_cls):
    # With allow_parallel_external=False, two EXTERNAL nodes must not overlap.
    active = {"n": 0, "max": 0}
    lock = threading.Lock()
    def ext(ctx):
        with lock:
            active["n"] += 1
            active["max"] = max(active["max"], active["n"])
        time.sleep(0.05)
        with lock:
            active["n"] -= 1
        return Result(ok=True, output="x")
    plan = Plan("ext",
                {"a": NodeConfig("a", ext, side_effect=SideEffect.EXTERNAL),
                 "b": NodeConfig("b", ext, side_effect=SideEffect.EXTERNAL)}, ())
    rep = executor_cls().run(plan)
    assert rep.completed
    assert active["max"] == 1   # never two external actions at once


def test_trace_is_append_only_and_replayable(executor_cls):
    rep = executor_cls().run(Plan("t", {"a": NodeConfig("a", ok(1))}, ()))
    seqs = [e.seq for e in rep.trace.events]
    assert seqs == sorted(seqs) == list(range(len(seqs)))
    assert "a" in rep.trace.replay()
