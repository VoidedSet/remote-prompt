"""Local Windows pseudoconsole launcher for opt-in coding sessions."""

import argparse
import os
import shutil
import sys
import threading
from collections.abc import Callable
from pathlib import Path


AGENTS = {"claude": ("proxyllm", "claude"), "agy": ("agy",), "codex": ("codex",)}


def agent_command(agent: str, locate: Callable[[str], str | None] = shutil.which) -> list[str]:
    name, *args = AGENTS[agent]
    executable = locate(name)
    if not executable or Path(executable).suffix.lower() != ".exe":
        raise ValueError(f"{name}.exe was not found on PATH. Install the native Windows CLI first.")
    return [str(Path(executable).resolve()), *args]


def relay_input(process) -> None:
    import msvcrt

    # Special keys arrive as a prefix followed by a scan code on Windows.
    keys = {"H": "\x1b[A", "P": "\x1b[B", "M": "\x1b[C", "K": "\x1b[D",
            "G": "\x1b[H", "O": "\x1b[F", "S": "\x1b[3~"}
    try:
        while True:
            key = msvcrt.getwch()
            if key in ("\x00", "\xe0"):
                key = keys.get(msvcrt.getwch(), "")
            if key:
                process.write(key)
    except (EOFError, OSError):
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agent", nargs="?", choices=AGENTS)
    options = parser.parse_args()
    if sys.platform != "win32" or not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("Open an interactive Windows Terminal (PowerShell or CMD) to run this launcher.")
    agent = options.agent
    if not agent:
        try:
            agent = input("Agent [claude / agy / codex]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return 130
        if agent not in AGENTS:
            parser.error("Choose claude, agy, or codex.")
    try:
        from winpty import PtyProcess

        command = agent_command(agent)
        size = shutil.get_terminal_size((100, 30))
        process = PtyProcess.spawn(command, cwd=os.getcwd(), dimensions=(size.lines, size.columns))
    except (ImportError, OSError, ValueError) as error:
        parser.error(str(error))

    threading.Thread(target=relay_input, args=(process,), daemon=True).start()
    try:
        while True:
            output = process.read(4096)
            # pywinpty can emit an empty startup marker before the first frame.
            if not output:
                continue
            sys.stdout.write(output)
            sys.stdout.flush()
    except EOFError:
        pass
    except KeyboardInterrupt:
        return 130
    finally:
        process.close()
    status = process.pty.get_exitstatus()
    return status if status is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
