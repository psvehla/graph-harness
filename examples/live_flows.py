"""Serve the interactive example viewer on loopback: python -m examples.live_flows."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Condition, Lock
import time
from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.sqlite import SqliteSaver

from graph_harness.langgraph_executor import LangGraphExecutor

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = import_module("examples.01_research_pipeline")
RECOVERY = import_module("examples.02_bounded_recovery")
REVIEW = import_module("examples.03_durable_review")
SOURCES = {"/" + name: ROOT / name for name in (
    "src/graph_harness/langgraph_executor.py", "examples/01_research_pipeline.py",
    "examples/02_bounded_recovery.py", "examples/03_durable_review.py")}
PACES = {"normal": 0.38, "slow": 0.85, "native": 0}


class Monitor:
    """Keep the latest run per example plus any older unfinished runs."""

    def __init__(self):
        self.changed = Condition()
        self.revision = 0
        self.runs = {}
        self.latest = {}

    def begin(self, example, run_id, answer):
        with self.changed:
            if answer is None:
                self.latest[example] = run_id
                self.runs[run_id] = {"example": example, "events": []}
            elif run_id not in self.runs or self.runs[run_id]["events"][-1]["kind"] != "paused":
                return False
            self.record(run_id, {"kind": "start" if answer is None else "resume"})
            return True

    def record(self, run_id, event):
        with self.changed:
            self.runs[run_id]["events"].append(dict(event, at=time.time()))
            for key, run in list(self.runs.items()):
                if (key != self.latest[run["example"]] and
                        run["events"][-1]["kind"] in ("finished", "error")):
                    del self.runs[key]
            self.revision += 1
            self.changed.notify_all()

    def snapshot(self, previous):
        with self.changed:
            if not self.changed.wait_for(lambda: previous != self.revision, timeout=10):
                return previous, b": heartbeat\n\n"
            return self.revision, b"data: " + json.dumps(self.runs).encode() + b"\n\n"


class ObservedSaver(SqliteSaver):
    """Report a checkpoint only once the underlying save has succeeded."""

    def put(self, config, checkpoint, metadata, new_versions):
        result = super().put(config, checkpoint, metadata, new_versions)
        self.notify("checkpoint", checkpoint_id=checkpoint["id"], step=metadata["step"])
        return result


class LiveEvents(BaseCallbackHandler):
    """Forward actual node starts, including simultaneous Send workers."""
    raise_error = True

    def __init__(self, send, delay):
        self.send = send
        self.delay = delay
        self.workers = {}
        self.lock = Lock()

    def on_chain_start(self, serialized, inputs, *, run_id, name=None, metadata=None, **kwargs):
        if name in ("schedule", "execute", "verify", "replan") and (
                metadata or {}).get("langgraph_node") == name:
            if name == "execute":
                with self.lock:
                    self.workers[run_id] = inputs["name"]
            self.send("phase", phase=name, task=inputs.get("name"))
            if self.delay:
                time.sleep(self.delay)

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        with self.lock:
            task = self.workers.pop(run_id, None)
        if task:
            self.send("worker_end", task=task)

    def transition(self, event):
        self.send("transition", task=event.node, state=event.to.value,
                  version=event.plan_version, reason=event.reason,
                  recovery=event.recovery.value if event.recovery else None)


def run_example(example, pace, send, database, run_id, answer=None):
    if example == "research":
        plan = RESEARCH.plan
        executor = LangGraphExecutor(allow_parallel_external=True)
    elif example in ("patch", "fallback"):
        plan = RECOVERY.build_plan(patch_fixes_it=example == "patch")
        executor = LangGraphExecutor(replanner=RECOVERY.replanner)
    elif example == "review":
        plan = REVIEW.build_plan()
        executor = LangGraphExecutor()
    else:
        raise ValueError("Unknown example")
    events = LiveEvents(send, PACES[pace])
    with ObservedSaver.from_conn_string(database) as saver:
        saver.notify = send
        thread = executor.thread(plan, run_id, saver, callbacks=[events],
                                 on_event=events.transition)
        checkpoint = thread.start() if answer is None else thread.resume(answer)
        if checkpoint.interrupts:
            send("paused", run_id=run_id, request=checkpoint.interrupts[0].value)
        else:
            report = checkpoint.report
            send("finished", completed=report.completed, outputs=report.context.outputs,
                 version=report.plan.version, replans=report.replans)


class Viewer(BaseHTTPRequestHandler):
    def stream_dashboard(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        revision = -1
        try:
            while True:
                revision, data = self.server.monitor.snapshot(revision)
                self.wfile.write(data)
                self.wfile.flush()
        except ConnectionError:
            pass

    def do_GET(self):
        if self.path == "/events":
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.send_error(403)
            return self.stream_dashboard()
        if self.path in ("/dashboard", "/docs/dashboard.html"):
            body = (ROOT / "docs/dashboard.html").read_bytes()
            mime = "text/html"
        elif self.path in ("/", "/docs/agent-flows.html"):
            page = (ROOT / "docs/agent-flows.html").read_bytes()
            body = page.replace(b'data-live="off"', b'data-live="on"')
            mime = "text/html"
        elif self.path in SOURCES:
            body = SOURCES[self.path].read_bytes()
            mime = "text/plain"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if (self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host
                or self.headers.get("X-Graph-Harness") != "run"):
            return self.send_error(403)
        match = re.fullmatch(r"/run/(research|patch|fallback|review)/(normal|slow|native)"
                             r"(?:/([a-f0-9]{32})/(approve|reject))?", self.path)
        if not match:
            return self.send_error(404)
        example, pace, prior, decision = match.groups()
        if prior and example != "review":
            return self.send_error(400)
        run_id = prior or uuid4().hex
        answer = decision == "approve" if prior else None
        db = str(self.server.database) if example == "review" else ":memory:"
        if not self.server.monitor.begin(example, run_id, answer):
            return self.send_error(409, "Review already answered or expired")
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        lock = Lock()
        started = time.monotonic()

        def send(kind, **fields):
            with lock:
                event = dict(kind=kind, seconds=round(time.monotonic() - started, 3), **fields)
                self.server.monitor.record(run_id, event)
                # Keep the demo running if the operator changes pages.
                try:
                    self.wfile.write((json.dumps(event) + "\n").encode())
                    self.wfile.flush()
                except ConnectionError:
                    pass

        try:
            run_example(example, pace, send, db, run_id, answer)
        except Exception as exc:
            send("error", message=str(exc))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", args.port), Viewer) as server:
        server.monitor = Monitor()
        server.database = Path(directory) / "reviews.sqlite"
        print(f"Agent flows at http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
