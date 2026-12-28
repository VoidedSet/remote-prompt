import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from local_bridge import Bridge, RateLimit, Session, Store, handler_for


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "bridge.sqlite")
        self.addCleanup(self.store.close)
        _, self.token = self.store.pair("test")
        self.bridge = Bridge(self.store)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.bridge, self.store, RateLimit()))
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        self.addCleanup(self.connection.close)
        self.headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        self.process = type("Process", (), {})()
        import io
        self.process.stdin = io.StringIO()
        self.process.stdout = io.StringIO()
        self.session = Session(self.process, self.store, "s1", "claude", self.temp.name)
        self.bridge.register(self.session)
        self.session.set_state("idle")

    def request(self, method, path, payload=None, authorized=True):
        headers = self.headers if authorized else {"Content-Type": "application/json"}
        self.connection.request(method, path, None if payload is None else json.dumps(payload), headers)
        response = self.connection.getresponse()
        return response.status, json.loads(response.read())

    def test_unauthorized_requests_cannot_read_or_write(self):
        self.assertEqual(self.request("GET", "/api/sessions", authorized=False)[0], 401)
        self.assertEqual(self.request("POST", "/api/sessions/s1/prompt", {"id": str(uuid4()), "text": "hello"}, False)[0], 401)
        self.assertEqual(self.process.stdin.getvalue(), "")

    def test_validates_actions_deduplicates_and_serializes(self):
        self.assertEqual(self.request("POST", "/api/sessions/s1/prompt", {"id": "invalid", "text": "hello"})[0], 400)
        prompt = {"id": str(uuid4()), "text": "hello"}
        self.assertEqual(self.request("POST", "/api/sessions/s1/prompt", prompt)[0], 202)
        self.assertEqual(self.request("POST", "/api/sessions/s1/prompt", prompt)[0], 200)
        self.assertEqual(self.request("POST", "/api/sessions/s1/prompt", {**prompt, "text": "changed"})[0], 409)
        self.assertEqual(self.request("POST", "/api/sessions/s1/prompt", {**prompt, "id": str(uuid4())})[0], 409)
        self.assertEqual(len(self.process.stdin.getvalue().splitlines()), 1)

    def test_feed_persists_and_reports_gaps(self):
        self.session.emit("text", "hi")
        self.session.emit("complete")
        status, data = self.request("GET", "/api/events?session=s1&after=0")
        self.assertEqual(status, 200)
        self.assertEqual([e["kind"] for e in data["events"]], ["text", "complete"])
        self.assertEqual(self.request("GET", "/api/events?session=s1&after=invalid")[0], 400)
        for _ in range(2005): self.session.emit("text", "bounded")
        # Assert replay boundaries at the store layer; large feed replies are tested elsewhere.
        snapshot = self.store.events_after("s1", 0)
        self.assertTrue(snapshot["gap"])
        self.assertLessEqual(len(snapshot["events"]), 512)

    def test_pairing_is_one_time_and_credential_revocable(self):
        code = self.bridge.mint_pairing()
        status, data = self.request("POST", "/api/pair", {"code": code, "name": "phone"}, authorized=False)
        self.assertEqual(status, 200)
        pair_token = data["token"]
        self.assertIsNotNone(self.store.authorize(pair_token))
        self.assertEqual(self.request("POST", "/api/pair", {"code": code}, authorized=False)[0], 401)
        self.assertEqual(self.store.revoke(data["device"]), True)
        self.assertIsNone(self.store.authorize(pair_token))

    def test_usage_and_action_stay_per_session(self):
        self.store.record_usage("s1", "claude", "foundry-model", 1767225600, 13, 7)
        days = self.store.usage_by_day()
        totals = [x for x in days.values() if x["input"] == 13]
        self.assertEqual(len(totals), 1)
        self.assertIn("foundry-model", totals[0]["agents"]["claude"]["models"])
        self.session.state = "running"
        self.assertEqual(self.request("POST", "/api/sessions/s1/prompt", {"id": str(uuid4()), "text": "busy"})[0], 409)
        self.assertEqual(self.request("GET", "/api/events?session=not-real&after=0")[0], 404)
