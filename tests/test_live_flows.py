"""Exercise the viewer's event source without binding a network port."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("langgraph.checkpoint.sqlite")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.live_flows import run_example


def collect(example, db=":memory:", answer=None):
    events = []

    def emit(kind, **data):
        events.append(dict(kind=kind, **data))

    run_example(example, "native", emit, db, "test", answer)
    return events


def test_research_workers_start_before_join():
    events = collect("research")
    phases = [e for e in events if e["kind"] == "phase"]
    assert [e["phase"] for e in phases] == [
        "schedule", "execute", "verify", "schedule", "execute", "execute",
        "execute", "verify", "schedule", "execute", "verify", "schedule",
        "execute", "verify", "schedule"]
    assert {e["task"] for e in phases[4:7]} == {"search_web", "search_docs", "search_code"}
    assert events[-1]["outputs"]["verify"]["n"] == 9


@pytest.mark.parametrize("variant, version", [("patch", 1), ("fallback", 2)])
def test_recovery_variants(variant, version):
    events = collect(variant)
    actions = [e["recovery"] for e in events if e.get("recovery") and e["state"] != "pending"]
    assert actions == ["retry", "retry", "patch"] + (["replan"] if version == 2 else [])
    assert events[-1]["completed"] and events[-1]["version"] == version


@pytest.mark.parametrize("answer, decision", [(True, "approved"), (False, "rejected")])
def test_live_review_resumes_only_review(tmp_path, answer, decision):
    db = str(tmp_path / "review.sqlite")
    pause = collect("review", db)[-1]
    assert pause["kind"] == "paused" and pause["request"]["draft"]
    events = collect("review", db, answer)
    assert [e["task"] for e in events if e.get("phase") == "execute"] == ["review"]
    assert events[-1]["outputs"]["review"] == decision


def test_monitor_keeps_unfinished_runs_and_claims_review_once():
    from examples.live_flows import Monitor

    monitor = Monitor()
    assert monitor.begin("review", "one", None)
    monitor.record("one", {"kind": "paused"})
    assert monitor.begin("review", "two", None)
    assert monitor.begin("review", "one", False)
    assert not monitor.begin("review", "one", True)
    revision, data = monitor.snapshot(-1)
    assert b'"one"' in data and b'"two"' in data
    monitor.record("one", {"kind": "finished"})
    _, data = monitor.snapshot(revision)
    assert b'"one"' not in data and b'"two"' in data


def test_checkpoint_and_worker_notifications():
    events = collect("patch")
    ids = [e["checkpoint_id"] for e in events if e["kind"] == "checkpoint"]
    assert ids and len(set(ids)) == len(ids)
    assert [e["task"] for e in events if e["kind"] == "worker_end"] == ["flaky"] * 4
