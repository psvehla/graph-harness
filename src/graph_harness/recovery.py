"""The recovery layer (paper §6.3, Def. 6.3 + Prop. 6.4).

Recovery is a *separate layer* from execution (Principle 1, three-layer
separation) and follows a strict escalation ladder (Principle 3, Bounded
Recovery). The escalation invariant is enforced mechanically by a per-node
recovery counter:

    recovery_state[v] in { PRISTINE, RETRIED, PATCHED }

    Level 1  local retry     (up to config.retry_limit)   PRISTINE
    Level 2  local patch      (re-run with patched config)  RETRIED
    Level 3  request replan   (new plan version)            PATCHED

Level i must be exhausted before level i+1. Skipping levels is prohibited. This
is what makes both the "infinite retry loop" and "premature replan" pathologies
structurally impossible.
"""
from __future__ import annotations
from typing import Dict

from .plan import NodeConfig
from .states import RecoveryAction, RecoveryState


class RecoveryLayer:
    """Decoupled from the executor. It may read a failure, but the *action* it
    returns is fixed by the ladder — never a free LLM choice."""

    def __init__(self, plan_nodes: Dict[str, NodeConfig]) -> None:
        self._cfg = plan_nodes
        self.recovery_state: Dict[str, RecoveryState] = {
            v: RecoveryState.PRISTINE for v in plan_nodes
        }
        self.retries: Dict[str, int] = {v: 0 for v in plan_nodes}

    def decide(self, v: str) -> RecoveryAction:
        """Return the next recovery action for a failed node, advancing its
        escalation state. Enforces Prop. 6.4."""
        cfg = self._cfg[v]
        rs = self.recovery_state[v]

        if rs is RecoveryState.PRISTINE:
            if self.retries[v] < cfg.retry_limit:
                self.retries[v] += 1
                return RecoveryAction.RETRY            # Level 1
            self.recovery_state[v] = RecoveryState.RETRIED
            rs = RecoveryState.RETRIED

        if rs is RecoveryState.RETRIED:
            self.recovery_state[v] = RecoveryState.PATCHED
            # Level 2 is only meaningful if the node declares a patch transform;
            # if it doesn't, the ladder immediately escalates on the next failure.
            return RecoveryAction.PATCH                # Level 2

        # rs is PATCHED — Level 2 applied and still failing.
        return RecoveryAction.REPLAN                   # Level 3

    def patched_config(self, v: str) -> NodeConfig:
        cfg = self._cfg[v]
        return cfg.patch(cfg) if cfg.patch else cfg
