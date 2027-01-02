"""Factory graph and recovery tests with isolated, deterministic agent responses."""
import json
from threading import Barrier
from zipfile import ZipFile

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("langgraph.checkpoint.sqlite")

from graph_factory import agents as a, browser
from graph_factory.pipeline import Factory
from graph_factory.__main__ import Projects


class Agents:
    def __init__(self):
        self.calls = []
        self.gate = Barrier(2, timeout=4)
        self.reject = False
        self.block = False

    def __call__(self, role, prompt, schema, data, web):
        self.calls.append(role)
        if schema in (a.Brief, a.Findings):
            self.gate.wait()
        if schema is a.Brief:
            return dict(title="Counter", assumptions=[], criteria=["Increment the count"],
                        blockers=["Needs a server"] if self.block else [])
        if schema is a.Findings:
            return dict(recommendations=["Use native controls"], sources=[], uncertainties=[])
        if schema is a.Design:
            return dict(interface="button#add", tasks=[
                dict(id="body.html", scope="button", requires=[]),
                dict(id="theme.css", scope="contrast", requires=[]),
                dict(id="app.js", scope="update", requires=["body.html"])])
        if schema is a.Source:
            name = data["task"]["id"]
            if name == "app.js":
                assert "body.html" in data["inputs"]
                return {"code": "document.querySelector('#add').onclick=e=>e.target.textContent='1'"}
            return {"code": "<button id=add>0</button>" if name == "body.html" else "body{color:navy}"}
        if schema is a.Suite:
            assert not data["inputs"]
            return dict(scenarios=[dict(name="Adds", criteria=[1], steps=[
                dict(action="click", selector="#add", value=""),
                dict(action="text", selector="#add", value="1")])])
        if schema is a.Changes:
            return dict(files=[dict(id="theme.css", code="body{color:black}")])
        if schema is a.Audit:
            return dict(verdict="reject" if self.reject else "accept",
                        issues=["Insufficient"] if self.reject else [], evidence=["Adds"])
        raise AssertionError(role)


def setup_job(folder, agent, verifier):
    factory = Factory(folder, agent, verifier)
    factory.save("request.json", {"requirement": "Make a counter", "web": False})
    return factory


def success(path, suite):
    return [dict(name="Adds", ok=True)]


def test_complete_and_export(tmp_path):
    result = setup_job(tmp_path, Agents(), success).run()
    assert result["passes"]
    with ZipFile(tmp_path / "release.zip") as release:
        assert release.read("index.html") == (tmp_path / "index.html").read_bytes()
        assert "src/app.js" in release.namelist()
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert [e["node"] for e in events[-3:]] == ["verifier", "release", "release"]


@pytest.mark.parametrize("audit_fails", [False, True])
def test_bounded_recovery_and_frozen_qa(tmp_path, audit_fails):
    agent = Agents()
    agent.reject = audit_fails
    def fail(*args):
        return [dict(name="Adds", ok=False, error="wrong result")]
    result = setup_job(tmp_path, agent, success if audit_fails else fail).run()
    assert not result["passes"] and result["version"] == 2
    assert agent.calls.count("Repair engineer") == 2
    assert agent.calls.count("Acceptance engineer") == 1
    assert not (tmp_path / "index.html").exists()
    assert not (tmp_path / "release.zip").exists()


def test_resume_at_interrupted_verification(tmp_path):
    agent = Agents()
    def crash(*args):
        raise RuntimeError("browser unavailable")
    with pytest.raises(RuntimeError, match="browser unavailable"):
        setup_job(tmp_path, agent, crash).run()
    assert not (tmp_path / "index.html").exists()
    result = Factory(tmp_path, agent, success).run()
    assert result["passes"]
    assert agent.calls.count("Developer · app.js") == 1


def test_unsupported_requirement_stops_before_planning(tmp_path):
    agent = Agents()
    agent.block = True
    assert setup_job(tmp_path, agent, success).run()["problem"] == "Needs a server"
    assert len(agent.calls) == 2


def test_invalid_plan_and_empty_suite_rejected():
    for name in ["../app.js", "app.js"]:
        tasks = [dict(id=k, scope="scope", requires=[]) for k in ("theme.css", "body.html", name)]
        if name == "app.js":
            tasks[2]["requires"] = [name]
        with pytest.raises(ValueError):
            a.Design(interface="Contract", tasks=tasks)
    with pytest.raises(ValueError):
        browser.validate({"scenarios": []}, 1)


def test_cannot_resume_outside_root(tmp_path):
    with pytest.raises(ValueError):
        Projects(tmp_path).start({"resume": "../outside"})
