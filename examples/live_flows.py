"""Serve the interactive example viewer on loopback: python -m examples.live_flows."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Lock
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


class LiveEvents(BaseCallbackHandler):
    """Forward actual node starts, including simultaneous Send workers."""
    raise_error = True

    def __init__(self, send, delay):
        self.send = send
        self.delay = delay

    def on_chain_start(self, serialized, inputs, *, name=None, metadata=None, **kwargs):
        if name in ("schedule", "execute", "verify", "replan") and (
                metadata or {}).get("langgraph_node") == name:
            self.send("phase", phase=name, task=inputs.get("name"))
            if self.delay:
                time.sleep(self.delay)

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
    with SqliteSaver.from_conn_string(database) as saver:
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
    # Only the example page and its four source links are public.
    def do_GET(self):
        if self.path in ("/", "/docs/agent-flows.html"):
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
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        lock = Lock()
        started = time.monotonic()

        def send(kind, **fields):
            with lock:
                event = dict(kind=kind, seconds=round(time.monotonic() - started, 3), **fields)
                self.wfile.write((json.dumps(event) + "\n").encode())
                self.wfile.flush()

        try:
            run_example(example, pace, send, db, run_id, answer)
        except ConnectionError:
            return
        except Exception as exc:
            send("error", message=str(exc))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", args.port), Viewer) as server:
        server.database = Path(directory) / "reviews.sqlite"
        print(f"Agent flows at http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
