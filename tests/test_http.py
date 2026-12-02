"""Real HTTP boundary tests against an isolated app with an explicit test double."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from labops.server import App, make_handler
from tests.test_core import FixtureModel


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = App(Path(self.temp.name) / "test.db", FixtureModel([]))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.server.shutdown()
        self.server.server_close()
        self.app.executor.shutdown()
        self.temp.cleanup()

    def request(self, path, body=None, **headers):
        request = urllib.request.Request(self.url + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=3)
        except urllib.error.HTTPError as error:
            response = error
        return response.status, response.read(), response.headers

    def test_api_needs_local_browser_session(self):
        status, _, _ = self.request("/api/incidents")
        self.assertEqual(status, 403)

    def test_root_sets_strict_session_and_csp(self):
        status, _, headers = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly; SameSite=Strict", headers["Set-Cookie"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])

    def test_forged_host_denied(self):
        status, _, _ = self.request("/", Host="attacker.example")
        self.assertEqual(status, 403)

    def test_missing_csrf_denied(self):
        status, _, _ = self.request("/api/incidents", {}, Cookie=f"labops_session={self.app.session}", Origin=self.url, **{"Content-Type": "application/json"})
        self.assertEqual(status, 403)

    def test_cross_origin_denied_with_valid_token(self):
        status, _, _ = self.request("/api/incidents", {}, Cookie=f"labops_session={self.app.session}", Origin="https://attacker.example", **{"Content-Type": "application/json", "X-CSRF-Token": self.app.csrf})
        self.assertEqual(status, 403)

    def test_unknown_asset_rejected(self):
        status, _, _ = self.request("/api/incidents", {"asset": "NOPE", "description": "A camera is disconnected"}, Cookie=f"labops_session={self.app.session}", Origin=self.url, **{"Content-Type": "application/json", "X-CSRF-Token": self.app.csrf})
        self.assertEqual(status, 400)

    def test_ticket_endpoint_blocks_unauthorized_execution(self):
        incident_id = self.app.store.create("MIC-014", "Camera error E17")
        status, body, _ = self.request(f"/api/incidents/{incident_id}/execute", {}, Cookie=f"labops_session={self.app.session}", Origin=self.url, **{"Content-Type": "application/json", "X-CSRF-Token": self.app.csrf})
        self.assertEqual(status, 409)
        self.assertIsNone(self.app.store.get(incident_id)["ticket"])
        self.assertIn(b"Human approval required", body)


if __name__ == "__main__":
    unittest.main()
