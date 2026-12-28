import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from local_bridge import Bridge, Store
from remote_prompt import agent_command


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "test.sqlite")
        self.addCleanup(self.store.close)

    def test_pairing_credentials_are_hashed_and_revocable(self):
        device, token = self.store.pair("phone")
        self.assertIsNotNone(self.store.authorize(token))
        self.store.revoke(device)
        self.assertIsNone(self.store.authorize(token))

    def test_usage_separates_agents_models_and_days(self):
        session = "s1"
        self.store.create_session(session, "claude", self.temp.name)
        day1 = 1767225600  # 2026-01-01 UTC
        self.store.record_usage(session, "claude", "foundry-x", day1, 12, 5)
        self.store.record_usage(session, "codex", "o4-mini", day1, 4, 6)
        days = self.store.usage_by_day()
        self.assertEqual(sum(x["input"] for x in days.values()), 16)
        self.assertEqual(sum(x["output"] for x in days.values()), 11)
        self.assertEqual(len(next(iter(days.values()))["agents"]), 2)

    def test_workspace_is_confined_to_explicit_root(self):
        with TemporaryDirectory() as allowed, TemporaryDirectory() as outside:
            self.assertEqual(agent_command("claude", lambda _: str(Path("proxyllm.exe").resolve()))[1], "claude")
            with self.assertRaises(ValueError):
                launch_agent(Bridge(self.store), "claude", outside, (allowed,))


from local_bridge import launch_agent
