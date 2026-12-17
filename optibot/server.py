"""Local browser interface. The daily job still runs via main.py."""

import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import assistant

ROOT = Path(__file__).resolve().parents[1]
ASSETS = {
    "/": ("index.html", "text/html"),
    "/styles.css": ("styles.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}


def saved_example():
    log = (ROOT / "evidence/last-run.txt").read_text(encoding="utf-8")
    question = log.split("question=", 1)[1].splitlines()[0]
    answer = log.split("answer_start", 1)[1].split("answer_end", 1)[0].strip()
    return {"question": question, "answer": answer}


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
    replay = False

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
        if self.path not in ASSETS:
            return self.send_error(404)
        filename, media = ASSETS[self.path]
        page = (ROOT / "web" / filename).read_bytes()
        if self.replay and self.path == "/":
            sample = json.dumps(saved_example()).replace("<", r"\u003c")
            page = page.replace(b"const sample = null;", f"const sample = {sample};".encode())
        self.reply(200, page, media)

    def do_POST(self):
        if self.replay:
            return self.send_error(405)
        host = self.headers.get("Host")
        if self.path != "/ask":
            return self.send_error(404)
        allowed = {"localhost:8765", "127.0.0.1:8765", "localhost:8766", "127.0.0.1:8766"}
        if host not in allowed or self.headers.get("Origin") != f"http://{host}":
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true", help="Show the saved YouTube example without calling Gemini")
    ChatHandler.replay = parser.parse_args().replay
    # Docker publishes this port to loopback only.
    bind = "0.0.0.0" if Path("/.dockerenv").exists() else "127.0.0.1"
    print("OptiBot at http://127.0.0.1:8765", flush=True)
    ThreadingHTTPServer((bind, 8765), ChatHandler).serve_forever()
