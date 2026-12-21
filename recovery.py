from i18n import tr
import asyncio
import re
import time
from telethon import errors, functions, types, utils
from search import message_link


async def recover_cached_peers(client, state, progress=lambda _: None, publish=lambda _: None):
    account = await client.get_me()
    if account.id != state.account_id:
        raise RuntimeError('account_changed')
    data = state.data
    attempts = data.setdefault('recovery_attempts', {})
    candidates = []
    for entry in data['errors']:
        match = re.match(r'(-\d+): (ChatIdInvalidError|ChannelPrivateError)', entry)
        if match and match.group(1) not in attempts:
            candidates.append((match.group(1), entry))
    for index, (key, original) in enumerate(candidates, 1):
        if key in data.get('excluded', {}): continue
        progress(tr('Повторная проверка недоступных чатов: {}/{}').format(index, len(candidates)))
        while True:
            try:
                wait = data.get('wait_until', 0) - time.time()
                if wait > 0:
                    await asyncio.sleep(wait + 1)
                data.pop('wait_until', None)
                raw_id, kind = utils.resolve_id(int(key))
                if kind is types.PeerChat:
                    peer = types.InputPeerChat(raw_id)
                elif kind is types.PeerChannel:
                    peer = await client.get_input_entity(int(key))
                else:
                    attempts[key] = 'invalid_peer_type'
                    break
                offset = 0
                expected = None
                seen = set()
                complete = False
                while True:
                    if key in data.get('excluded', {}): break
                    result = await client(functions.messages.SearchRequest(
                        peer=peer, q='', from_id=types.InputPeerSelf(), filter=types.InputMessagesFilterEmpty(),
                        min_date=None, max_date=None, offset_id=offset, add_offset=0, limit=100,
                        max_id=0, min_id=0, hash=0))
                    if getattr(result, 'inexact', False) or not hasattr(result, 'messages'):
                        break
                    page = result.messages
                    count = getattr(result, 'count', len(page))
                    if expected is None: expected = count
                    elif expected != count: break
                    title = next((chat.title for chat in getattr(result, 'chats', [])
                                  if utils.get_peer_id(chat) == int(key) and getattr(chat, 'title', None)), tr('Чат {}').format(key))
                    for message in page:
                        if key in data.get('excluded', {}): break
                        if isinstance(message, types.Message) and message.sender_id == account.id and message.chat_id == int(key):
                            seen.add(message.id)
                            if state.add(message, title, message_link(key, message.id)):
                                state.save()
                                publish(state.rows())
                    if not page or len(seen) >= expected:
                        complete = len(seen) == expected
                        break
                    next_offset = min(message.id for message in page)
                    if offset and next_offset >= offset: break
                    offset = next_offset
                    await asyncio.sleep(1)
                attempts[key] = 'exact' if complete else 'inexact'
                if complete and original in data['errors']: data['errors'].remove(original)
                print(f'cached_peer_recovery={attempts[key]} matches={len(seen)}', flush=True)
                break
            except errors.FloodWaitError as exc:
                data['wait_until'] = time.time() + exc.seconds + 1
                state.save()
                progress(tr('Ожидание Telegram: {} сек.').format(exc.seconds))
                await asyncio.sleep(exc.seconds + 1)
            except (errors.RPCError, ValueError) as exc:
                attempts[key] = type(exc).__name__
                print(f'cached_peer_recovery={type(exc).__name__}:{getattr(exc, "message", "")}', flush=True)
                break
        state.save()
        await asyncio.sleep(1)
    return attempts
