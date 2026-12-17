import json
import unittest
from http.client import HTTPConnection
from threading import Thread
from unittest.mock import patch

from optibot.server import ChatHandler, ThreadingHTTPServer


class LocalChatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), ChatHandler)
        Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.http.server_close)
        cls.addClassCleanup(cls.http.shutdown)

    def send(self, payload, origin="http://127.0.0.1:8765", host="127.0.0.1:8765"):
        client = HTTPConnection(*self.http.server_address, timeout=4)
        self.addCleanup(client.close)
        client.request("POST", "/ask", json.dumps(payload), {
            "Origin": origin, "Host": host, "Content-Type": "application/json"
        })
        response = client.getresponse()
        return response.status, response.read()

    @patch.dict("os.environ", API_KEY="test-only")
    @patch("optibot.server.assistant.ask", return_value="Try Apps.")
    def test_chat(self, ask):
        history = [{"role": "user", "content": "YouTube?"}, {"role": "assistant", "content": "Open Files."}]
        status, body = self.send({"question": " Then? ", "history": history})
        self.assertEqual((status, json.loads(body)), (200, {"answer": "Try Apps."}))
        ask.assert_called_once_with("Then?", "test-only", history=history)

    @patch.dict("os.environ", API_KEY="test-only")
    @patch("optibot.server.assistant.ask", return_value="Try Apps.")
    def test_localhost_alias_requires_matching_origin(self, ask):
        payload = {"question": "Help"}
        host = "localhost:8766"
        self.assertEqual(self.send(payload, host=host)[0], 403)
        self.assertEqual(self.send(payload, "http://" + host, host)[0], 200)
        ask.assert_called_once()

    def test_only_browser_assets_are_public(self):
        for path, status in [("/", 200), ("/styles.css", 200), ("/app.js", 200),
                             ("/.env", 404), ("/../main.py", 404), ("/evidence/last-run.txt", 404)]:
            with self.subTest(path=path):
                client = HTTPConnection(*self.http.server_address, timeout=4)
                self.addCleanup(client.close)
                client.request("GET", path)
                response = client.getresponse()
                self.assertEqual(response.status, status)
                self.assertTrue(response.read())

    @patch.object(ChatHandler, "replay", True)
    @patch("optibot.server.assistant.ask")
    def test_replay_serves_saved_source_and_blocks_api(self, ask):
        client = HTTPConnection(*self.http.server_address, timeout=4)
        self.addCleanup(client.close)
        client.request("GET", "/")
        page = client.getresponse().read()
        self.assertNotIn(b"const sample = null;", page)
        self.assertIn(b"Article URL: https://support.optisigns.com/hc/en-us/articles/360051014713", page)
        self.assertEqual(self.send({"question": "Hi"})[0], 405)
        ask.assert_not_called()

    @patch("optibot.server.assistant.ask")
    def test_bad_requests_do_not_call_gemini(self, ask):
        self.assertEqual(self.send({"question": "Hi"}, "https://example.org")[0], 403)
        for request in [None, {}, {"question": " "}, {"question": "x" * 1501},
                        {"question": "Hi", "history": [{"role": "system"}, {}]}]:
            self.assertEqual(self.send(request)[0], 400)
        ask.assert_not_called()

    @patch.dict("os.environ", API_KEY="test-only")
    @patch("optibot.server.assistant.ask", side_effect=RuntimeError("test-only"))
    def test_provider_exception_stays_private(self, ask):
        status, body = self.send({"question": "YouTube?"})
        self.assertEqual(status, 502)
        self.assertNotIn(b"test-only", body)
