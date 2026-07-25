"""Node state machine and enumerations (paper §6.1, Def. 6.1 / 6.3).

The paper models each node with a small state machine and a per-node recovery
counter. We reproduce it faithfully.

    node state:      PENDING -> READY -> RUNNING -> EXECUTED   (terminal, success)
                                             \\-> FAILED -> (recovery) -> READY | ABORTED
    recovery state:  PRISTINE -> RETRIED -> PATCHED            (Def. 6.3 escalation)
    outcome space O: {SUCCESS, FAILURE}                        (Def. 3.1)
    side effect:     PURE < LOCAL < EXTERNAL                   (Principle 4)
"""
from __future__ import annotations
from enum import Enum


class NodeState(Enum):
    PENDING = "pending"     # exists in the plan, predecessors not yet all executed
    READY = "ready"         # all predecessors executed; eligible for dispatch (in U(S))
    RUNNING = "running"     # dispatched, action in flight
    EXECUTED = "executed"   # terminal: succeeded and satisfied its contract
    FAILED = "failed"       # action failed / contract unmet; hand to recovery layer
    ABORTED = "aborted"     # terminal: recovery ladder exhausted, cannot replan


TERMINAL = frozenset({NodeState.EXECUTED, NodeState.ABORTED})


class RecoveryState(Enum):
    """Per-node recovery counter that mechanically enforces the escalation
    invariant (Prop. 6.4): level i must be exhausted before level i+1."""
    PRISTINE = "pristine"   # no recovery attempted yet -> Level 1 (retry) available
    RETRIED = "retried"     # local retries exhausted -> Level 2 (patch) available
    PATCHED = "patched"     # patch applied and still failing -> Level 3 (replan)


class SideEffect(Enum):
    """Side-effect classification (Principle 4). Ordered by blast radius."""
    PURE = "pure"           # read-only, freely ret/re-runnable
    LOCAL = "local"         # mutates local state (files, working tree)
    EXTERNAL = "external"   # irreversible / observable outside (network, payments)


class Outcome(Enum):
    SUCCESS = "success"
    FAILURE = "failure"


class RecoveryAction(Enum):
    """Recovery action set R (Def. 6.3), one action per escalation level."""
    RETRY = "retry"         # Level 1 — re-run the node unchanged
    PATCH = "patch"         # Level 2 — re-run with a patched config, same plan
    REPLAN = "replan"       # Level 3 — abandon this plan version, request a new one
