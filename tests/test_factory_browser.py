"""Opt-in integration tests. Requires local Chrome and a loopback socket."""
import os
from threading import Thread

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("FACTORY_BROWSER_TESTS") != "1",
                                reason="Set FACTORY_BROWSER_TESTS=1 to run Chrome")
pytest.importorskip("playwright.sync_api")
pytest.importorskip("langgraph.checkpoint.sqlite")

from playwright.sync_api import sync_playwright, expect
from graph_factory import browser
from graph_factory import __main__ as web
from test_graph_factory import Agents


def test_submit_and_launch(tmp_path, monkeypatch):
    original = web.Factory
    agent = Agents()
    monkeypatch.setattr(web, "Factory", lambda folder: original(folder, agent))
    with web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler) as server:
        server.projects = web.Projects(tmp_path)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                chrome = pw.chromium.launch(channel="chrome", chromium_sandbox=True)
                page = chrome.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.locator("#create").click()
                page.locator("#requirement").fill("Make a simple working counter")
                page.locator("#submit").click()
                expect(page.locator("#status")).to_have_text("Released", timeout=20000)
                with page.expect_popup() as popup:
                    page.locator("#launch").click()
                button = popup.value.frame_locator("iframe").locator("#add")
                button.click()
                expect(button).to_have_text("1")
                chrome.close()
        finally:
            server.shutdown()


def test_toggle_disappearing_filtered_row(tmp_path):
    files = {"body.html": '<input type="checkbox"><input type="checkbox">',
             "theme.css": "body{color:black}",
             "app.js": "document.querySelector('input').onchange=e=>e.target.remove();"}
    tasks = [dict(id=name, requires=[]) for name in files]
    path = tmp_path / "index.html"
    path.write_text(browser.assemble("book", "Books", dict(tasks=tasks), files))
    suite = dict(scenarios=[dict(name="filter", steps=[
        dict(action="check", selector="input:first-child", value=""),
        dict(action="count", selector="input:not(:checked)", value="1")])])
    results = browser.test(path, suite)
    assert results[0]["ok"], results
