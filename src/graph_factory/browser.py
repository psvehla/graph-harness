"""Assemble an isolated browser app and verify it through declarative UI steps."""
from graphlib import TopologicalSorter
from html import escape
import json
import re
from time import monotonic

from playwright.sync_api import sync_playwright, expect


def validate(suite, criteria):
    scenarios = suite["scenarios"]
    if not 1 <= len(scenarios) <= 8:
        raise ValueError("Supply one to eight scenarios")
    covered = set()
    interacted = False
    for case in scenarios:
        if not 1 <= len(case["steps"]) <= 20:
            raise ValueError("Each scenario needs 1-20 steps")
        covered.update(case["criteria"])
        checked = False
        for step in case["steps"]:
            if step["action"] in ("text", "value", "visible", "count", "absent"):
                if step["action"] == "text" and not step["value"].strip():
                    raise ValueError("Empty text assertion")
                checked = True
            elif step["action"] != "reload":
                interacted = True
        if not checked:
            raise ValueError("Each scenario needs observable assertions")
    if covered != set(range(1, criteria + 1)) or not interacted:
        raise ValueError("Cover every 1-based criterion and exercise the interface")


def assemble(project, title, design, files):
    order = TopologicalSorter({t["id"]: t["requires"] for t in design["tasks"]})
    code = "\n;\n".join(files[k] for k in order.static_order() if k.endswith(".js"))
    code = re.sub(r"</script", r"<\\/script", code, flags=re.I)
    # Only this small host has access to the origin. Generated markup and scripts
    # are confined to an opaque-origin frame, with a per-project storage bridge.
    document = ('<!doctype html><html><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<style>' + files["theme.css"] + '</style></head><body>' + files["body.html"])
    data = json.dumps([project, document, code]).replace("<", "\\u003c")
    host = """<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; frame-src 'self'; form-action 'none'; base-uri 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>APP_TITLE</title><style>body{margin:0}iframe{border:0;display:block;width:100%;height:100dvh}</style>
</head><body><iframe title="Application" sandbox="allow-scripts"></iframe>
<script>
const [id,markup,code]=APP_DATA;
const frame=document.querySelector('iframe'), key='graph-factory:'+id;
let saved='{}';
try{saved=localStorage.getItem(key)||'{}'}catch{}
addEventListener('message',event=>{
 if(event.source===frame.contentWindow && event.data?.type==='save' && typeof event.data.value==='string'){
  const value=JSON.parse(event.data.value);
  if(value && typeof value==='object')localStorage.setItem(key,JSON.stringify(value));
 }
});
const bridge=`(function(){'use strict';
const values=Object.assign(Object.create(null),JSON.parse(${JSON.stringify(saved).replaceAll('<','\\\\u003c')}));
function save(){parent.postMessage({type:'save',value:JSON.stringify(values)},'*')}
const store={getItem:k=>values[k]??null,setItem(k,v){values[k]=String(v);save()},removeItem(k){delete values[k];save()}};
(function(){`;
frame.srcdoc=markup+'<script>'+bridge+code+'\\n})();})();<\\/script></body></html>';
</script></body></html>"""
    return host.replace("APP_DATA", data).replace("APP_TITLE", escape(title), 1)


def perform(page, step):
    action, value = step["action"], step["value"]
    if action == "reload":
        page.reload()
        return
    loc = page.frame_locator("iframe").locator(step["selector"])
    if action in {"check", "uncheck"}:
        # A filter may remove the toggled row synchronously. Verify the
        # original control, not the next row that now matches the locator.
        target = loc.element_handle()
        wanted = action == "check"
        if target.is_checked() != wanted:
            target.click()
            if target.evaluate("el => el.checked") != wanted:
                raise ValueError("Checkbox did not change state")
    elif action == "click":
        loc.click()
    elif action in {"fill", "press"}:
        getattr(loc, action)(value)
    elif action == "select":
        loc.select_option(value=value)
    elif action == "text":
        expect(loc).to_be_visible(timeout=2000)
        expect(loc).to_contain_text(value, timeout=2500)
    elif action == "value":
        expect(loc).to_have_value(value, timeout=2500)
    elif action == "visible":
        expect(loc).to_be_visible(timeout=2500)
    elif action in {"absent", "count"}:
        expect(loc).to_have_count(0 if action == "absent" else int(value), timeout=2500)
    else:
        raise ValueError("Unknown action")


def test(path, suite):
    results = []
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(channel="chrome", chromium_sandbox=True)
        try:
            for i, case in enumerate(suite["scenarios"]):
                context = chrome.new_context(viewport={"width": 1280, "height": 840},
                                             accept_downloads=False, service_workers="block")
                url = path.resolve().as_uri()
                context.route("**/*", lambda route: route.continue_()
                              if route.request.url == url else route.abort())
                page = context.new_page()
                page.set_default_timeout(3000)
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)[:300]))
                result = {"name": case["name"], "ok": False}
                started = monotonic()
                try:
                    page.goto(url)
                    for n, step in enumerate(case["steps"], 1):
                        result["step"] = n
                        perform(page, step)
                        if errors or monotonic() - started > 30:
                            raise RuntimeError(errors or "Scenario timeout")
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(120)
                    if page.frames[1].evaluate("document.documentElement.scrollWidth > innerWidth + 2"):
                        raise ValueError("Horizontal overflow at 390px")
                    if errors:
                        raise RuntimeError(errors)
                    result["ok"] = True
                except Exception as exc:
                    result["error"] = (str(errors) if errors else str(exc))[:800]
                finally:
                    context.close()
                results.append(result)
        finally:
            chrome.close()
    return results
