"""Output contracts kappa (paper §5, Def. 5.1; Principle 1 "Controllability First").

A contract is a predicate on a node's output. A node only reaches EXECUTED if its
action succeeds *and* its contract holds. This is the mechanism behind the repo's
one hard rule: **a `passes: true` must arrive through an explicit verifier edge,
never the node's own self-assessment.** The contract is that verifier, expressed
as data rather than trust.
"""
from __future__ import annotations
from typing import Callable, Iterable


def always() -> Callable[[object], bool]:
    return lambda _out: True


def non_empty() -> Callable[[object], bool]:
    return lambda out: out is not None and len(out) > 0 if hasattr(out, "__len__") else out is not None


def is_instance(*types) -> Callable[[object], bool]:
    return lambda out: isinstance(out, types)


def satisfies(pred: Callable[[object], bool]) -> Callable[[object], bool]:
    return pred


def all_of(*preds: Callable[[object], bool]) -> Callable[[object], bool]:
    return lambda out: all(p(out) for p in preds)


def any_of(*preds: Callable[[object], bool]) -> Callable[[object], bool]:
    return lambda out: any(p(out) for p in preds)


def in_range(lo, hi) -> Callable[[object], bool]:
    return lambda out: lo <= out <= hi


def has_keys(keys: Iterable[str]) -> Callable[[object], bool]:
    keys = tuple(keys)
    return lambda out: isinstance(out, dict) and all(k in out for k in keys)
