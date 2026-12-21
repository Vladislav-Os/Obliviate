import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from datetime import datetime, timezone
from telethon import types
from search import ScanState, search_own_messages
from appearance import stage_info


class Fixture:
    def __init__(self, repeat=False):
        self.calls = 0
        self.repeat = repeat

    async def get_me(self):
        self.calls += 1
        return NS(id=7)

    async def get_entity(self, key):
        self.calls += 1
        if isinstance(key, types.PeerChannel):
            return types.Channel(id=25, title='source', photo=types.ChatPhotoEmpty(), date=None, broadcast=True)
        return types.Chat(id=10, title='test', photo=types.ChatPhotoEmpty(), participants_count=2, date=None, version=1)

    async def get_messages(self, group, ids):
        self.calls += 1
        return NS(fwd_from=NS(from_id=types.PeerChannel(25), channel_post=12))

    async def iter_messages(self, group, **kwargs):
        self.calls += 1
        for i in range(201 if self.repeat else 200, 0, -1):
            yield types.Message(id=i, peer_id=types.PeerChat(10),
                from_id=types.PeerUser(7 if i in (201, 100, 50) else 8),
                date=datetime.now(timezone.utc), message='edited' if self.repeat else 'test',
                reply_to=types.MessageReplyHeader(reply_to_msg_id=4))


def run_fixture(path, repeat=False, roots=None):
    state = ScanState(path, 7, fresh=True)
    state.data.update(stage='groups', groups={'-10':'test'}, left_discovery_done=True, post_sources=roots or {})
    client = Fixture(repeat)
    with patch('recovery.recover_cached_peers', new_callable=AsyncMock):
        asyncio.run(search_own_messages(client, 7, [], lambda _: None, state, lambda _: None))
    return state.data, client.calls


class SpeedTests(unittest.TestCase):
    def test_repeat(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'test.json'
            first, calls = run_fixture(path)
            second, warm = run_fixture(path, True, first['post_sources'])
            full, cold = run_fixture(path, True)
            self.assertLess(warm, cold)
            self.assertLess(first['metrics']['writes'], 50)
            self.assertEqual(second['rows']['-10']['links'], full['rows']['-10']['links'])
            self.assertEqual(set(second['rows']['-10']['messages']), {'201','100','50'})
            self.assertEqual(second['rows']['-10']['messages']['50'][1], 'edited')

    def test_resume_without_permalinks(self):
        with tempfile.TemporaryDirectory() as folder:
            state = ScanState(Path(folder)/'test.json', 7, fresh=True)
            stamp = datetime.now(timezone.utc).isoformat()
            state.data.update(stage='groups', groups={}, left_discovery_done=True,
                              rows={'-10': {'name':'test', 'messages': {
                                  str(i): [stamp, 'text'] for i in range(2573)}}})
            client = Fixture()
            client.get_messages = AsyncMock()
            with patch('recovery.recover_cached_peers', new_callable=AsyncMock):
                asyncio.run(search_own_messages(client, 7, [], lambda _: None, state, lambda _: None))
            client.get_messages.assert_not_called()
            self.assertEqual(len(state.rows()['-10'][1]), 2573)
            self.assertEqual(state.link('-1000000000025', 12), 'https://t.me/c/25/12')

    def test_exclude_during_group(self):
        with tempfile.TemporaryDirectory() as folder:
            state = ScanState(Path(folder)/'test.json', 7, fresh=True)
            state.data.update(stage='groups', groups={'-10':'first','-11':'second'}, left_discovery_done=True)
            client = Fixture()
            visited = []
            async def messages(group, **kwargs):
                visited.append(group.id)
                for i in range(5, 0, -1):
                    yield types.Message(id=i, peer_id=types.PeerChat(group.id), from_id=types.PeerUser(7),
                                        date=datetime.now(timezone.utc), message='test')
            client.iter_messages = messages
            client.get_entity = AsyncMock(side_effect=lambda key: NS(id=-key))
            def publish(rows):
                if '-10' in rows:
                    state.data['excluded'] = {'-10': 'first'}
            with patch('recovery.recover_cached_peers', new_callable=AsyncMock):
                asyncio.run(search_own_messages(client, 7, [], lambda _: None, state, publish))
            restored = ScanState(state.path, 7)
            self.assertEqual(visited, [10, 11])
            self.assertEqual(restored.data['group_done'], ['-11'])
            self.assertEqual(restored.data['excluded'], {'-10':'first'})
            self.assertEqual(len(restored.rows()['-10'][1]), 1)
            self.assertEqual(len(restored.rows()['-11'][1]), 5)

    def test_stage(self):
        self.assertEqual(stage_info(dict(stage='comments', channel_done=['1'], fallback=['1','2']))[1:], (1,2))
