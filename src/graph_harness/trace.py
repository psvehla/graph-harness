"""Immutable, replayable execution trace (paper §6: "mutable history" is the
loop's third structural weakness — the harness fixes it by making history
append-only and inspectable).

Every state transition and every recovery decision is recorded with the plan
version that governed it, so a run can be replayed like a video instead of
reconstructed by archaeology on a rewritten context window.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Optional

from .states import NodeState, Outcome, RecoveryAction


@dataclass(frozen=True)
class Event:
    seq: int
    plan_version: int
    node: str
    frm: NodeState
    to: NodeState
    outcome: Optional[Outcome] = None
    recovery: Optional[RecoveryAction] = None
    reason: str = ""


class Trace:
    """Append-only log. Nothing here is ever mutated after the fact."""

    def __init__(self) -> None:
        self._events: List[Event] = []

    def record(self, **kw) -> None:
        self._events.append(Event(seq=len(self._events), **kw))

    @property
    def events(self) -> List[Event]:
        return list(self._events)

    def replay(self) -> str:
        """Human-readable replay. `print(trace.replay())` to watch the run."""
        lines = []
        for e in self._events:
            tag = f"v{e.plan_version}"
            move = f"{e.frm.value:>8} -> {e.to.value:<8}"
            extra = ""
            if e.outcome:
                extra += f"  [{e.outcome.value}]"
            if e.recovery:
                extra += f"  recovery:{e.recovery.value}"
            if e.reason:
                extra += f"  ({e.reason})"
            lines.append(f"{e.seq:>3} {tag}  {e.node:<14} {move}{extra}")
        return "\n".join(lines)

    def to_json(self) -> list:
        return [
            {
                "seq": e.seq,
                "plan_version": e.plan_version,
                "node": e.node,
                "from": e.frm.value,
                "to": e.to.value,
                "outcome": e.outcome.value if e.outcome else None,
                "recovery": e.recovery.value if e.recovery else None,
                "reason": e.reason,
            }
            for e in self._events
        ]
