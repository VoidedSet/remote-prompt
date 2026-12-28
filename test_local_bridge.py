import http.client
import io
import json
import threading
import unittest
from http.server import HTTPServer
from types import SimpleNamespace
from uuid import uuid4

from local_bridge import Session, handler_for


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.process = SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO())
        self.session = Session(self.process)
        token = "test-token"
        self.server = HTTPServer(("127.0.0.1", 0), handler_for(self.session, token))
        worker = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        self.addCleanup(self.connection.close)
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def request(self, method, path, payload=None, authorized=True):
        self.connection.request(method, path, None if payload is None else json.dumps(payload),
                                self.headers if authorized else {})
        response = self.connection.getresponse()
        return response.status, json.loads(response.read())

    def test_unauthorized_requests_cannot_read_or_write(self):
        self.assertEqual(self.request("GET", "/events", authorized=False)[0], 401)
        self.assertEqual(self.request("POST", "/prompt", {"id": str(uuid4()), "text": "hello"}, False)[0], 401)
        self.assertEqual(self.process.stdin.getvalue(), "")

    def test_validates_actions_and_deduplicates_retries(self):
        self.assertEqual(self.request("POST", "/prompt", {"id": "invalid", "text": "hello"})[0], 400)
        prompt = {"id": str(uuid4()), "text": "hello"}
        self.assertEqual(self.request("POST", "/prompt", prompt)[0], 202)
        self.assertEqual(self.request("POST", "/prompt", prompt)[0], 200)
        self.assertEqual(self.request("POST", "/prompt", {**prompt, "text": "changed"})[0], 409)
        self.assertEqual(self.request("POST", "/prompt", {**prompt, "id": str(uuid4())})[0], 409)
        self.assertEqual(len(self.process.stdin.getvalue().splitlines()), 1)

    def test_feed_replays_ordered_visible_events(self):
        self.session.prompt(str(uuid4()), "hello")
        self.process.stdout = io.StringIO('\n'.join(map(json.dumps, [
            {"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": "hi"}}},
            {"type": "stream_event", "event": {"delta": {"type": "thinking_delta", "thinking": "hidden"}}},
            {"type": "result", "is_error": False},
        ])))
        self.session.read()
        status, data = self.request("GET", "/events?after=1")
        self.assertEqual(status, 200)
        self.assertEqual(data["events"], [dict(seq=2, kind="text", text="hi"),
                                          dict(seq=3, kind="complete", text=""),
                                          dict(seq=4, kind="closed", text="")])
        self.assertEqual(data["state"], "closed")
        self.assertTrue(self.request("GET", "/events?after=99")[1]["gap"])
        self.assertEqual(self.request("GET", "/events?after=invalid")[0], 400)

    def test_failed_delivery_is_not_accepted_on_retry(self):
        self.process.stdin.close()
        prompt = {"id": str(uuid4()), "text": "hello"}
        self.assertEqual(self.request("POST", "/prompt", prompt), (503, {"accepted": False}))
        self.assertEqual(self.request("POST", "/prompt", prompt), (503, {"accepted": False}))
