import http.client
import json
import threading
import unittest

from silent_execution.server import PAGES, LocalServer


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = LocalServer(0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            content = json.dumps(body) if body is not None else None
            connection.request(method, path, content, headers or {"Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_pages(self):
        for path in PAGES:
            with self.subTest(path):
                self.assertEqual(self.call("GET", path)[0], 200)

    def test_outside_paths_rejected(self):
        for path in ("/../README.md", "/%2e%2e/README.md", "/server.py"):
            with self.subTest(path):
                self.assertEqual(self.call("GET", path)[0], 404)

    def test_external_host_rejected(self):
        self.assertEqual(self.call("GET", "/", headers={"Host": "attacker.example"})[0], 403)

    def test_external_form_rejected(self):
        status, _ = self.call("POST", "/api/calculate", {"expression": "1"}, {"Content-Type": "text/plain"})
        self.assertEqual(status, 400)

    def test_calculation(self):
        self.assertEqual(json.loads(self.call("POST", "/api/calculate", {"expression": "6×7"})[1]), {"result": "42"})
        self.assertEqual(self.call("POST", "/api/calculate", {"expression": "1/0"})[0], 400)

    def test_fingerprints_survive_the_browser(self):
        """JavaScript writes 4 for 4.0: the export must stay verifiable."""
        scenario = {"id": "s", "files": [{"id": "F01"}],
                    "steps": [{"t": 4.0, "action": "block", "target": "F01"},
                               {"t": 5.25, "action": "restore", "target": "F01"}]}
        status, content = self.call("POST", "/api/simulate", {"scenario": scenario})
        self.assertEqual(status, 200)
        self.assertNotIn(b'"t": 4.0', content)
        journal = json.loads(content)["replays"]["advanced"]
        report = json.loads(self.call("POST", "/api/audit", {"journal": journal, "claim": 1})[1])
        self.assertTrue(report["intact"])
        self.assertEqual(report["seal"], "valid")

    def test_expert_forgery(self):
        replays = json.loads(self.call("POST", "/api/simulate", {"id": "flash-attack"})[1])["replays"]
        _, content = self.call("POST", "/api/forge", {"journal": replays["none"], "forger": "expert"})
        result = json.loads(content)
        self.assertTrue(result["chain_only"]["intact"])
        self.assertFalse(result["chain_and_seal"]["intact"])

    def test_benchmark(self):
        self.assertEqual(self.call("POST", "/api/benchmark", {"count": 50, "seed": 1})[0], 200)
        for body in ({"count": 10**9, "seed": 1}, {"count": 50}, {"count": "50", "seed": 1}):
            with self.subTest(body):
                self.assertEqual(self.call("POST", "/api/benchmark", body)[0], 400)

    def test_malformed_requests(self):
        for body in ([], {"id": "nonexistent"}, {"id": []}, {"scenario": {}}):
            with self.subTest(body):
                self.assertEqual(self.call("POST", "/api/simulate", body)[0], 400)
        self.assertEqual(self.call("POST", "/api/audit", {"journal": {"events": 3}})[0], 400)


if __name__ == "__main__":
    unittest.main()
