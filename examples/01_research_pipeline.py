"""Example 1 — a research pipeline that fans out and joins.

This is the canonical shape the paper contrasts with the Agent Loop. In a loop,
the three `search_*` steps would run one after another because the loop can only
hold one action in flight. Here they share no edges, so the scheduler's ready set
contains all three at once and they run in parallel — "constructive parallelism":
the concurrency falls out of the graph structure, nobody wrote a thread by hand.

    plan (v1):

        gather ──▶ search_web  ──┐
               ──▶ search_docs ──┼──▶ synthesize ──▶ verify
               ──▶ search_code ──┘

Run it:  python examples/01_research_pipeline.py
"""
import sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from graph_harness import Plan, NodeConfig, Executor, Result, contracts, SideEffect


def gather(ctx):
    ctx.put("question", "how do structured harnesses beat the agent loop?")
    return Result(ok=True, output="ready")


def _searcher(source, latency, hits):
    def run(ctx):
        time.sleep(latency)          # pretend this is a network call
        return Result(ok=True, output={"source": source, "hits": hits})
    return run


def synthesize(ctx):
    web = ctx.output_of("search_web")["hits"]
    docs = ctx.output_of("search_docs")["hits"]
    code = ctx.output_of("search_code")["hits"]
    return Result(ok=True, output={"n": web + docs + code, "q": ctx.get("question")})


def verify(ctx):
    draft = ctx.output_of("synthesize")
    # an explicit verifier edge: `passes` only if enough evidence was gathered
    return Result(ok=draft["n"] >= 5, output=draft, error="not enough evidence")


plan = Plan(
    id="research",
    nodes={
        "gather":      NodeConfig("gather", gather),
        "search_web":  NodeConfig("search_web", _searcher("web", 0.30, 4),
                                  side_effect=SideEffect.EXTERNAL),
        "search_docs": NodeConfig("search_docs", _searcher("docs", 0.30, 3),
                                  side_effect=SideEffect.EXTERNAL),
        "search_code": NodeConfig("search_code", _searcher("code", 0.30, 2),
                                  side_effect=SideEffect.EXTERNAL),
        "synthesize":  NodeConfig("synthesize", synthesize,
                                  contract=contracts.has_keys(["n", "q"])),
        "verify":      NodeConfig("verify", verify),
    },
    edges=(
        ("gather", "search_web"),
        ("gather", "search_docs"),
        ("gather", "search_code"),
        ("search_web", "synthesize"),
        ("search_docs", "synthesize"),
        ("search_code", "synthesize"),
        ("synthesize", "verify"),
    ),
)


if __name__ == "__main__":
    # allow_parallel_external=True: the three searches are independent reads.
    t0 = time.perf_counter()
    report = Executor(allow_parallel_external=True).run(plan)
    wall = time.perf_counter() - t0

    print(report.summary())
    print(f"\nwall clock: {wall:.2f}s  (three 0.30s searches ran concurrently,")
    print(" so total is ~0.3s, not ~0.9s — the parallelism came from the graph)\n")
    print("verified answer:", report.context.output_of("verify"))
    print("\n--- replay ---")
    print(report.trace.replay())
