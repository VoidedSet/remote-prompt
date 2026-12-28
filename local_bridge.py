"""Loopback-only prototype for explicitly prompted, tool-free ProxyLLM sessions."""

import argparse
import hmac
import json
import os
import re
import subprocess
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from remote_prompt import agent_command


class Session:
    def __init__(self, process):
        self.process = process
        self.lock = threading.Lock()
        self.state = "idle"
        self.sequence = 0
        self.events = deque(maxlen=512)
        self.actions = {}

    def emit(self, kind, text=""):
        self.sequence += 1
        self.events.append(dict(seq=self.sequence, kind=kind, text=text[:8192]))

    def prompt(self, action_id, text):
        with self.lock:
            if action_id in self.actions:
                previous_text, status = self.actions[action_id]
                return (200 if status == 202 else status) if previous_text == text else 409
            if self.state != "idle":
                return 409
            # Keep deduplication for the entire process lifetime, with a fixed bound.
            if len(self.actions) >= 1000:
                return 409
            self.state = "running"
            self.emit("prompt", text)
            message = {"type": "user", "message": {"role": "user", "content": text}}
            try:
                self.process.stdin.write(json.dumps(message) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                self.state = "closed"
                self.emit("error", "Agent input closed; delivery could not be confirmed.")
                self.actions[action_id] = (text, 503)
                return 503
            self.actions[action_id] = (text, 202)
            return 202

    def snapshot(self, after):
        with self.lock:
            gap = (bool(self.events) and after < self.events[0]["seq"] - 1) or after > self.sequence
            return dict(state=self.state, cursor=self.sequence, gap=gap,
                        events=[event for event in self.events if gap or event["seq"] > after])

    def read(self):
        try:
            for line in self.process.stdout:
                try:
                    data = json.loads(line)
                except ValueError:
                    continue  # ProxyLLM emits status lines on stdout as well as JSON.
                if not isinstance(data, dict):
                    continue
                with self.lock:
                    if self.state != "running":
                        continue
                    if data.get("type") == "stream_event":
                        event = data.get("event")
                        delta = event.get("delta") if isinstance(event, dict) else None
                        if isinstance(delta, dict) and delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                            self.emit("text", delta["text"])
                    elif data.get("type") == "result":
                        if data.get("is_error"):
                            self.emit("error", "The agent reported an error.")
                        else:
                            self.emit("complete")
                        self.state = "idle"
        finally:
            with self.lock:
                if self.state != "closed":
                    self.state = "closed"
                    self.emit("closed")


def handler_for(session, token):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def log_message(self, *_args):
            pass  # Never log authorization headers, prompts, or request URLs.

        def reply(self, status, payload):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            value = self.headers.get("Authorization", "").encode("utf-8")
            if not hmac.compare_digest(value, f"Bearer {token}".encode()):
                self.reply(401, {"error": "Authorization required"})
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            url = urlsplit(self.path)
            if url.path != "/events":
                self.reply(404, {})
                return
            after = parse_qs(url.query).get("after", ["0"])
            if len(after) != 1 or not re.fullmatch(r"[0-9]{1,12}", after[0]):
                self.reply(400, {"error": "Invalid cursor"})
                return
            self.reply(200, session.snapshot(int(after[0])))

        def do_POST(self):
            if not self.authorized():
                return
            if self.path != "/prompt":
                self.reply(404, {})
                return
            if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                self.reply(415, {})
                return
            length = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"[0-9]{1,5}", length) or not 0 < int(length) <= 16384:
                self.reply(400, {"error": "Invalid body length"})
                return
            try:
                body = json.loads(self.rfile.read(int(length)))
                action_id = str(UUID(body["id"]))
                text = body["text"]
                if not isinstance(text, str) or not text.strip() or len(text.encode()) > 4096:
                    raise ValueError
            except (ValueError, TypeError, KeyError, AttributeError):
                self.reply(400, {"error": "Expected a UUID id and nonempty text up to 4096 UTF-8 bytes"})
                return
            status = session.prompt(action_id, text)
            self.reply(status, {"accepted": status in (200, 202)})

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    token = os.environ.get("REMOTE_PROMPT_TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        parser.error("Set REMOTE_PROMPT_TOKEN to a randomly generated URL-safe token (32–128 characters).")
    env = {key: value for key, value in os.environ.items() if key not in {"CLAUDECODE", "REMOTE_PROMPT_TOKEN"}}
    command = [*agent_command("claude"), "--", "-p", "--bare", "--restricted", "--strict-mcp-config",
               "--tools", "", "--no-session-persistence", "--verbose", "--input-format", "stream-json",
               "--output-format", "stream-json", "--include-partial-messages"]
    with subprocess.Popen(command, cwd=Path.cwd(), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace") as process:
        session = Session(process)
        reader = threading.Thread(target=session.read, daemon=True)
        reader.start()
        try:
            with HTTPServer(("127.0.0.1", args.port), handler_for(session, token)) as server:
                print(f"Remote Prompt prototype listening at http://127.0.0.1:{server.server_port}", flush=True)
                server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            reader.join(timeout=1)


if __name__ == "__main__":
    main()
