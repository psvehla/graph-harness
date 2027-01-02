"""The factory control graph. Generated programs never run on the Python host."""
import json
import operator
import os
from pathlib import Path
import time
from threading import Lock
from typing import Annotated, TypedDict
from zipfile import ZipFile, ZIP_DEFLATED

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import Send

from . import agents as a
from . import browser


class Work(TypedDict):
    task: dict
    version: int
    brief: dict
    design: dict
    inputs: dict
    requirement: str


class State(TypedDict, total=False):
    requirement: str
    web: bool
    brief: dict
    research: dict
    design: dict
    version: int
    deliveries: Annotated[list[dict], operator.add]
    files: dict[str, str]
    tests: dict
    evidence: list[dict]
    audit: dict
    problem: str
    retry: int
    patched: bool
    passes: bool


def atomic(path: Path, content: str):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(content, encoding="utf-8")
    os.replace(temp, path)


class Factory:
    def __init__(self, folder, agent=a.ask, verify=None):
        self.folder = Path(folder)
        self.agent = agent
        self.verify = verify or browser.test
        self.lock = Lock()

    def log(self, node, status, detail=""):
        with self.lock:
            with (self.folder / "events.jsonl").open("a") as stream:
                stream.write(json.dumps(dict(time=time.time(), node=node,
                                             status=status, detail=detail)) + "\n")

    def call(self, name, role, prompt, schema, data, validate=None, web=False):
        self.log(name, "running", role)
        for attempt in range(2):
            try:
                answer = self.agent(role, prompt, schema, data, web=web)
                if validate:
                    validate(answer)
                self.log(name, "done")
                return answer
            except Exception as exc:
                if attempt:
                    self.log(name, "failed", str(exc)[:600])
                    raise
                self.log(name, "retry", str(exc)[:400])
                prompt += "\nCorrect the previous response error: " + str(exc)[:400]

    def save(self, name, obj):
        atomic(self.folder / name, json.dumps(obj, indent=2, ensure_ascii=False))

    def analyze(self, s: State):
        def check(b):
            if not b["title"].strip() or not 1 <= len(b["criteria"]) <= 8:
                raise ValueError("Expected 1 to 8 criteria and a title")
        brief = self.call("analysis", "Requirements analyst", a.BRIEF, a.Brief,
                          {"requirement": s["requirement"]}, check)
        self.save("brief.json", brief)
        return {"brief": brief}

    def research(self, s: State):
        findings = self.call("research", "Researcher", a.RESEARCH, a.Findings,
                             {"requirement": s["requirement"]}, web=s["web"])
        self.save("research.json", findings)
        return {"research": findings}

    def scope(self, s: State):
        return {"problem": " ".join(s["brief"]["blockers"])}

    def plan(self, s: State):
        version = s.get("version", 0) + 1
        data = {k: s[k] for k in ("requirement", "brief", "research")}
        if version > 1:
            data.update(previous=s["design"], failure=s["problem"], fixed_tests=s["tests"])
        design = self.call("plan", f"Architect · v{version}", a.PLAN, a.Design, data)
        self.save(f"plan-v{version}.json", design)
        return {"version": version, "design": design, "files": {}, "patched": False,
                "retry": 0, "problem": "", "passes": False, "audit": {}, "evidence": []}

    def dispatch(self, s: State):
        files = s["files"]
        ready = [t for t in s["design"]["tasks"] if t["id"] not in files
                 and set(t["requires"]) <= files.keys()]
        if not s.get("tests"):
            ready.append({"id": "qa", "requires": [], "scope": "Acceptance scenarios"})
        if not ready:
            raise RuntimeError("No runnable tasks in incomplete plan")
        return [Send("worker", Work(task=t, design=s["design"], brief=s["brief"],
                                  version=s["version"], requirement=s["requirement"],
                                  inputs={k: files[k] for k in t["requires"]})) for t in ready]

    def worker(self, w: Work):
        name = w["task"]["id"]
        if name == "qa":
            def coverage(suite):
                browser.validate(suite, len(w["brief"]["criteria"]))
            value = self.call(name, "Acceptance engineer", a.QA, a.Suite, w, coverage)
            self.save("tests.json", value)
        else:
            def nonempty(source):
                if not source["code"].strip() or source["code"].lstrip().startswith("```"):
                    raise ValueError("Supply raw, nonempty code")
            value = self.call(name, f"Developer · {name}", a.IMPLEMENT, a.Source,
                              w, nonempty)["code"]
        return {"deliveries": [{"version": w["version"], "id": name, "value": value}]}

    def join(self, s: State):
        files = dict(s["files"])
        tests = s.get("tests")
        for item in s["deliveries"]:
            if item["id"] == "qa":
                tests = item["value"]
            elif item["version"] == s["version"]:
                files[item["id"]] = item["value"]
        return {"files": files, "tests": tests}

    def integrate(self, s: State):
        self.log("integration", "running")
        html = browser.assemble(self.folder.name, s["brief"]["title"], s["design"], s["files"])
        atomic(self.folder / "candidate.html", html)
        self.log("integration", "done")
        return {"audit": {}, "problem": ""}

    def check(self, s: State):
        self.log("browser", "running", "Chrome · acceptance suite")
        checks = self.verify(self.folder / "candidate.html", s["tests"])
        failures = [c for c in checks if not c["ok"]]
        self.save("checks.json", checks)
        problem = json.dumps(failures)[:4000] if failures else ""
        self.log("browser", "failed" if failures else "done",
                 f"{len(checks)-len(failures)}/{len(checks)} checks passed")
        return {"evidence": checks, "problem": problem}

    def audit(self, s: State):
        data = {k: s[k] for k in ("requirement", "brief", "files", "tests", "evidence")}
        audit = self.call("audit", "Independent reviewer", a.REVIEW, a.Audit, data)
        self.save("audit.json", audit)
        return {"audit": audit}

    def gate(self, s: State):
        audit = s["audit"]
        passed = (len(s["evidence"]) == len(s["tests"]["scenarios"]) > 0 and
                  all(c["ok"] for c in s["evidence"]) and audit.get("verdict") == "accept"
                  and bool(audit.get("evidence")) and not audit.get("issues"))
        problem = "" if passed else s["problem"] or json.dumps(audit)
        self.log("verifier", "done" if passed else "failed", problem[:400])
        return {"passes": passed, "problem": problem}

    def retry(self, s: State):
        self.log("browser", "retry", "Recheck in a clean browser")
        return {"retry": 1}

    def patch(self, s: State):
        data = {k: s[k] for k in ("brief", "design", "files", "problem", "tests")}
        changes = self.call("patch", "Repair engineer", """Fix the root cause of the failure.
Return complete replacements only for affected existing files. Never hardcode tests or alter
the criteria, tests or plan. Give the actual code without fences.""", a.Changes, data)
        files = dict(s["files"])
        for change in changes["files"]:
            if change["id"] not in files or not change["code"].strip():
                raise ValueError("Invalid patch target or empty replacement")
            files[change["id"]] = change["code"]
        return {"files": files, "patched": True}

    def route(self, s: State):
        if s["passes"]:
            return "publish"
        if not s["retry"]:
            return "retry"
        if not s["patched"]:
            return "patch"
        return "plan" if s["version"] < 2 else "blocked"

    def publish(self, s: State):
        if not s["passes"]:
            raise RuntimeError("No verifier approval")
        self.log("release", "running")
        app = self.folder / "candidate.html"
        with ZipFile(self.folder / "release.tmp", "w", ZIP_DEFLATED) as archive:
            archive.write(app, "index.html")
            for name, code in s["files"].items():
                archive.writestr("src/" + name, code)
            for path in self.folder.glob("*.json"):
                if path.name != "status.json":
                    archive.write(path, "project/" + path.name)
        os.replace(self.folder / "release.tmp", self.folder / "release.zip")
        atomic(self.folder / "index.html", app.read_text())
        self.log("release", "done", "Verified local application")
        return {}

    def blocked(self, s: State):
        self.log("release", "blocked", s["problem"][:1000])
        return {}

    def graph(self, saver):
        g = StateGraph(State)
        for node in ("analyze", "research", "scope", "plan", "worker", "join",
                     "integrate", "check", "audit", "gate", "retry", "patch",
                     "publish", "blocked"):
            g.add_node(node, getattr(self, node))
        g.add_edge(START, "analyze")
        g.add_edge(START, "research")
        g.add_edge(["analyze", "research"], "scope")
        g.add_conditional_edges("scope", lambda s: "blocked" if s["problem"] else "plan")
        g.add_conditional_edges("plan", self.dispatch, ["worker"])
        g.add_edge("worker", "join")
        g.add_conditional_edges("join", lambda s: "integrate"
                                if len(s["files"]) == len(s["design"]["tasks"])
                                else self.dispatch(s), ["worker", "integrate"])
        g.add_edge("integrate", "check")
        g.add_conditional_edges("check", lambda s: "gate" if s["problem"] else "audit")
        g.add_edge("audit", "gate")
        g.add_conditional_edges("gate", self.route, ["retry", "patch", "plan", "publish", "blocked"])
        g.add_edge("retry", "check")
        g.add_edge("patch", "integrate")
        g.add_edge("publish", END)
        g.add_edge("blocked", END)
        return g.compile(checkpointer=saver)

    def run(self):
        request = json.loads((self.folder / "request.json").read_text())
        config = {"configurable": {"thread_id": self.folder.name},
                  "max_concurrency": 4, "recursion_limit": 100}
        with SqliteSaver.from_conn_string(str(self.folder / "checkpoints.sqlite")) as saver:
            graph = self.graph(saver)
            initial = request if saver.get_tuple(config) is None else None
            if initial is None:
                self.log("factory", "resume", "Restoring saved graph")
            return graph.invoke(initial, config, durability="sync")
