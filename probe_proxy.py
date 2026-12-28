"""Opt-in two-turn ProxyLLM smoke test. Sends two tool-free model requests."""

import json
import os
import queue
import subprocess
import tempfile
import threading
import time

from remote_prompt import agent_command


def read_events(pipe, events: queue.Queue) -> None:
    try:
        for line in pipe:
            try:
                event = json.loads(line)
            except ValueError:
                continue  # The launcher also writes non-protocol status lines.
            if isinstance(event, dict):
                events.put(event)
    finally:
        events.put(None)


def turn(process, events: queue.Queue, prompt: str, expected: str) -> tuple[bool, bool]:
    message = {"type": "user", "message": {"role": "user", "content": prompt}}
    process.stdin.write(json.dumps(message) + "\n")
    process.stdin.flush()
    deadline = time.monotonic() + 45
    saw_text_delta = False
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        event = events.get(timeout=remaining)
        if event is None:
            raise EOFError
        if event.get("type") == "stream_event":
            partial = event.get("event") or {}
            saw_text_delta |= (partial.get("delta") or {}).get("type") == "text_delta"
        if event.get("type") == "result":
            return (not event.get("is_error") and str(event.get("result", "")).strip() == expected,
                    saw_text_delta)


def main() -> int:
    env = dict(os.environ)
    env.pop("CLAUDECODE", None)  # This opt-in probe starts a separate local test session.
    command = [*agent_command("claude"), "--", "-p", "--bare", "--restricted",
               "--strict-mcp-config", "--tools", "", "--no-session-persistence", "--verbose",
               "--input-format", "stream-json", "--output-format", "stream-json",
               "--include-partial-messages"]
    with tempfile.TemporaryDirectory(prefix="remote-prompt-probe-") as cwd:
        with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                              encoding="utf-8", errors="replace") as process:
            events = queue.Queue()
            reader = threading.Thread(target=read_events, args=(process.stdout, events), daemon=True)
            reader.start()
            try:
                first = turn(process, events, "Remember the marker ORBIT_73. Reply exactly READY.", "READY")
                second = turn(process, events, "Reply with exactly the marker you were asked to remember.", "ORBIT_73")
                print(f"First turn: {'PASS' if first[0] else 'FAIL'}; streamed text: {first[1]}")
                print(f"Follow-up context: {'PASS' if second[0] else 'FAIL'}; streamed text: {second[1]}")
                return 0 if all((*first, *second)) else 1
            except (OSError, EOFError, TimeoutError, queue.Empty):
                print("ProxyLLM did not complete the probe. Check the local proxy and deployment.")
                return 1
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                reader.join(timeout=1)


if __name__ == "__main__":
    raise SystemExit(main())
