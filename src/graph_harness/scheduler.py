"""The ready-set scheduler (paper §3, Def. 3.1; §6.1).

    U(S) = { v in V | s_v = READY  and  for all (u,v) in E: s_u = EXECUTED }

This single function is the whole thesis of the paper. The Agent Loop is a
scheduler with `|U(S)| = 1` and an *opaque* policy (an LLM inference). The Graph
Harness makes the policy explicit — dispatch **every** ready node — so
`|U(S)| >= 1`, which is what unlocks constructive parallelism.
"""
from __future__ import annotations
from typing import Dict, List

from .plan import Plan
from .states import NodeState


def promote_ready(plan: Plan, state: Dict[str, NodeState]) -> List[str]:
    """PENDING -> READY for every node whose predecessors have all EXECUTED.
    Returns the nodes that were newly promoted (for tracing)."""
    promoted = []
    for v in plan.nodes:
        if state[v] is NodeState.PENDING and all(
            state[u] is NodeState.EXECUTED for u in plan.predecessors(v)
        ):
            state[v] = NodeState.READY
            promoted.append(v)
    return promoted


def ready_set(plan: Plan, state: Dict[str, NodeState]) -> List[str]:
    """U(S): the nodes currently eligible for dispatch. Cardinality can exceed 1
    — that is the difference from the Agent Loop."""
    return [v for v in plan.nodes if state[v] is NodeState.READY]


def is_stuck(plan: Plan, state: Dict[str, NodeState]) -> bool:
    """No node is EXECUTED-terminal-complete, none is READY/RUNNING, yet some
    node never executed. The plan cannot make progress -> escalate to replan."""
    if all(state[v] is NodeState.EXECUTED for v in plan.nodes):
        return False
    return not any(
        state[v] in (NodeState.READY, NodeState.RUNNING) for v in plan.nodes
    )
