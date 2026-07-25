"""The execution plan Pi = (id, version, V, E, sigma, kappa)  (paper §5, Def. 5.1).

The plan is an *immutable commitment* for the lifetime of a version (Def. 5.2,
Principle 2 "Stable Execution Commitment"). The only way to get a different
structure (V, E) is to mint a new version via `replan()` — never by mutating a
live plan.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Callable, Mapping, Optional, Tuple

from .states import SideEffect


@dataclass(frozen=True)
class Result:
    """What a node action returns."""
    ok: bool
    output: object = None
    error: str = ""


@dataclass(frozen=True)
class NodeConfig:
    """sigma(v): the configuration attached to a node.

    `action` is the unit of work: a pure function of the execution context that
    returns a Result. `contract` is the per-node output contract kappa_v.
    """
    name: str
    action: Callable[["ExecContext"], Result]
    retry_limit: int = 2                          # Level-1 budget (Bounded Recovery)
    side_effect: SideEffect = SideEffect.PURE
    contract: Optional[Callable[[object], bool]] = None   # kappa_v; None => always ok
    patch: Optional[Callable[["NodeConfig"], "NodeConfig"]] = None  # Level-2 transform


class Plan:
    """An immutable execution plan. Structure (V, E) is frozen for a version."""

    __slots__ = ("id", "version", "_nodes", "_edges", "contract")

    def __init__(
        self,
        id: str,
        nodes: Mapping[str, NodeConfig],
        edges: Tuple[Tuple[str, str], ...],
        contract: Optional[Callable[[Mapping[str, object]], bool]] = None,
        version: int = 1,
    ):
        object.__setattr__(self, "id", id)
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "_nodes", MappingProxyType(dict(nodes)))
        object.__setattr__(self, "_edges", tuple(edges))
        object.__setattr__(self, "contract", contract)
        self.validate()

    # --- read-only structure -------------------------------------------------
    @property
    def nodes(self) -> Mapping[str, NodeConfig]:
        return self._nodes

    @property
    def edges(self) -> Tuple[Tuple[str, str], ...]:
        return self._edges

    def predecessors(self, v: str):
        return {u for (u, w) in self._edges if w == v}

    def successors(self, v: str):
        return {w for (u, w) in self._edges if u == v}

    def roots(self):
        return {v for v in self._nodes if not self.predecessors(v)}

    # --- invariants ----------------------------------------------------------
    def validate(self) -> None:
        """(V, E) must be a DAG over declared nodes. Acyclicity is what makes
        termination provable together with bounded recovery (paper §6.4)."""
        for (u, w) in self._edges:
            if u not in self._nodes or w not in self._nodes:
                raise ValueError(f"edge ({u}->{w}) references an unknown node")
        # Kahn's algorithm: if we can topologically order every node, it's acyclic.
        indeg = {v: len(self.predecessors(v)) for v in self._nodes}
        ready = [v for v, d in indeg.items() if d == 0]
        seen = 0
        while ready:
            v = ready.pop()
            seen += 1
            for w in self.successors(v):
                indeg[w] -= 1
                if indeg[w] == 0:
                    ready.append(w)
        if seen != len(self._nodes):
            raise ValueError("plan is cyclic; Graph Harness requires a static DAG")

    # --- Principle 2: a new structure is a NEW version, never a mutation -----
    def replan(
        self,
        nodes: Mapping[str, NodeConfig],
        edges: Tuple[Tuple[str, str], ...],
        contract=None,
    ) -> "Plan":
        """Mint plan version v+1. The old version is left untouched, so the audit
        trail of "which plan governed which actions" stays reconstructible."""
        return Plan(
            id=self.id,
            nodes=nodes,
            edges=edges,
            contract=contract if contract is not None else self.contract,
            version=self.version + 1,
        )

    def __repr__(self) -> str:
        return f"Plan(id={self.id!r}, v{self.version}, |V|={len(self._nodes)}, |E|={len(self._edges)})"
