import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from graph_harness import NodeConfig, Result, RecoveryLayer, RecoveryAction
from graph_harness.states import RecoveryState


def noop(ctx):
    return Result(ok=False, error="always fails")


def test_ladder_climbs_in_order():
    cfg = {"x": NodeConfig("x", noop, retry_limit=2)}
    r = RecoveryLayer(cfg)
    # Level 1 twice (retry_limit=2), then Level 2, then Level 3.
    assert r.decide("x") is RecoveryAction.RETRY
    assert r.decide("x") is RecoveryAction.RETRY
    assert r.decide("x") is RecoveryAction.PATCH
    assert r.decide("x") is RecoveryAction.REPLAN
    # and it stays at REPLAN — never climbs back down
    assert r.decide("x") is RecoveryAction.REPLAN


def test_zero_retry_limit_skips_straight_to_patch():
    cfg = {"x": NodeConfig("x", noop, retry_limit=0)}
    r = RecoveryLayer(cfg)
    assert r.decide("x") is RecoveryAction.PATCH
    assert r.decide("x") is RecoveryAction.REPLAN


def test_recovery_state_is_monotonic():
    cfg = {"x": NodeConfig("x", noop, retry_limit=1)}
    r = RecoveryLayer(cfg)
    order = [RecoveryState.PRISTINE, RecoveryState.RETRIED, RecoveryState.PATCHED]
    seen = [r.recovery_state["x"]]
    for _ in range(4):
        r.decide("x")
        seen.append(r.recovery_state["x"])
    # states only ever advance, never regress
    idx = [order.index(s) for s in seen]
    assert idx == sorted(idx)
