"""Single-operator local web app. Bind to loopback outside a container."""
import argparse
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .agent import Agent
from .model import Model
from .retrieval import ASSETS, Corpus
from .store import Conflict, Store

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"


class App:
    def __init__(self, db_path, model=None):
        self.store = Store(db_path)
        self.model = model or Model()
        self.corpus = Corpus(ROOT / "data" / "manuals")
        self.agent = Agent(self.store, self.corpus, self.model)
        self.session = secrets.token_urlsafe(32)
        self.csrf = secrets.token_urlsafe(32)
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.slots = threading.BoundedSemaphore(3)
        self.rate_lock = threading.Lock()
        self.rate_times = []
        # Retain interrupted traces; do not resume an uncertain action automatically.
        for incident in self.store.list():
            if incident["status"] in ("queued", "investigating"):
                self.store.update(incident["id"], status="failed", error="Application restarted during investigation. Submit a new incident to retry.")
                self.store.event(incident["id"], "interrupted", {"reason": "Application restart"})

    def submit(self, asset, description):
        with self.rate_lock:
            self.rate_times = [t for t in self.rate_times if time.monotonic() - t < 60]
            if len(self.rate_times) >= 10:
                raise Conflict("Incident limit reached: wait one minute")
            if not self.slots.acquire(blocking=False):
                raise Conflict("Investigation queue full: wait for a running case to finish")
            self.rate_times.append(time.monotonic())
        try:
            incident_id = self.store.create(asset, description)
            def work():
                try:
                    self.agent.run(incident_id)
                except Exception:
                    self.store.update(incident_id, status="failed", error="Unexpected investigation error; inspect local logs")
                finally:
                    self.slots.release()
            self.executor.submit(work)
            return incident_id
        except BaseException:
            self.slots.release()
            raise


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "LabOps/0.1"

        def log_message(self, format, *args):
            pass  # Incident descriptions and request data are not console logs.

        def host_valid(self):
            try:
                parsed = urllib.parse.urlsplit("http://" + self.headers.get("Host", ""))
                return parsed.hostname in ("127.0.0.1", "localhost") and parsed.port == self.server.server_port
            except ValueError:
                return False

        def send(self, code, value, content_type="application/json", cookie=False):
            body = json.dumps(value).encode() if content_type == "application/json" else value
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if cookie:
                self.send_header("Set-Cookie", f"labops_session={app.session}; HttpOnly; SameSite=Strict; Path=/")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self, mutation=False):
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except Exception:
                return False
            session = cookie.get("labops_session")
            if not session or not secrets.compare_digest(session.value, app.session):
                return False
            if mutation:
                expected = "http://" + self.headers.get("Host", "")
                return (self.headers.get("Origin") == expected and
                        secrets.compare_digest(self.headers.get("X-CSRF-Token", ""), app.csrf) and
                        self.headers.get("Content-Type", "").split(";")[0] == "application/json")
            return True

        def do_GET(self):
            if not self.host_valid():
                return self.send(403, {"error": "Local host access only"})
            path = urllib.parse.urlsplit(self.path).path
            assets = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/app.js": ("app.js", "application/javascript; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8")}
            if path in assets:
                name, mime = assets[path]
                return self.send(200, (STATIC / name).read_bytes(), mime, cookie=path == "/")
            if not self.authorized():
                return self.send(403, {"error": "Open the app in this browser first"})
            try:
                if path == "/api/config":
                    return self.send(200, {"assets": ASSETS, "model": app.model.describe(), "csrf": app.csrf,
                                           "corpus_sections": len(app.corpus.chunks), "deployment": "single-operator-local"})
                if path == "/api/incidents":
                    return self.send(200, app.store.list())
                match = re.fullmatch(r"/api/incidents/(INC-[A-F0-9]{10})", path)
                if match:
                    return self.send(200, app.store.get(match[1]))
                return self.send(404, {"error": "Not found"})
            except KeyError:
                return self.send(404, {"error": "Incident not found"})

        def do_POST(self):
            if not self.host_valid() or not self.authorized(mutation=True):
                return self.send(403, {"error": "Valid local browser session, origin and CSRF token required"})
            incident_id = None
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16000:
                    return self.send(413, {"error": "Request body must contain 1–16000 bytes"})
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object")
                path = urllib.parse.urlsplit(self.path).path
                if path == "/api/incidents":
                    asset, description = data.get("asset"), data.get("description")
                    if not isinstance(asset, str) or asset not in ASSETS:
                        raise ValueError("Choose a registered asset")
                    if not isinstance(description, str) or not 15 <= len(description.strip()) <= 3000:
                        raise ValueError("Describe the incident in 15–3000 characters")
                    return self.send(202, {"id": app.submit(asset, description.strip())})
                match = re.fullmatch(r"/api/incidents/(INC-[A-F0-9]{10})/(decision|execute|revise)", path)
                if not match:
                    return self.send(404, {"error": "Not found"})
                incident_id, action = match.groups()
                if action == "decision":
                    if type(data.get("approve")) is not bool or not isinstance(data.get("proposal_hash"), str):
                        raise ValueError("Decision requires a boolean approval and proposal hash")
                    app.store.decide(incident_id, data["proposal_hash"], data["approve"])
                elif action == "execute":
                    app.store.execute(incident_id)
                elif action == "revise":
                    for key, limit in (("title", 200), ("description", 3000)):
                        if not isinstance(data.get(key), str) or not 1 <= len(data[key].strip()) <= limit:
                            raise ValueError(f"Invalid {key}")
                    app.store.revise(incident_id, data.get("proposal_hash"), data["title"].strip(), data["description"].strip())
                return self.send(200, app.store.get(incident_id))
            except KeyError:
                return self.send(404, {"error": "Incident not found"})
            except Conflict as error:
                if incident_id:
                    app.store.event(incident_id, "guardrail", {"error": str(error), "surface": "ticket_api"})
                return self.send(409, {"error": str(error)})
            except (ValueError, TypeError, json.JSONDecodeError):
                return self.send(400, {"error": "Invalid request. Check required fields and length limits."})
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--db", default=os.environ.get("LABOPS_DB", str(ROOT / "runtime" / "labops.sqlite3")))
    args = parser.parse_args()
    app = App(args.db)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(app))
    print(f"LabOps: http://localhost:{args.port} | {app.model.provider}: {app.model.name}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.executor.shutdown(wait=True)


if __name__ == "__main__":
    main()
