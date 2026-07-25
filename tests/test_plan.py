import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import pytest
from graph_harness import Plan, NodeConfig, Result


def noop(ctx):
    return Result(ok=True, output=None)


def n(name):
    return NodeConfig(name, noop)


def test_dag_is_accepted():
    p = Plan("p", {"a": n("a"), "b": n("b")}, (("a", "b"),))
    assert p.predecessors("b") == {"a"}
    assert p.successors("a") == {"b"}
    assert p.roots() == {"a"}


def test_cycle_is_rejected():
    with pytest.raises(ValueError, match="cyclic"):
        Plan("p", {"a": n("a"), "b": n("b")}, (("a", "b"), ("b", "a")))


def test_edge_to_unknown_node_is_rejected():
    with pytest.raises(ValueError, match="unknown node"):
        Plan("p", {"a": n("a")}, (("a", "ghost"),))


def test_replan_bumps_version_and_leaves_original_untouched():
    p1 = Plan("p", {"a": n("a")}, ())
    p2 = p1.replan(nodes={"a": n("a"), "b": n("b")}, edges=(("a", "b"),))
    assert p1.version == 1 and len(p1.nodes) == 1
    assert p2.version == 2 and len(p2.nodes) == 2
    assert p2.id == p1.id


def test_plan_structure_is_immutable():
    p = Plan("p", {"a": n("a")}, ())
    with pytest.raises(TypeError):
        p.nodes["b"] = n("b")          # MappingProxyType blocks writes
