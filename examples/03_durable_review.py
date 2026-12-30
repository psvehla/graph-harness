"""Run once with 'start', then again with 'approve' or 'reject'."""
import argparse

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import interrupt

from graph_harness import NodeConfig, Plan, Result, contracts
from graph_harness.langgraph_executor import LangGraphExecutor


def draft(ctx):
    return Result(True, "Release notes ready for review")


def review(ctx):
    decision = interrupt({"draft": ctx.output_of("draft"), "question": "Approve?"})
    return Result(True, "approved" if decision is True else "rejected")


def build_plan():
    return Plan("review", {
        "draft": NodeConfig("draft", draft, contract=contracts.non_empty()),
        "review": NodeConfig("review", review, contract=lambda x: x in ("approved", "rejected")),
    }, (("draft", "review"),))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["start", "status", "resume", "approve", "reject"])
    parser.add_argument("--db", default="review.sqlite")
    parser.add_argument("--thread", default="review-1")
    args = parser.parse_args()
    plan = build_plan()

    with SqliteSaver.from_conn_string(args.db) as saver:
        thread = LangGraphExecutor().thread(plan, args.thread, saver, on_event=print)
        if args.command == "start":
            checkpoint = thread.start()
        elif args.command == "status":
            checkpoint = thread.status()
        elif args.command == "resume":
            checkpoint = thread.resume()
        else:
            checkpoint = thread.resume(args.command == "approve")
        print(checkpoint.report.summary())
        for request in checkpoint.interrupts:
            print("Waiting for review", request.value)
        if checkpoint.finished:
            print("Decision", checkpoint.report.context.output_of("review"))


if __name__ == "__main__":
    main()
