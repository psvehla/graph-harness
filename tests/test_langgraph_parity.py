"""Compare deterministic runs directly, including every transition and reason."""
from dataclasses import replace

import pytest

pytest.importorskip("langgraph.graph")
from graph_harness import ExecContext, Executor, NodeConfig, Plan, Result
from graph_harness.langgraph_executor import LangGraphExecutor


def compare(plan, **options):
    def run(backend):
        ctx = ExecContext()
        ctx.put("seed", 42)
        report = backend(**options).run(plan, ctx)
        assert report.context is ctx
        return report

    expected = run(Executor)
    actual = run(LangGraphExecutor)
    assert actual.state == expected.state
    assert actual.context.outputs == expected.context.outputs
    assert actual.plan.version == expected.plan.version
    assert actual.replans == expected.replans
    assert actual.trace.events == expected.trace.events
    return actual


def test_exception_retry_then_successful_patch():
    def fail(ctx):
        raise ValueError("broken")

    def patch(cfg):
        return replace(cfg, action=lambda ctx: Result(True, ctx.get("seed")))

    node = NodeConfig("a", fail, retry_limit=1, patch=patch)
    report = compare(Plan("patch", {"a": node}, ()))
    assert report.completed and report.context.output_of("a") == 42


@pytest.mark.parametrize("budget", [1, 2])
def test_replan_preserves_success_and_respects_budget(budget):
    def first(ctx):
        return Result(True, ctx.get("seed"))

    def last(ctx):
        return Result(True, ctx.output_of("first") + 1)

    def replan(plan, culprit, ctx):
        assert culprit == "bad"
        if plan.version == 1:
            return plan.replan(nodes=dict(plan.nodes), edges=plan.edges)
        return plan.replan(nodes={"first": plan.nodes["first"], "last": NodeConfig("last", last)},
                           edges=(("first", "last"),))

    nodes = {"first": NodeConfig("first", first),
             "bad": NodeConfig("bad", lambda ctx: Result(False), retry_limit=0)}
    report = compare(Plan("budget", nodes, (("first", "bad"),)),
                     replanner=replan, max_replans=budget)
    assert report.replans == budget
    assert report.completed == (budget == 2)
    assert report.context.output_of("last") == (43 if budget == 2 else None)
    assert sum(event.node == "first" for event in report.trace.events) == 3


def test_long_chain():
    names = [str(i) for i in range(400)]
    nodes = {v: NodeConfig(v, lambda ctx: Result(True)) for v in names}
    assert compare(Plan("chain", nodes, tuple(zip(names, names[1:])))).completed
