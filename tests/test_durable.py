"""LangGraph persistence tests use a real file and fresh connections."""
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("langgraph.graph")
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import interrupt

from graph_harness import ExecContext, NodeConfig, Plan, Result, RecoveryAction
from graph_harness.langgraph_executor import LangGraphExecutor


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "runs.sqlite")


def test_dynamic_interrupt_pending_writes_and_history(db):
    calls = []

    def sibling(ctx):
        calls.append("sibling")
        ctx.put("saved", ctx.get("seed") + 1)
        return Result(True, 2)

    def review(ctx):
        return Result(True, interrupt({"question": "approve?"}))

    def join(ctx):
        return Result(True, [ctx.get("saved"), ctx.output_of("review"), ctx.output_of("sibling")])

    plan = Plan("review", {fn.__name__: NodeConfig(fn.__name__, fn)
                           for fn in [sibling, review, join]},
                (("sibling", "join"), ("review", "join")))
    ctx = ExecContext()
    ctx.put("seed", 5)
    with SqliteSaver.from_conn_string(db) as saver:
        thread = LangGraphExecutor().thread(plan, "t", saver)
        pause = thread.start(ctx)
        assert not pause.finished and pause.interrupts[0].value == {"question": "approve?"}
        with pytest.raises(ValueError, match="already exists"):
            thread.start()
        with pytest.raises(ValueError, match="require"):
            thread.resume()
    with SqliteSaver.from_conn_string(db) as saver:
        thread = LangGraphExecutor().thread(plan, "t", saver)
        assert thread.status().interrupts == pause.interrupts
        done = thread.resume(False)
        assert done.finished and done.report.completed
        assert done.report.context.output_of("join") == [6, False, 2]
        assert thread.resume().checkpoint_id == done.checkpoint_id
        history = list(thread.history())
        assert history[0].checkpoint_id == done.checkpoint_id
        assert history[-1].report.trace.events == []
        assert calls == ["sibling"]


def test_multiple_interrupts(db):
    def ask(name):
        return NodeConfig(name, lambda ctx: Result(True, interrupt(name)))

    plan = Plan("questions", {v: ask(v) for v in "ab"}, ())
    with SqliteSaver.from_conn_string(db) as saver:
        thread = LangGraphExecutor().thread(plan, "questions", saver)
        pending = thread.start().interrupts
        assert len(pending) == 2
        with pytest.raises(ValueError, match="per interrupt"):
            thread.resume(True)
        result = thread.resume({i.id: i.value.upper() for i in pending})
        assert result.report.context.outputs == {"a": "A", "b": "B"}


def test_static_breakpoint_and_validation(db):
    calls = []

    def action(ctx):
        calls.append("a")
        return Result(True)

    plan = Plan("stop", {"a": NodeConfig("a", action)}, ())
    with SqliteSaver.from_conn_string(db) as saver:
        executor = LangGraphExecutor()
        thread = executor.thread(plan, "t", saver, interrupt_before=["execute"])
        assert thread.start().next == ("execute",)
        assert not calls
        with pytest.raises(ValueError, match="revision"):
            executor.thread(plan, "t", saver, revision="changed").resume()
        with pytest.raises(ValueError, match="Plan"):
            executor.thread(Plan("stop", {}, ()), "t", saver).resume()
        with pytest.raises(LookupError):
            executor.thread(plan, "other", saver).resume()
        assert thread.resume().report.completed
        assert calls == ["a"]


def test_reopen_after_patch_and_replan(db):
    def fail(ctx):
        return Result(False, error="failure")

    def repaired(ctx):
        return Result(True, interrupt("replacement"))

    def patch(cfg):
        return replace(cfg, action=repaired)

    plan = Plan("p", {"a": NodeConfig("a", fail, retry_limit=0)}, ())
    replacement = plan.replan({"b": NodeConfig("b", fail, retry_limit=1, patch=patch)}, ())
    with SqliteSaver.from_conn_string(db) as saver:
        thread = LangGraphExecutor(replanner=lambda *_: replacement).thread(plan, "t", saver)
        assert thread.start().interrupts[0].value == "replacement"
    with SqliteSaver.from_conn_string(db) as saver:
        with pytest.raises(ValueError, match="plan_resolver"):
            LangGraphExecutor().thread(plan, "t", saver).resume("done")
        thread = LangGraphExecutor().thread(plan, "t", saver, plan_resolver=lambda *_: replacement)
        report = thread.resume("done").report
        assert report.completed and report.context.outputs == {"b": "done"}
        assert report.plan.version == 2 and report.replans == 1
        assert [e.recovery for e in report.trace.events if e.recovery] == [
            RecoveryAction.PATCH, RecoveryAction.REPLAN, RecoveryAction.REPLAN,
            RecoveryAction.RETRY, RecoveryAction.PATCH]


def test_hard_crash_then_fresh_process_resume(tmp_path):
    code = """
import os, sys
from pathlib import Path
from graph_harness import Plan, NodeConfig, Result
from graph_harness.langgraph_executor import LangGraphExecutor
from langgraph.checkpoint.sqlite import SqliteSaver

def first(ctx):
    with open("calls", "a") as log:
        log.write("first\\n")
    ctx.put("x", 40)
    return Result(True, 2)

def second(ctx):
    if sys.argv[1] == "crash":
        os._exit(73)
    return Result(True, ctx.get("x") + ctx.output_of("a"))

plan = Plan("job", {"a": NodeConfig("a", first), "b": NodeConfig("b", second)}, (("a", "b"),))
with SqliteSaver.from_conn_string("job.sqlite") as saver:
    thread = LangGraphExecutor().thread(plan, "id", saver)
    if sys.argv[1] == "crash":
        thread.start()
    else:
        report = thread.resume().report
        assert report.completed and report.context.output_of("b") == 42
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    for mode, expected in [("crash", 73), ("resume", 0)]:
        proc = subprocess.run([sys.executable, "-c", code, mode], cwd=tmp_path,
                              env=env, timeout=20)
        assert proc.returncode == expected
    assert (tmp_path / "calls").read_text().splitlines() == ["first"]


def test_failure_between_pending_writes_and_checkpoint(db):
    import sqlite3

    class BrokenSaver(SqliteSaver):
        def put(self, config, checkpoint, metadata, new_versions):
            if metadata["step"] == 2:  # worker finished, verifier has not run
                raise OSError("simulated disk failure")
            return super().put(config, checkpoint, metadata, new_versions)

    calls = []

    def worker(ctx):
        calls.append("work")
        return Result(True, 42)

    plan = Plan("pending", {"a": NodeConfig("a", worker)}, ())
    conn = sqlite3.connect(db, check_same_thread=False)
    try:
        with pytest.raises(OSError, match="disk failure"):
            LangGraphExecutor().thread(plan, "t", BrokenSaver(conn)).start()
    finally:
        conn.close()
    with SqliteSaver.from_conn_string(db) as saver:
        thread = LangGraphExecutor().thread(plan, "t", saver)
        assert not thread.status().finished
        assert thread.resume().report.context.output_of("a") == 42
    assert calls == ["work"]


def test_stream_events_across_resume(db):
    plan = Plan("stream", {"a": NodeConfig("a", lambda ctx: Result(True, interrupt("go?")))}, ())
    events = []
    with SqliteSaver.from_conn_string(db) as saver:
        thread = LangGraphExecutor().thread(plan, "stream", saver, on_event=events.append)
        pause = thread.start()
        assert events == pause.report.trace.events
        assert events == thread.resume(True).report.trace.events


def test_no_checkpoint_for_invalid_input(db):
    with SqliteSaver.from_conn_string(db) as saver:
        thread = LangGraphExecutor().thread(Plan("data", {}, ()), "data", saver)
        ctx = ExecContext()
        ctx.put("not-data", lambda: None)
        with pytest.raises(TypeError):
            thread.start(ctx)
        assert thread.start().report.completed
