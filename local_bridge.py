"""Local authenticated coding-agent bridge, usage log and mobile web prototype."""

import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import ssl
import subprocess
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from remote_prompt import agent_command

DATA_DIR = Path(os.environ.get("REMOTE_PROMPT_DATA", Path.home() / ".remote-prompt"))
FRONTEND = Path(__file__).parent / "web" / "index.html"
CERT_PATH = DATA_DIR / "bridge.pem"


class Store:
    """Private SQLite state: paired credentials, session event history and reported usage."""
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript("""
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL, created INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, agent TEXT NOT NULL, workspace TEXT NOT NULL,
                    state TEXT NOT NULL, updated INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, timestamp INTEGER NOT NULL,
                    kind TEXT NOT NULL, text TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS events_by_session ON events(session_id, seq);
                CREATE TABLE IF NOT EXISTS usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, timestamp INTEGER NOT NULL,
                    agent TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL, source TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS actions (
                    id TEXT NOT NULL, session_id TEXT NOT NULL, text_digest TEXT NOT NULL, status INTEGER NOT NULL,
                    PRIMARY KEY(id, session_id)
                );
            """)
            self.db.commit()

    @staticmethod
    def digest(credential):
        return hashlib.sha256(credential.encode()).hexdigest()

    def pair(self, name):
        credential = secrets.token_urlsafe(32)
        device_id = secrets.token_urlsafe(9)
        with self.lock:
            self.db.execute("INSERT INTO devices VALUES (?, ?, ?, ?)",
                            (device_id, name[:64], self.digest(credential), int(time.time())))
            self.db.commit()
        return device_id, credential

    def authorize(self, credential):
        with self.lock:
            return self.db.execute("SELECT id FROM devices WHERE digest=?", (self.digest(credential),)).fetchone()

    def devices(self):
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT id,name,created FROM devices ORDER BY created DESC")]

    def revoke(self, device_id):
        with self.lock:
            cur = self.db.execute("DELETE FROM devices WHERE id=?", (device_id,))
            self.db.commit()
            return bool(cur.rowcount)

    def create_session(self, session_id, agent, workspace):
        with self.lock:
            self.db.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                            (session_id, agent, workspace, "starting", int(time.time())))
            self.db.commit()

    def set_state(self, session_id, state):
        with self.lock:
            self.db.execute("UPDATE sessions SET state=?,updated=? WHERE id=?",
                            (state, int(time.time()), session_id))
            self.db.commit()

    def append_event(self, session_id, kind, text):
        now = int(time.time())
        with self.lock:
            self.db.execute("INSERT INTO events(session_id,timestamp,kind,text) VALUES(?,?,?,?)",
                            (session_id, now, kind, text[:8192]))
            self.db.execute("UPDATE sessions SET updated=? WHERE id=?", (now, session_id))
            self.db.execute("DELETE FROM events WHERE session_id=? AND seq NOT IN "
                            "(SELECT seq FROM events WHERE session_id=? ORDER BY seq DESC LIMIT 2000)",
                            (session_id, session_id))
            self.db.commit()

    def sessions(self):
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM sessions ORDER BY updated DESC")]

    def session(self, session_id):
        with self.lock:
            row = self.db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            return dict(row) if row else None

    def events_after(self, session_id, after):
        with self.lock:
            first = self.db.execute("SELECT seq FROM events WHERE session_id=? ORDER BY seq LIMIT 1",
                                     (session_id,)).fetchone()
            cursor = self.db.execute("SELECT COALESCE(MAX(seq),0) cursor FROM events WHERE session_id=?",
                                     (session_id,)).fetchone()["cursor"]
            gap = (first is not None and after < first["seq"] - 1) or after > cursor
            rows = self.db.execute("SELECT seq,timestamp,kind,text FROM events WHERE session_id=? AND seq>? "
                                   "ORDER BY seq LIMIT 512", (session_id, 0 if gap else after)).fetchall()
            state = self.session(session_id)
            return dict(state=(state or {}).get("state", "unknown"), cursor=cursor, gap=gap,
                        events=[dict(r) for r in rows])

    def record_usage(self, session_id, agent, model, timestamp, inp, out, source="agent"):
        with self.lock:
            self.db.execute("INSERT INTO usage(session_id,timestamp,agent,model,input_tokens,output_tokens,source) "
                            "VALUES(?,?,?,?,?,?,?)", (session_id, timestamp, agent, model[:100], inp, out, source))
            self.db.commit()

    def usage_by_day(self, days=365):
        since = int(time.time()) - days * 86400
        with self.lock:
            rows = self.db.execute("SELECT timestamp,agent,model,input_tokens,output_tokens FROM usage "
                                   "WHERE timestamp>=? ORDER BY timestamp", (since,)).fetchall()
        result = {}
        for row in rows:
            day = datetime.fromtimestamp(row["timestamp"], timezone.utc).astimezone().date().isoformat()
            item = result.setdefault(day, {"input": 0, "output": 0, "agents": {}})
            item["input"] += row["input_tokens"]
            item["output"] += row["output_tokens"]
            agent = item["agents"].setdefault(row["agent"], {"input": 0, "output": 0, "models": {}})
            agent["input"] += row["input_tokens"]
            agent["output"] += row["output_tokens"]
            model = agent["models"].setdefault(row["model"], {"input": 0, "output": 0})
            model["input"] += row["input_tokens"]
            model["output"] += row["output_tokens"]
        return result

    def record_action(self, action_id, session_id, text):
        with self.lock:
            prior = self.db.execute("SELECT text_digest,status FROM actions WHERE id=? AND session_id=?",
                                    (action_id, session_id)).fetchone()
            digest = self.digest(text)
            if prior:
                if prior["text_digest"] != digest:
                    return 409
                return 200 if prior["status"] == 202 else prior["status"]
            try:
                self.db.execute("INSERT INTO actions VALUES(?,?,?,202)", (action_id, session_id, digest))
                self.db.commit()
            except sqlite3.IntegrityError:
                return 409
            return 202

    def close(self):
        with self.lock:
            self.db.close()


class Session:
    def __init__(self, process, store, session_id, agent, workspace):
        self.process, self.store = process, store
        self.id, self.agent, self.workspace = session_id, agent, workspace
        self.lock = threading.Lock()
        self.state = "starting"

    def set_state(self, value):
        self.state = value
        self.store.set_state(self.id, value)

    def emit(self, kind, text=""):
        self.store.append_event(self.id, kind, text)

    def prompt(self, action_id, text):
        with self.lock:
            status = self.store.record_action(action_id, self.id, text)
            if status == 200:
                return 200
            if status != 202:
                return status
            if self.state != "idle":
                return 409
            self.set_state("running")
            self.emit("prompt", text)
            message = {"type": "user", "message": {"role": "user", "content": text}}
            try:
                self.process.stdin.write(json.dumps(message) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                self.set_state("closed")
                self.emit("error", "Agent input closed; delivery could not be confirmed.")
                return 503
            return 202

    def interrupt(self):
        with self.lock:
            if self.state != "running":
                return 409
            try:
                self.process.send_signal(getattr(__import__("signal"), "CTRL_BREAK_EVENT" if os.name == "nt" else "SIGINT"))
                self.emit("interrupt-requested", "Stop requested from the bridge")
                return 202
            except OSError:
                return 503

    def read(self):
        try:
            for line in self.process.stdout:
                if len(line) > 1_000_000:
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                if data.get("type") == "system" and data.get("subtype") == "init":
                    self.set_state("idle")
                    self.emit("ready", self.agent)
                elif data.get("type") == "stream_event":
                    event = data.get("event")
                    delta = event.get("delta") if isinstance(event, dict) else None
                    if isinstance(delta, dict) and delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                        self.emit("text", delta["text"])
                elif data.get("type") == "assistant":
                    message = data.get("message") or {}
                    for block in message.get("content", []):
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            self.emit("tool", str(block.get("name", "tool")))
                elif data.get("type") == "result":
                    if data.get("is_error"):
                        self.emit("error", "The agent reported an error.")
                    else:
                        usage = data.get("usage") or {}
                        if isinstance(usage, dict):
                            inp, out = usage.get("input_tokens"), usage.get("output_tokens")
                            if all(type(value) is int and 0 <= value < 2**53 for value in (inp, out)):
                                stamp = int(time.time())
                                model = str(data.get("model", "unknown"))[:100]
                                self.store.record_usage(self.id, self.agent, model, stamp, inp, out)
                                self.emit("usage", json.dumps({"time": stamp, "input": inp, "output": out, "model": model}))
                        self.emit("complete")
                    self.set_state("idle")
        finally:
            self.set_state("closed")
            self.emit("closed")

    def stop(self):
        try:
            self.process.terminate()
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


class Bridge:
    def __init__(self, store):
        self.store = store
        self.sessions, self.lock, self.pairing = {}, threading.RLock(), {}

    def register(self, session):
        with self.lock:
            self.sessions[session.id] = session
            self.store.create_session(session.id, session.agent, session.workspace)

    def get_session(self, session_id):
        with self.lock:
            session = self.sessions.get(session_id)
            return session if session and session.state != "closed" else None

    def mint_pairing(self):
        code = f"{secrets.randbelow(1_000_000):06d}"
        with self.lock:
            now = time.monotonic()
            self.pairing = {key: expiry for key, expiry in self.pairing.items() if expiry > now}
            while hashlib.sha256(code.encode()).hexdigest() in self.pairing:
                code = f"{secrets.randbelow(1_000_000):06d}"
            self.pairing[hashlib.sha256(code.encode()).hexdigest()] = now + 180
        return code

    def consume_pairing(self, code, name):
        if not (len(code) == 6 and code.isdigit()):
            return None
        key = hashlib.sha256(code.encode()).hexdigest()
        with self.lock:
            expiry = self.pairing.pop(key, None)
            if expiry is None or expiry < time.monotonic():
                return None
        return self.store.pair(name)


class RateLimit:
    def __init__(self):
        self.lock, self.seen = threading.Lock(), {}

    def allow(self, addr):
        now = time.monotonic()
        with self.lock:
            attempts = [stamp for stamp in self.seen.get(addr, []) if now - stamp < 300]
            if len(attempts) >= 10:
                self.seen[addr] = attempts
                return False
            attempts.append(now)
            self.seen[addr] = attempts
            return True


def handler_for(bridge, store, pairing_rate):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def log_message(self, *_args):
            pass

        def reply(self, status, payload, headers=None):
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (OSError, TimeoutError):
                pass

        def authorized(self):
            value = self.headers.get("Authorization", "")
            if not value.startswith("Bearer ") or len(value) > 180:
                self.reply(401, {"error": "Authorization required"})
                return False
            device = store.authorize(value[7:])
            if not device:
                self.reply(401, {"error": "Unpaired device"})
                return False
            self.device_id = device["id"]
            return True

        def do_GET(self):
            if self.path == "/health":
                self.reply(200, {"ok": True, "pairing_required": True})
                return
            if not self.authorized():
                return
            url = urlsplit(self.path)
            if url.path == "/api/sessions":
                self.reply(200, {"sessions": store.sessions()})
            elif url.path == "/api/events":
                params = parse_qs(url.query)
                ids, after = params.get("session", []), params.get("after", ["0"])
                if len(ids) != 1 or len(after) != 1 or not after[0].isdigit() or len(after[0]) > 16:
                    self.reply(400, {"error": "Provide session and numeric after cursor"})
                    return
                if not bridge.get_session(ids[0]):
                    self.reply(404, {"error": "Session is not active"})
                    return
                self.reply(200, store.events_after(ids[0], int(after[0])))
            elif url.path == "/api/usage":
                self.reply(200, {"days": store.usage_by_day()})
            elif url.path == "/api/devices":
                self.reply(200, {"devices": store.devices()})
            elif url.path == "/":
                try:
                    page = FRONTEND.read_bytes()
                except OSError:
                    self.reply(404, {})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(page)
            else:
                self.reply(404, {})

        def do_DELETE(self):
            if not self.authorized():
                return
            parts = self.path.split("/")
            if len(parts) == 4 and parts[:3] == ["", "api", "devices"]:
                removed = store.revoke(parts[3])
                self.reply(200 if removed else 404, {"revoked": removed})
            else:
                self.reply(404, {})

        def do_POST(self):
            if self.path == "/api/pair":
                addr = self.client_address[0]
                if not pairing_rate.allow(addr):
                    self.reply(429, {"error": "Pairing rate limit reached"})
                    return
                if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                    self.reply(415, {})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= length <= 4096:
                        raise ValueError
                    body = json.loads(self.rfile.read(length))
                    result = bridge.consume_pairing(str(body.get("code", "")), str(body.get("name", "Phone"))[:64])
                except (ValueError, TypeError, AttributeError):
                    result = None
                if not result:
                    self.reply(401, {"error": "Invalid or expired pairing code"})
                    return
                device_id, credential = result
                self.reply(200, {"device": device_id, "token": credential})
                return
            if not self.authorized():
                return
            if self.path.endswith("/interrupt"):
                self.reply(501, {"error": "Interrupt is disabled until the stream protocol is verified"})
                return
            if not self.path.startswith("/api/sessions/"):
                self.reply(404, {})
                return
            parts = self.path.split("/")
            if len(parts) != 5 or not parts[3] or parts[4] not in {"prompt", "interrupt"}:
                self.reply(404, {})
                return
            session = bridge.get_session(parts[3])
            if not session:
                self.reply(404, {"error": "Session not active on this bridge"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 16384 or self.headers.get("Transfer-Encoding"):
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                action_id = str(UUID(body["id"]))
                if parts[4] == "prompt":
                    text = body["text"]
                    if not isinstance(text, str) or not text.strip() or len(text.encode()) > 4096:
                        raise ValueError
                    status = session.prompt(action_id, text)
                else:
                    status = session.interrupt()
            except (ValueError, TypeError, KeyError, AttributeError):
                self.reply(400, {"error": "Invalid action payload"})
                return
            self.reply(status, {"accepted": status in (200, 202)})

    return Handler


def launch_agent(bridge, agent, workspace, extra_paths=()):
    root = Path(workspace).expanduser().resolve(strict=True)
    roots = [Path(item).expanduser().resolve(strict=True) for item in extra_paths]
    if not any(root == allowed or allowed in root.parents for allowed in roots):
        raise ValueError("Workspace must be under a registered root")
    if not root.is_dir():
        raise ValueError("Workspace must be a directory")
    env = os.environ.copy()
    env.pop("CLAUDECODE", None)
    env.pop("REMOTE_PROMPT_TOKEN", None)
    cmd = [*agent_command(agent), "--", "-p", "--bare", "--restricted", "--strict-mcp-config",
           "--tools", "", "--no-session-persistence", "--verbose", "--input-format", "stream-json",
           "--output-format", "stream-json", "--include-partial-messages"]
    process = subprocess.Popen(cmd, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                               bufsize=1, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    session = Session(process, bridge.store, secrets.token_urlsafe(12), agent, str(root))
    bridge.register(session)
    threading.Thread(target=session.read, daemon=True).start()
    return session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--workspace", action="append", default=[])
    parser.add_argument("--root", action="append", default=[])
    args = parser.parse_args()
    roots = [Path(p).expanduser().resolve(strict=True) for p in (args.root or [os.getcwd()])]
    workspaces = [Path(p).expanduser().resolve(strict=True) for p in (args.workspace or [os.getcwd()])]
    if any(not p.is_dir() for p in roots + workspaces):
        parser.error("Workspace roots must be existing directories")
    if any(not any(w == r or r in w.parents for r in roots) for w in workspaces):
        parser.error("Each workspace must be under a registered --root")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(DATA_DIR, 0o700)
    except OSError:
        pass
    store = Store(DATA_DIR / "remote-prompt.sqlite3")
    bridge = Bridge(store)
    for root in roots:
        store.create_session("root-" + hashlib.sha256(str(root).encode()).hexdigest()[:12], "workspace", str(root))
        store.set_state("root-" + hashlib.sha256(str(root).encode()).hexdigest()[:12], "available")
    listener = HTTPServer(("127.0.0.1", 0), lambda *_: None)
    listener.server_close()
    code = bridge.mint_pairing()
    pairing_url = f"http://127.0.0.1:{args.port}/#code={code}"
    print(f"Pair this phone within 3 minutes: {pairing_url}", flush=True)
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(CERT_PATH)
    except (OSError, ssl.SSLError):
        parser.error(f"Create a locally trusted HTTPS certificate at {CERT_PATH}; see README for steps")
    server = ThreadingHTTPServer(("0.0.0.0", args.port), handler_for(bridge, store, RateLimit()))
    server.daemon_threads = True
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(f"Remote Prompt listening on port {server.server_port}; only use inside your private tailnet", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        for session in list(bridge.sessions.values()):
            session.stop()
        store.close()


if __name__ == "__main__":
    main()
