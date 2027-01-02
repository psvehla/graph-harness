"""Local factory service. Only published releases are accessible to the browser."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from threading import Lock, Thread
from uuid import uuid4

from .pipeline import Factory

ID = r"[a-z0-9-]{1,40}"


def read(path, default=None):
    return json.loads(path.read_text()) if path.is_file() else default


class Projects:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(exist_ok=True, parents=True)
        self.active = None
        self.lock = Lock()

    def inspect(self, folder):
        job = read(folder / "request.json")
        events = []
        journal = folder / "events.jsonl"
        if journal.is_file():
            for line in journal.read_text().splitlines():
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue  # a concurrent or interrupted final append
        last = events[-1] if events else {}
        with self.lock:
            active = self.active == folder.name
        if active:
            status = "building"
        elif (folder / "index.html").is_file():
            status = "released"
        elif last.get("status") == "blocked":
            status = "blocked"
        elif last.get("status") == "error":
            status = "error"
        else:
            status = "interrupted"
        return dict(id=folder.name, status=status, events=events, **job,
                    brief=read(folder / "brief.json"), research=read(folder / "research.json"),
                    plans=[read(p) for p in sorted(folder.glob("plan-v*.json"))],
                    tests=read(folder / "tests.json"), checks=read(folder / "checks.json", []),
                    audit=read(folder / "audit.json"))

    def snapshot(self):
        folders = [f for f in self.root.iterdir() if re.fullmatch(ID, f.name)
                   and (f / "request.json").is_file() and not f.is_symlink()]
        return [self.inspect(f) for f in sorted(folders,
                key=lambda d: (d / "request.json").stat().st_mtime, reverse=True)]

    def start(self, payload):
        with self.lock:
            if self.active:
                raise ValueError("Another project is building")
            resume = payload.get("resume")
            if resume is not None:
                if not isinstance(resume, str) or not re.fullmatch(ID, resume):
                    raise ValueError("Invalid project")
                folder = self.root / resume
                if (folder.is_symlink() or not (folder / "request.json").is_file()
                        or (folder / "index.html").exists()):
                    raise ValueError("Cannot resume this project")
            else:
                requirement = payload.get("requirement")
                if not isinstance(requirement, str) or not 10 <= len(requirement.strip()) <= 8000:
                    raise ValueError("Enter a requirement between 10 and 8,000 characters")
                folder = self.root / uuid4().hex
                folder.mkdir()
                Factory(folder).save("request.json", {"requirement": requirement.strip(),
                                                     "web": payload.get("web") is True})
            self.active = folder.name
            Thread(target=self.build, args=(folder,), daemon=True).start()
            return folder.name

    def build(self, folder):
        factory = Factory(folder)
        try:
            factory.run()
        except Exception as exc:
            factory.log("factory", "error", str(exc)[:800])
        finally:
            with self.lock:
                self.active = None


class Handler(BaseHTTPRequestHandler):
    def log_request(self, *args):
        pass

    def allowed(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def reply(self, data, mime="application/json", code=200):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        if self.path == "/":
            return self.reply(Path(__file__).with_name("dashboard.html").read_bytes(),
                              "text/html; charset=utf-8")
        if self.path == "/projects":
            return self.reply(self.server.projects.snapshot())
        match = re.fullmatch(rf"/app/({ID})/(index\.html|release\.zip)", self.path)
        if match:
            project, filename = match.groups()
            folder = self.server.projects.root / project
            if not folder.is_symlink() and (folder / "index.html").is_file():
                mime = "application/zip" if filename.endswith("zip") else "text/html; charset=utf-8"
                return self.reply((folder / filename).read_bytes(), mime)
        self.send_error(404)

    def do_POST(self):
        if (self.path != "/projects" or not self.allowed()
                or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or self.headers.get("Content-Type") != "application/json"):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 50000:
                raise ValueError("Invalid request size")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Expected an object")
            self.reply({"id": self.server.projects.start(data)}, code=202)
        except ValueError as exc:
            self.reply({"error": str(exc)}, code=400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".graph-factory")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.projects = Projects(args.root)
        print(f"Graph Factory · http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
