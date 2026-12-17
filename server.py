"""Local browser interface. The daily job still runs via main.py."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import assistant


def parse_chat(data):
    payload = json.loads(data)
    if not isinstance(payload, dict):
        raise ValueError
    question = payload.get("question")
    if not isinstance(question, str) or not question.strip() or len(question) > 1500:
        raise ValueError
    history = payload.get("history", [])
    if not isinstance(history, list) or len(history) > 8 or len(history) % 2:
        raise ValueError
    for i, turn in enumerate(history):
        if not isinstance(turn, dict) or set(turn) != {"role", "content"}:
            raise ValueError
        if turn["role"] != ("assistant" if i % 2 else "user"):
            raise ValueError
        if not isinstance(turn["content"], str) or len(turn["content"]) > 4000:
            raise ValueError
    return question.strip(), history


class ChatHandler(BaseHTTPRequestHandler):
    def reply(self, status, data, media="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", media + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/":
            return self.send_error(404)
        self.reply(200, Path(__file__).with_name("demo.html").read_bytes(), "text/html")

    def do_POST(self):
        host = self.headers.get("Host")
        if self.path != "/ask":
            return self.send_error(404)
        if host not in {"localhost:8765", "127.0.0.1:8765"} or self.headers.get("Origin") != f"http://{host}":
            return self.send_error(403)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 100_000:
                return self.send_error(413)
            question, history = parse_chat(self.rfile.read(size))
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "Invalid question or conversation."})

        key = os.getenv("API_KEY") or os.getenv("GEMINI_API_KEY")
        if not key:
            return self.reply(503, {"error": "Set API_KEY or GEMINI_API_KEY on the server."})
        try:
            answer = assistant.ask(question, key, history=history)
            if not answer.strip():
                raise ValueError("Empty response")
        except Exception as exc:
            self.log_error("Gemini request failed (%s)", type(exc).__name__)
            return self.reply(502, {"error": "Unable to answer. Check the Gemini store and try again."})
        self.reply(200, {"answer": answer})


if __name__ == "__main__":
    # Docker publishes this port to loopback only.
    bind = "0.0.0.0" if Path("/.dockerenv").exists() else "127.0.0.1"
    print("OptiBot at http://127.0.0.1:8765", flush=True)
    ThreadingHTTPServer((bind, 8765), ChatHandler).serve_forever()
