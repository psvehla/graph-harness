"""Example 2 — the escalation ladder in action: retry -> patch -> replan.

A flaky node fails a few times. Watch the recovery layer walk the ladder instead
of retrying forever (the loop's "unbounded recovery" flaw):

    Level 1  retry   the node unchanged, up to retry_limit
    Level 2  patch   re-run with a repaired config (here: a longer timeout)
    Level 3  replan  mint plan v2 with a fallback node

In this run the Level-2 patch (bumping the timeout to 5s) repairs the node, so it
reaches EXECUTED at Level 2 and never needs the replanner. The replanner is still
wired up as the Level-3 safety net — set `PATCH_FIXES_IT = False` below to make
the patch insufficient and watch the ladder climb all the way to a replan.

The escalation is enforced structurally by the per-node recovery counter, so a
node can never spin in Level 1 forever, and can never jump straight to Level 3.

Run it:  python examples/02_bounded_recovery.py
"""

# Flip to False to make the Level-2 patch insufficient and force a Level-3 replan.
PATCH_FIXES_IT = True
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from graph_harness import Plan, NodeConfig, Executor, Result


class Flaky:
    """Fails until it has been called `succeed_after` times AND the timeout has
    been bumped by a Level-2 patch. Forces the ladder to climb all the way."""
    def __init__(self, patch_fixes_it=PATCH_FIXES_IT):
        self.patch_fixes_it = patch_fixes_it
        self.calls = 0

    def __call__(self, ctx):
        self.calls += 1
        timeout = ctx.get("timeout", 1)
        need = 5 if self.patch_fixes_it else 999   # if the patch can't reach `need`, we replan
        if timeout < need:
            return Result(ok=False, error=f"timeout={timeout}s too short (call {self.calls})")
        return Result(ok=True, output=f"succeeded on call {self.calls} with timeout={timeout}")


def bump_timeout(cfg):
    """Level-2 patch transform: return a new config whose action sees timeout=5."""
    inner = cfg.action
    def patched(ctx):
        ctx.put("timeout", 5)
        return inner(ctx)
    return NodeConfig(cfg.name, patched, retry_limit=cfg.retry_limit,
                      side_effect=cfg.side_effect, contract=cfg.contract, patch=cfg.patch)


def build_plan(patch_fixes_it=PATCH_FIXES_IT):
    return Plan(
        id="recovery-demo",
        nodes={
            "flaky": NodeConfig("flaky", Flaky(patch_fixes_it), retry_limit=2, patch=bump_timeout),
        },
        edges=(),
    )


def replanner(failed_plan, culprit, ctx):
    """Level 3: replace the doomed node with a fallback that just works."""
    def fallback(ctx):
        return Result(ok=True, output="fallback path taken")
    return failed_plan.replan(
        nodes={"flaky": NodeConfig("flaky", fallback)},
        edges=(),
    )


if __name__ == "__main__":
    report = Executor(replanner=replanner).run(build_plan())
    print(report.summary())
    print("\n--- replay (watch the ladder climb) ---")
    print(report.trace.replay())
