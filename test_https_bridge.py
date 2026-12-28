import json
import ssl
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen
from tempfile import TemporaryDirectory
from pathlib import Path

from local_bridge import Bridge, RateLimit, Store, handler_for


class HttpsPairingTests(unittest.TestCase):
    def test_certificate_serves_one_time_pairing(self):
        cert = Path.home() / ".remote-prompt" / "bridge.pem"
        if not cert.exists():
            self.skipTest("run generate_cert.py first")
        with TemporaryDirectory() as temp:
            store = Store(Path(temp) / "fixture.sqlite")
            bridge = Bridge(store)
            code = bridge.mint_pairing()
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(bridge, store, RateLimit()))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            self.addCleanup(server.server_close)
            self.addCleanup(worker.join)
            self.addCleanup(server.shutdown)
            # Trust disabled ONLY for the generated self-signed local development cert test.
            test_client = ssl._create_unverified_context()
            endpoint = f"https://127.0.0.1:{server.server_port}"
            request = Request(endpoint + "/api/pair", data=json.dumps({"code": code, "name": "fixture"}).encode(),
                              headers={"Content-Type": "application/json"}, method="POST")
            device = json.loads(urlopen(request, context=test_client).read())
            auth = Request(endpoint + "/api/sessions", headers={"Authorization": "Bearer " + device["token"]})
            self.assertEqual(json.loads(urlopen(auth, context=test_client).read())["sessions"], [])
            reused = Request(endpoint + "/api/pair", data=json.dumps({"code": code}).encode(),
                             headers={"Content-Type": "application/json"}, method="POST")
            with self.assertRaises(Exception):
                urlopen(reused, context=test_client)
            store.close()
