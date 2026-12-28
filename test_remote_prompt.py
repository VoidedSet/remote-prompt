import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from remote_prompt import agent_command


class LauncherTests(unittest.TestCase):
    def test_claude_uses_proxy_wrapper(self):
        executable = Path.cwd() / "proxyllm.exe"
        self.assertEqual(agent_command("claude", lambda name: str(executable) if name == "proxyllm" else None),
                         [str(executable.resolve()), "claude"])

    def test_rejects_missing_or_shell_launchers(self):
        for candidate in (None, "codex.cmd"):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                agent_command("codex", lambda _: candidate)

    @unittest.skipUnless(sys.platform == "win32", "requires Windows ConPTY")
    def test_pseudoconsole_relays_input_and_output(self):
        from winpty import PtyProcess

        with tempfile.TemporaryDirectory(prefix="remote-prompt-") as cwd:
            env = dict(os.environ, REMOTE_PROMPT_TEST="inherited")
            process = PtyProcess.spawn([
                sys.executable, "-I", "-c",
                "import os; print('REMOTE_READY', flush=True); "
                "print(os.environ['REMOTE_PROMPT_TEST'], os.path.basename(os.getcwd()), input(), flush=True)",
            ], cwd=cwd, env=env)
            output = ""
            try:
                while "REMOTE_READY" not in output:
                    output += process.read()
                process.write("test-prompt\r")
                try:
                    while True:
                        output += process.read()
                except EOFError:
                    pass
                self.assertIn(f"inherited {Path(cwd).name} test-prompt", output)
                self.assertEqual(process.pty.get_exitstatus(), 0)
            finally:
                process.close(force=True)

    @unittest.skipUnless(sys.platform == "win32" and os.getenv("REMOTE_PROMPT_TEST_PROXY") and shutil.which("proxyllm"),
                         "opt-in smoke test requires local ProxyLLM; does not send a model prompt")
    def test_proxy_launches_claude_in_conpty(self):
        from winpty import PtyProcess

        with tempfile.TemporaryDirectory(prefix="remote-prompt-") as cwd:
            process = PtyProcess.spawn([*agent_command("claude"), "--", "--version"], cwd=cwd)
            output = ""
            try:
                while True:
                    output += process.read()
            except EOFError:
                self.assertIn("(Claude Code)", output)
                self.assertEqual(process.pty.get_exitstatus(), 0)
            finally:
                process.close(force=True)
