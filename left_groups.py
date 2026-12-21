"""Discovery of left groups using Telegram's official Takeout API."""
import asyncio
import time
from i18n import tr
from telethon import errors, functions, types, utils


def format_wait(seconds):
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}'


async def discover_with_wait(client, state, progress, discover=None,
                             sleep=asyncio.sleep, clock=time.time):
    if discover is None: discover = discover_left_groups
    data = state.data
    while True:
        while data.get('left_wait_until', 0) > clock():
            remaining = data['left_wait_until'] - clock()
            progress(tr('Ожидание Telegram для поиска покинутых групп · осталось {}').format(format_wait(remaining)))
            retry = getattr(state, 'takeout_retry', None)
            if retry is not None and retry.is_set():
                retry.clear()
                if data.get('left_wait_reason', 'takeout') == 'takeout':
                    break
            await sleep(min(1, remaining))
        changed = data.pop('left_wait_until', None) is not None
        data.pop('left_wait_reason', None)
        if changed: state.save()
        progress(tr('Проверка покинутых групп и каналов…'))
        try:
            return await discover(client)
        except (errors.TakeoutInitDelayError, errors.FloodWaitError) as exc:
            data['left_wait_until'] = clock() + max(1, exc.seconds) + 1
            data['left_wait_reason'] = 'takeout' if isinstance(exc, errors.TakeoutInitDelayError) else 'flood'
            state.save()


def merge_left_groups(data, groups):
    added = 0
    channel_added = False
    for key, (title, channel) in groups.items():
        collection = data['channels'] if channel else data['groups']
        if key in collection: continue
        collection[key] = title
        added += 1
        channel_added |= channel
    if added:
        data['stage'] = 'links' if channel_added else 'groups'
    return added


async def discover_left_groups(client):
    # Some imported SQLite sessions contain an empty blob in takeout_id.
    # Telethon treats any non-None value as an active takeout, even b''.
    takeout_id = client.session.takeout_id
    if takeout_id is not None and (type(takeout_id) is not int or takeout_id == 0):
        client.session.takeout_id = None
        client.session.save()
    # Telethon requires no new flags when resuming an existing takeout.
    # A previous interruption can leave its ID in the local session.
    for attempt in range(2):
        try:
            return await _discover(client)
        except errors.TakeoutInvalidError:
            if attempt: raise
            client.session.takeout_id = None
            client.session.save()


async def _discover(client):
    groups = {}
    offset = 0
    seen_pages = set()
    context = (client.takeout() if client.session.takeout_id is not None
               else client.takeout(megagroups=True, channels=True))
    async with context as takeout:
        while True:
            result = await takeout(functions.channels.GetLeftChannelsRequest(offset=offset))
            chats = result.chats
            if not chats: break
            signature = tuple(chat.id for chat in chats)
            if signature in seen_pages: raise ValueError(tr('Telegram повторил страницу списка.'))
            seen_pages.add(signature)
            for chat in chats:
                if isinstance(chat, types.Channel) and (chat.megagroup or chat.gigagroup or chat.broadcast) and not getattr(chat, 'monoforum', False):
                    groups[str(utils.get_peer_id(chat))] = (chat.title, bool(chat.broadcast))
            offset += len(chats)
            if not isinstance(result, types.messages.ChatsSlice) or offset >= result.count: break
    return groups
