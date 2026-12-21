import asyncio
import threading
import unittest
from types import SimpleNamespace
from telethon import errors
from left_groups import discover_with_wait


class TakeoutApprovalTest(unittest.TestCase):
    def exercise(self, reason):
        now = [100.0]
        state = SimpleNamespace(data={'left_wait_until': 1000, 'left_wait_reason': reason},
                                takeout_retry=threading.Event(), save=lambda: None)
        state.takeout_retry.set()
        calls = []

        async def sleep(seconds):
            now[0] += seconds

        async def discover(client):
            calls.append(now[0])
            return {'-1': ('Example', False)}

        result = asyncio.run(discover_with_wait(None, state, lambda _: None, discover, sleep, lambda: now[0]))
        self.assertIn('-1', result)
        self.assertNotIn('left_wait_until', state.data)
        return calls[0]

    def test_approval_retries_immediately(self):
        self.assertEqual(self.exercise('takeout'), 100)

    def test_flood_wait_cannot_be_skipped(self):
        self.assertEqual(self.exercise('flood'), 1000)
