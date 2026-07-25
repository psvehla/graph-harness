import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from graph_harness import (
    Plan, NodeConfig, Result, NodeState, promote_ready, ready_set, is_stuck,
)


def noop(ctx):
    return Result(ok=True)


def diamond():
    #   a -> b -> d
    #    \-> c ->/
    nodes = {k: NodeConfig(k, noop) for k in "abcd"}
    edges = (("a", "b"), ("a", "c"), ("b", "d"), ("c", "d"))
    return Plan("diamond", nodes, edges)


def test_only_roots_are_ready_initially():
    p = diamond()
    state = {v: NodeState.PENDING for v in p.nodes}
    promote_ready(p, state)
    assert ready_set(p, state) == ["a"]


def test_frontier_widens_to_both_branches():
    p = diamond()
    state = {v: NodeState.PENDING for v in p.nodes}
    promote_ready(p, state)
    state["a"] = NodeState.EXECUTED
    promote_ready(p, state)
    # both b and c become ready at once — |U(S)| = 2, impossible in a loop
    assert set(ready_set(p, state)) == {"b", "c"}


def test_join_waits_for_all_predecessors():
    p = diamond()
    state = {v: NodeState.PENDING for v in p.nodes}
    state["a"] = NodeState.EXECUTED
    state["b"] = NodeState.EXECUTED   # c NOT done yet
    promote_ready(p, state)
    assert "d" not in ready_set(p, state)
    state["c"] = NodeState.EXECUTED
    promote_ready(p, state)
    assert ready_set(p, state) == ["d"]


def test_is_stuck_detects_dead_frontier():
    p = diamond()
    state = {v: NodeState.PENDING for v in p.nodes}
    state["a"] = NodeState.FAILED     # nothing ready, nothing running, not all done
    assert is_stuck(p, state) is True
