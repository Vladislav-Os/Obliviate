import asyncio
import io
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telethon import types
from deletion import delete_selected, retry_snapshot, report_counts
from message_tools import matches_filter, message_kind, parse_chat_reference, render_photo
from search import ScanState, search_own_messages
from left_groups import discover_left_groups, discover_with_wait, format_wait, merge_left_groups
from telethon import errors


def message(mid, author=7):
    return types.Message(id=mid, peer_id=types.PeerChat(10), from_id=types.PeerUser(author),
                         date=datetime.now(timezone.utc), message='test')


class FeatureTests(unittest.TestCase):
    def test_references(self):
        self.assertEqual(parse_chat_reference('https://t.me/example_group/42'), 'example_group')
        self.assertEqual(parse_chat_reference('https://t.me/c/12345/2'), -10012345)
        self.assertEqual(parse_chat_reference('@example_group'), 'example_group')
        for value in ('https://evil.example/group', 'https://t.me/+invite', ''):
            with self.assertRaises(ValueError): parse_chat_reference(value)

    def test_filter_and_kind(self):
        self.assertTrue(matches_filter(date(2024, 1, 1), 'Фото', date(2024, 1, 1), date(2024, 1, 2), {'Фото'}))
        self.assertFalse(matches_filter(date(2024, 1, 3), 'Фото', None, date(2024, 1, 2), {'Фото'}))
        self.assertEqual(message_kind(message(1)), 'Текст')
        self.assertEqual(message_kind(SimpleNamespace(photo=True)), 'Фото')

    def test_photo_bounds(self):
        with self.assertRaises(ValueError): render_photo(b'x' * (2 * 1024 * 1024 + 1))
        from PIL import Image
        stream = io.BytesIO()
        Image.new('RGB', (1000, 800)).save(stream, format='PNG')
        self.assertLessEqual(render_photo(stream.getvalue()).width, 640)

    def test_delete_only_own_and_retry(self):
        async def exercise(path):
            state = ScanState(path, 7)
            state.data['rows'] = {'-10': {'name': 'test', 'messages': {
                str(i): ['2024-01-01', 'test'] for i in (1, 2, 3)}}}
            live = {1: message(1), 2: message(2, 8), 3: message(3)}
            client = SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(id=7)),
                                     get_entity=AsyncMock(return_value='peer'))
            async def get_messages(peer, ids): return [live.get(mid) for mid in ids]
            async def delete_messages(peer, ids, revoke):
                self.assertTrue(revoke)
                self.assertEqual(ids, [1, 3])
                live.pop(1)
            client.get_messages = get_messages
            client.delete_messages = delete_messages
            with patch('deletion.asyncio.sleep', new_callable=AsyncMock):
                counts = await delete_selected(client, state, {'-10': [1, 2, 3]})
            self.assertEqual(counts, {'deleted': 1, 'foreign': 1, 'failed': 1})
            self.assertEqual(retry_snapshot(state.data['deletion_report']), {'-10': [3]})
            self.assertNotIn('1', state.data['rows']['-10']['messages'])
            self.assertIn('2', state.data['rows']['-10']['messages'])
            self.assertEqual(report_counts(state.data['deletion_report']), counts)
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(exercise(Path(directory) / 'state.json'))

    def test_delete_error_keeps_retry(self):
        async def exercise(path):
            state = ScanState(path, 7)
            client = SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(id=7)),
                                     get_entity=AsyncMock(side_effect=ValueError('unavailable')))
            with patch('deletion.asyncio.sleep', new_callable=AsyncMock):
                await delete_selected(client, state, {'-10': [1]})
            self.assertEqual(retry_snapshot(state.data['deletion_report']), {'-10': [1]})
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(exercise(Path(directory) / 'state.json'))

    def test_takeout_pagination(self):
        async def exercise():
            class Context:
                async def __aenter__(self): return self
                async def __aexit__(self, *args): pass
                async def __call__(self, request): return types.messages.Chats(chats=[])
            client = SimpleNamespace(session=SimpleNamespace(takeout_id=None), takeout=lambda **kwargs: Context())
            self.assertEqual(await discover_left_groups(client), {})
        asyncio.run(exercise())

    def test_takeout_multiple_pages(self):
        async def exercise():
            photo = types.ChatPhotoEmpty()
            group = types.Channel(id=10, title='Группа', photo=photo, date=None, megagroup=True)
            channel = types.Channel(id=11, title='Канал', photo=photo, date=None, broadcast=True)
            offsets = []
            class Context:
                async def __aenter__(self): return self
                async def __aexit__(self, *args): pass
                async def __call__(self, request):
                    offsets.append(request.offset)
                    return types.messages.ChatsSlice(count=2, chats=[group if request.offset == 0 else channel])
            client = SimpleNamespace(session=SimpleNamespace(takeout_id=None), takeout=lambda **kwargs: Context())
            result = await discover_left_groups(client)
            self.assertEqual(offsets, [0, 1])
            self.assertEqual(len(result), 2)
            self.assertEqual(sorted(is_channel for _, is_channel in result.values()), [False, True])
        asyncio.run(exercise())

    def test_resume_existing_takeout_without_new_flags(self):
        async def exercise():
            calls = []
            class Context:
                async def __aenter__(self): return self
                async def __aexit__(self, *args): pass
                async def __call__(self, request): return types.messages.Chats(chats=[])
            def takeout(**kwargs):
                calls.append(kwargs)
                return Context()
            client = SimpleNamespace(session=SimpleNamespace(takeout_id=123), takeout=takeout)
            self.assertEqual(await discover_left_groups(client), {})
            self.assertEqual(calls, [{}])
        asyncio.run(exercise())

    def test_empty_blob_is_not_an_active_takeout(self):
        async def exercise():
            calls = []
            session = SimpleNamespace(takeout_id=b'', save=lambda: calls.append('saved'))
            class Context:
                async def __aenter__(self): return self
                async def __aexit__(self, *args): pass
                async def __call__(self, request): return types.messages.Chats(chats=[])
            def takeout(**kwargs):
                self.assertIsNone(session.takeout_id)
                self.assertTrue(kwargs['megagroups'])
                return Context()
            client = SimpleNamespace(session=session, takeout=takeout)
            self.assertEqual(await discover_left_groups(client), {})
            self.assertEqual(calls, ['saved'])
        asyncio.run(exercise())

    def test_wait_is_saved_and_resumed(self):
        async def exercise():
            now = [100.0]
            saved, events, calls = [], [], []
            state = SimpleNamespace(data={'left_wait_until': 105}, save=lambda: saved.append(True))
            async def sleep(seconds): now[0] += seconds
            async def discover(client):
                calls.append(now[0])
                if len(calls) == 1: raise errors.TakeoutInitDelayError(request=None, capture=20)
                return {'-10010': ('Группа', False)}
            result = await discover_with_wait(None, state, events.append, discover, sleep, lambda: now[0])
            self.assertEqual(result['-10010'][0], 'Группа')
            self.assertGreaterEqual(calls[1] - calls[0], 20)
            self.assertTrue(saved)
            self.assertNotIn('left_wait_until', state.data)
            self.assertTrue(any(event.startswith(('Waiting for Telegram', 'Ожидание Telegram')) for event in events))
            self.assertEqual(format_wait(3661), '01:01:01')
        asyncio.run(exercise())

    def test_merge_discovered_groups(self):
        data = {'groups': {'-1': 'Старая'}, 'channels': {}, 'stage': 'left'}
        count = merge_left_groups(data, {'-1': ('Старая', False), '-2': ('Новая', False),
                                         '-3': ('Канал', True)})
        self.assertEqual(count, 2)
        self.assertEqual(data['stage'], 'links')

    def test_search_includes_discovered_groups_once(self):
        async def exercise(path):
            state = ScanState(path, 7)
            state.data['stage'] = 'recovery'
            class Client:
                async def get_me(self): return SimpleNamespace(id=7)
                async def get_entity(self, key): return SimpleNamespace(id=key)
                async def __call__(self, request):
                    return SimpleNamespace(full_chat=SimpleNamespace(linked_chat_id=None))
                async def iter_messages(self, *args, **kwargs):
                    if False: yield None
            discovered = {'-10010': ('Группа', False), '-10011': ('Канал', True)}
            with patch('search.discover_with_wait', new_callable=AsyncMock, return_value=discovered) as discover, \
                 patch('recovery.recover_cached_peers', new_callable=AsyncMock):
                await search_own_messages(Client(), 7, [], lambda _: None, state, lambda _: None)
            self.assertEqual(state.data['stage'], 'complete')
            self.assertEqual(state.data['group_done'], ['-10010'])
            self.assertEqual(state.data['linked_done'], ['-10011'])
            self.assertTrue(state.data['left_discovery_done'])
            discover.assert_awaited_once()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(exercise(Path(directory) / 'state.json'))


if __name__ == '__main__':
    unittest.main()
