from i18n import tr
import asyncio
import json
import time
import vault
import threading
from datetime import datetime
from pathlib import Path
from telethon import errors, functions, types, utils
from message_tools import message_kind
from left_groups import discover_with_wait, merge_left_groups


def message_link(peer_id, message_id, username=None):
    real_id, peer_type = utils.resolve_id(int(peer_id))
    if peer_type is not types.PeerChannel:
        return None
    path = username or f'c/{real_id}'
    return f'https://t.me/{path}/{int(message_id)}'


def comment_link(channel, post_id, comment_id):
    base = message_link(utils.get_peer_id(channel), post_id, getattr(channel, 'username', None))
    return f'{base}?comment={int(comment_id)}' if base else None


async def resolve_message_link(client, group, msg, state=None):
    fallback = message_link(msg.chat_id, msg.id, getattr(group, 'username', None))
    reply = getattr(msg, 'reply_to', None)
    root_id = getattr(reply, 'reply_to_top_id', None) or getattr(reply, 'reply_to_msg_id', None)
    if not root_id:
        return fallback
    # A forwarded post is immutable. Never cache missing posts or access errors.
    key = f'{msg.chat_id}:{root_id}'
    roots = state.data.setdefault('post_sources', {}) if state else {}
    channels = state.channel_cache if state else {}
    try:
        if key in roots:
            raw, post_id = roots[key]
            source = types.PeerChannel(raw)
        else:
            root = await client.get_messages(group, ids=root_id)
            forwarded = getattr(root, 'fwd_from', None)
            source = getattr(forwarded, 'from_id', None)
            post_id = getattr(forwarded, 'channel_post', None)
            if not isinstance(source, types.PeerChannel) or not post_id:
                return fallback
            roots[key] = [source.channel_id, post_id]
        try:
            if source.channel_id not in channels:
                channels[source.channel_id] = await client.get_entity(source)
            return comment_link(channels[source.channel_id], post_id, msg.id)
        except (errors.RPCError, ValueError):
            base = message_link(utils.get_peer_id(source), post_id)
            return f'{base}?comment={msg.id}' if base else fallback
    except (errors.RPCError, ValueError):
        return fallback



class ScanState:
    def __init__(self, path, account_id, fresh=False):
        self.takeout_retry = threading.Event()
        self.channel_cache = {}
        self.path = Path(path)
        self.account_id = account_id
        self._lock = threading.RLock()
        self._saved_at = 0.0
        self.data = {'account': account_id, 'stage': 'discover', 'groups': {}, 'channels': {},
                     'linked': {}, 'fallback': [], 'seen': [], 'linked_done': [], 'group_done': [],
                     'channel_done': [], 'group_cursor': {}, 'post_cursor': {}, 'thread_cursor': {},
                     'rows': {}, 'errors': []}
        if not fresh and self.path.exists():
            saved = json.loads(vault.read(self.path, b'scan'))
            if saved.get('account') == account_id:
                self.data = saved

    def save(self, force=True):
        with self._lock:
            if not force and time.monotonic() - self._saved_at < 2:
                return
            started = time.monotonic()
            payload = json.dumps(self.data, ensure_ascii=False)
            vault.write(self.path, payload.encode('utf8'), b'scan')
            self._saved_at = time.monotonic()
            metrics = self.data.setdefault('metrics', {})
            metrics['writes'] = metrics.get('writes', 0) + 1
            metrics['disk_ms'] = metrics.get('disk_ms', 0) + round((self._saved_at-started)*1000)

    def checkpoint(self):
        self.save(force=False)

    def rows(self):
        return {key: (row['name'], [(int(mid), datetime.fromisoformat(value[0]), value[1])
                for mid, value in row['messages'].items()]) for key, row in self.data['rows'].items()}

    def add(self, message, name, link=None, preferred=False):
        key = str(message.chat_id)
        row = self.data['rows'].setdefault(key, {'name': name, 'messages': {}})
        mid = str(message.id)
        changed = mid not in row['messages']
        if changed:
            row['messages'][mid] = [message.date.isoformat(), message.message or '[медиа]']
        kinds = row.setdefault('kinds', {})
        if kinds.get(mid) != message_kind(message):
            kinds[mid] = message_kind(message)
            changed = True
        if link:
            links = row.setdefault('links', {})
            if (preferred or mid not in links) and links.get(mid) != link:
                links[mid] = link
                changed = True
        return changed

    def link(self, key, mid):
        row = self.data['rows'].get(str(key), {})
        return row.get('links', {}).get(str(mid)) or message_link(key, mid)


async def search_own_messages(client, account_id, cached_ids, progress, state, publish):
    me = await client.get_me()
    if me.id != account_id:
        raise RuntimeError('account_changed')
    d = state.data
    coverage = d.setdefault('discussion_coverage', {})
    coverage_since = d.setdefault('discussion_coverage_since', {})
    coverage_before_id = d.setdefault('discussion_coverage_before_id', {})
    # Re-evaluate older fallback decisions once using the finer visible-history boundary.
    if d.get('coverage_version', 1) < 3:
        for key in [k for k, value in coverage.items() if value == 'fallback']:
            coverage.pop(key)
        d['coverage_version'] = 3
        state.save()
    coverage_stats = d.setdefault('coverage_stats', {'skipped_threads': 0, 'scanned_threads': 0})
    coverage_stats.setdefault('unavailable_threads', 0)
    blocked_history = d.setdefault('blocked_history', {})
    def save():
        state.save()
    async def wait_for_telegram(seconds=0):
        if seconds:
            d['wait_until'] = max(d.get('wait_until', 0), time.time() + seconds + 1)
            save()
        while d.get('wait_until', 0) > time.time():
            remaining = max(1, int(d['wait_until'] - time.time()))
            progress(tr('Ожидание Telegram: {} сек.').format(remaining))
            await asyncio.sleep(min(10, remaining))
        if d.pop('wait_until', None) is not None: save()
    def excluded(key):
        return key in d.get('excluded', {})

    def found(msg, name, link=None, preferred=False):
        if excluded(str(msg.chat_id)): return
        if isinstance(msg, types.Message) and msg.sender_id == me.id and msg.chat_id:
            if state.add(msg, name, link, preferred):
                save()
                publish(state.rows())
    def error(label, exc):
        d['errors'].append(f'{label}: {type(exc).__name__} ({getattr(exc, "message", "")})')
        print(f'search_error={type(exc).__name__}:{getattr(exc, "message", "")}', flush=True)
    def add_entity(entity):
        key = str(utils.get_peer_id(entity))
        if getattr(entity, 'monoforum', False): return
        if isinstance(entity, types.Chat) or isinstance(entity, types.Channel) and (entity.megagroup or entity.gigagroup):
            d['groups'][key] = entity.title
        elif isinstance(entity, types.Channel) and entity.broadcast:
            d['channels'][key] = entity.title
    async def discussion_covered(channel, post, replies):
        group_id = getattr(replies, 'channel_id', None)
        if not group_id:
            return False
        peer_id = utils.get_peer_id(types.PeerChannel(group_id))
        key = str(peer_id)
        if key in coverage:
            if coverage[key] == 'complete': return True
            if coverage[key] == 'partial': return post.date > datetime.fromisoformat(coverage_since[key])
            return False
        progress(tr('Проверка истории обсуждения: {}').format(channel.title))
        while True:
            try:
                try:
                    group = await client.get_entity(types.PeerChannel(group_id))
                except errors.FloodWaitError:
                    raise
                except (errors.RPCError, ValueError):
                    data = await client(functions.messages.GetDiscussionMessageRequest(channel, post.id))
                    group = next((chat for chat in data.chats if isinstance(chat, types.Channel) and chat.id == group_id), None)
                    if group is None:
                        coverage[key] = 'fallback'
                        save()
                        return False
                if not isinstance(group, types.Channel) or getattr(group, 'monoforum', False):
                    coverage[key] = 'fallback'
                    save()
                    return False
                full = (await client(functions.channels.GetFullChannelRequest(group))).full_chat
                hidden = bool(getattr(full, 'hidden_prehistory', False) or getattr(full, 'available_min_id', None))
                # Require direct history access as well as a complete exact author search.
                # A private or inaccessible discussion still needs the original post-thread path.
                try:
                    oldest = await client.get_messages(group, limit=1, reverse=True)
                except errors.ChannelPrivateError:
                    oldest = []
                boundary = getattr(full, 'available_min_id', None) or 0
                first_visible_date = None
                if oldest and getattr(oldest[0], 'date', None) and oldest[0].id > boundary:
                    first_visible_date = oldest[0].date
                # Telegram's takeout API explicitly uses messages.search(from_id=self)
                # when history is inaccessible after leaving a channel or group.
                if first_visible_date is None and (hidden or not getattr(group, 'left', False)):
                    coverage[key] = 'fallback'
                    save()
                    return False
                offset = 0
                expected = None
                received = set()
                while True:
                    if excluded(key): return False
                    result = await client(functions.messages.SearchRequest(
                        peer=group, q='', from_id=types.InputPeerSelf(), filter=types.InputMessagesFilterEmpty(),
                        min_date=None, max_date=None, offset_id=offset, add_offset=0, limit=100,
                        max_id=0, min_id=0, hash=0))
                    if getattr(result, 'inexact', False) or not hasattr(result, 'messages'):
                        break
                    page = result.messages
                    if expected is None:
                        expected = getattr(result, 'count', len(page))
                    elif getattr(result, 'count', expected) != expected:
                        break
                    for msg in page:
                        if excluded(key): return False
                        if isinstance(msg, types.Message) and msg.sender_id == me.id and msg.chat_id == peer_id:
                            received.add(msg.id)
                            found(msg, group.title, await resolve_message_link(client, group, msg, state))
                    if not page or len(received) >= expected:
                        if len(received) == expected:
                            if hidden:
                                coverage[key] = 'partial'
                                coverage_since[key] = first_visible_date.isoformat()
                                if boundary: coverage_before_id[key] = boundary
                                save()
                                print(f'discussion_coverage_partial messages={len(received)}', flush=True)
                                progress(tr('{} · доступная история проверена, старые ветки будут проверены отдельно').format(channel.title))
                                return post.date > first_visible_date
                            coverage[key] = 'complete'
                            save()
                            progress(tr('{} · история обсуждения проверена целиком, повторный обход не нужен').format(channel.title))
                            print(f'discussion_coverage_complete messages={len(received)}', flush=True)
                            return True
                        break
                    next_offset = min(msg.id for msg in page)
                    if offset and next_offset >= offset: break
                    offset = next_offset
                    await asyncio.sleep(1)
                coverage[key] = 'fallback'
                save()
                return False
            except errors.FloodWaitError as exc:
                await wait_for_telegram(exc.seconds)
            except (errors.RPCError, ValueError) as exc:
                coverage[key] = 'fallback'
                save()
                print(f'discussion_coverage_fallback={type(exc).__name__}', flush=True)
                return False

    async def thread_unavailable(channel, post, replies):
        group_id = getattr(replies, 'channel_id', None)
        group_key = str(utils.get_peer_id(types.PeerChannel(group_id))) if group_id else ''
        cutoff = coverage_before_id.get(group_key, 0)
        max_id = getattr(replies, 'max_id', None)
        if coverage.get(group_key) != 'partial' or not cutoff or not max_id or max_id > cutoff:
            return False
        if group_key in blocked_history:
            return blocked_history[group_key] == cutoff
        while True:
            try:
                result = await client(functions.messages.GetRepliesRequest(
                    peer=channel, msg_id=post.id, offset_id=0, offset_date=None,
                    add_offset=0, limit=1, max_id=0, min_id=0, hash=0))
                unavailable = getattr(result, 'count', None) == 0 and not getattr(result, 'messages', None)
                blocked_history[group_key] = cutoff if unavailable else 0
                save()
                if unavailable:
                    print('confirmed hidden thread unavailable', flush=True)
                return unavailable
            except errors.FloodWaitError as exc:
                await wait_for_telegram(exc.seconds)
            except (errors.RPCError, ValueError):
                blocked_history[group_key] = 0
                save()
                return False

    publish(state.rows())
    await wait_for_telegram()
    # ScanState.link builds missing channel links locally. Basic groups may
    # never have a permalink, so resuming must not fetch old messages for URLs.
    if d['stage'] == 'complete':
        return state.rows(), d['errors']
    if d['stage'] == 'discover':
        async for dialog in client.iter_dialogs():
            add_entity(dialog.entity)
            key = str(dialog.id)
            if key not in d['seen']: d['seen'].append(key)
            state.checkpoint()
        for index, peer_id in enumerate(cached_ids, 1):
            key = str(peer_id)
            if key in d['seen']: continue
            progress(tr('Известные чаты: {}/{}').format(index, len(cached_ids)))
            try:
                add_entity(await client.get_entity(peer_id))
            except (errors.RPCError, ValueError) as exc:
                error(key, exc)
            d['seen'].append(key)
            state.checkpoint()
        d['stage'] = 'links'
        save()
    if d['stage'] == 'links':
        for index, (key, title) in enumerate(d['channels'].items(), 1):
            if key in d['linked_done']: continue
            progress(tr('Обсуждения {}/{}: {}').format(index, len(d['channels']), title))
            try:
                channel = await client.get_entity(int(key))
                data = await client(functions.channels.GetFullChannelRequest(channel))
                linked_id = data.full_chat.linked_chat_id
                if linked_id:
                    group = next((chat for chat in data.chats if chat.id == linked_id and isinstance(chat, types.Channel)), None)
                    if group is None: group = await client.get_entity(types.PeerChannel(linked_id))
                    if not getattr(group, 'monoforum', False):
                        group_key = str(utils.get_peer_id(group))
                        d['groups'][group_key] = group.title
                        d['linked'][group_key] = key
                        # All linked channels are eligible for historical comment scanning.
                        if key not in d['fallback']: d['fallback'].append(key)
            except (errors.RPCError, ValueError) as exc:
                error(title, exc)
            d['linked_done'].append(key)
            save()
        d['stage'] = 'groups'
        save()
    if d['stage'] == 'groups':
        for index, (key, title) in enumerate(d['groups'].items(), 1):
            if key in d['group_done'] or excluded(key): continue
            checked = 0
            progress(tr('Группы {}/{}: {}').format(index, len(d['groups']), title))
            while True:
                try:
                    if excluded(key): break
                    group = await client.get_entity(int(key))
                    args = {} if isinstance(group, types.Chat) else {'from_user': me.id}
                    async for msg in client.iter_messages(group, offset_id=d['group_cursor'].get(key, 0), **args):
                        if excluded(key): break
                        if isinstance(msg, types.Message) and msg.sender_id == me.id:
                            found(msg, title, await resolve_message_link(client, group, msg, state))
                        checked += 1
                        if checked % 100 == 0:
                            progress(tr('{} · за этот проход проверено {} сообщений').format(title, checked))
                        d['group_cursor'][key] = msg.id
                        state.checkpoint()
                except errors.FloodWaitError as exc:
                    await wait_for_telegram(exc.seconds)
                    continue
                except (errors.RPCError, ValueError) as exc:
                    if key not in d['linked']: error(title, exc)
                break
            if not excluded(key): d['group_done'].append(key)
            save()
        d['stage'] = 'comments'
        save()
    if d['stage'] == 'comments': progress(tr('Проверяем обсуждения каналов'))
    for index, key in enumerate(d['fallback'], 1):
        if key in d['channel_done']: continue
        title = d['channels'][key]
        progress(tr('Канал {}/{}: {}').format(index, len(d['fallback']), title))
        while True:
            try:
                channel = await client.get_entity(int(key))
                posts_checked = 0
                async for post in client.iter_messages(channel, offset_id=d['post_cursor'].get(key, 0), wait_time=1):
                    posts_checked += 1
                    if posts_checked % 50 == 0:
                        progress(tr('{} · канал {}/{} · постов {} · без повторов {} · скрытых {}').format(title, index, len(d['fallback']), posts_checked, coverage_stats['skipped_threads'], coverage_stats['unavailable_threads']))
                    replies = getattr(post, 'replies', None)
                    if replies and replies.comments and replies.replies:
                        discussion_id = getattr(replies, 'channel_id', None)
                        if discussion_id and excluded(str(utils.get_peer_id(types.PeerChannel(discussion_id)))):
                            d['post_cursor'][key] = post.id
                            state.checkpoint()
                            continue
                        thread_key = f'{key}:{post.id}'
                        if thread_key not in d['thread_cursor'] and await discussion_covered(channel, post, replies):
                            coverage_stats['skipped_threads'] += 1
                            d['post_cursor'][key] = post.id
                            state.checkpoint()
                            continue
                        if thread_key not in d['thread_cursor'] and await thread_unavailable(channel, post, replies):
                            coverage_stats['unavailable_threads'] += 1
                            d['post_cursor'][key] = post.id
                            state.checkpoint()
                            continue
                        progress(tr('{} · канал {}/{} · пост {}').format(title, index, len(d['fallback']), post.id))
                        checked_replies = 0
                        while True:
                            try:
                                group_id = getattr(replies, 'channel_id', None)
                                group_key = str(utils.get_peer_id(types.PeerChannel(group_id))) if group_id else ''
                                cutoff = coverage_before_id.get(group_key, 0) if coverage.get(group_key) == 'partial' else 0
                                # A direct exact search already covered all visible messages above this boundary.
                                offset = d['thread_cursor'].get(thread_key, 0)
                                if cutoff: offset = min(offset, cutoff + 1) if offset else cutoff + 1
                                async for msg in client.iter_messages(channel, reply_to=post.id, offset_id=offset, wait_time=1):
                                    if excluded(group_key) or excluded(str(msg.chat_id)): break
                                    checked_replies += 1
                                    if checked_replies % 100 == 0:
                                        progress(tr('{} · пост {} · проверено {} комментариев').format(title, post.id, checked_replies))
                                    found(msg, tr('Обсуждение {}').format(title), comment_link(channel, post.id, msg.id), preferred=True)
                                    d['thread_cursor'][thread_key] = msg.id
                                    if checked_replies % 100 == 0: state.checkpoint()
                                break
                            except errors.FloodWaitError as exc:
                                await wait_for_telegram(exc.seconds)
                            except errors.RPCError as exc:
                                error(title, exc)
                                break
                        coverage_stats['scanned_threads'] += 1
                        d['thread_cursor'].pop(thread_key, None)
                    d['post_cursor'][key] = post.id
                    state.checkpoint()
            except errors.FloodWaitError as exc:
                await wait_for_telegram(exc.seconds)
                continue
            except (errors.RPCError, ValueError) as exc:
                error(title, exc)
            break
        d['channel_done'].append(key)
        save()
    d['stage'] = 'recovery'
    save()
    from recovery import recover_cached_peers
    await recover_cached_peers(client, state, progress, publish)
    if not d.get('left_discovery_done'):
        d['stage'] = 'left'
        save()
        try:
            groups = await discover_with_wait(client, state, progress)
        except (errors.RPCError, ValueError, OSError) as exc:
            d['left_discovery_error'] = type(exc).__name__
            groups = {}
            progress(tr('Telegram не позволил проверить покинутые группы'))
        d['left_discovery_done'] = True
        d['left_discovery_count'] = len(groups)
        added = merge_left_groups(d, groups)
        d['left_discovery_added'] = added
        save()
        if added:
            progress(tr('Добавлено покинутых групп и каналов: {}').format(added))
            return await search_own_messages(client, account_id, cached_ids, progress, state, publish)
    d['stage'] = 'complete'
    save()
    return state.rows(), d['errors']
