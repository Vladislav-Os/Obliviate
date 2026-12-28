"""History scan for the signed-in user's ordinary reactions."""
import asyncio
from telethon import errors, functions, types, utils
from search import message_link
from i18n import tr


def chosen(info):
    if info is None or info.min:
        return None
    if info.reactions_as_tags:
        return []
    return [getattr(c.reaction, 'emoticon', None) or f'◇{c.reaction.document_id}'
            for c in info.results if c.chosen_order is not None
            and isinstance(c.reaction, (types.ReactionEmoji, types.ReactionCustomEmoji))]


async def full(client, peer, ids):
    reply = await client(functions.messages.GetMessagesReactionsRequest(peer, ids))
    return {u.msg_id: chosen(u.reactions) for u in getattr(reply, 'updates', ())
            if isinstance(u, types.UpdateMessageReactions) and utils.get_peer_id(u.peer) == utils.get_peer_id(peer)}


async def dialogs(client):
    return [{'id': d.id, 'title': d.name or str(d.id)} async for d in client.iter_dialogs()
            if isinstance(d.entity, (types.Channel, types.Chat))
            and not getattr(d.entity, 'left', False) and not getattr(d.entity, 'monoforum', False)]


async def scan(client, state, job, pause, report):
    client.flood_sleep_threshold = 0
    rows = state.data['reaction_scan']['results']
    index = {(r['peer'], r['id']): r for r in rows}
    # Telethon marked IDs are positive for users. Rebase legacy scan offsets.
    original = job['peers']
    start = job.get('peer_index', 0)
    if start < len(original) and int(original[start]['id']) >= 0:
        job['cursor'] = 0
    job['peer_index'] = sum(int(p['id']) < 0 for p in original[:start])
    peers = job['peers'] = [p for p in original if int(p['id']) < 0]
    try:
        for i in range(job.get('peer_index', 0), len(peers)):
            entry = peers[i]
            key = str(entry['id'])
            def notify(wait=0):
                report((key, entry['title'], i+1, len(peers), job.get('messages_checked', 0), wait))
            if pause.is_set():
                return
            notify()
            while key not in state.data.get('excluded', {}):
                if pause.is_set():
                    return
                try:
                    peer = await client.get_input_entity(entry['id'])
                    if not isinstance(peer, (types.InputPeerChat, types.InputPeerChannel)):
                        break
                    batch = await client.get_messages(peer, limit=100, offset_id=job.get('cursor', 0))
                    if not batch or key in state.data.get('excluded', {}):
                        break
                    found = {m.id: chosen(m.reactions) for m in batch if getattr(m, 'reactions', None)}
                    ids = [mid for mid, value in found.items() if value is None]
                    if ids:
                        try:
                            found.update(await full(client, peer, ids))
                        except errors.FloodWaitError:
                            raise
                        except errors.RPCError:
                            pass
                    for m in batch:
                        mine = found.get(m.id, [])
                        if mine is None:
                            job['unverified_messages'] = job.get('unverified_messages', 0) + 1
                            continue
                        row = index.get((key, m.id))
                        if mine:
                            item = dict(peer=key, title=entry['title'], id=m.id, date=m.date.isoformat(),
                                        message=(getattr(m, 'message', '') or '[медиа]')[:200],
                                        reactions=mine, link=message_link(key, m.id), removed=False)
                            if row is None:
                                rows.append(item)
                                index[key, m.id] = item
                            else:
                                row.update(item)
                        elif row:
                            row['removed'] = True
                    job['cursor'] = batch[-1].id
                    job['messages_checked'] = job.get('messages_checked', 0) + len(batch)
                    state.checkpoint()
                    notify()
                    await asyncio.sleep(1)
                except errors.FloodWaitError as exc:
                    for seconds in range(exc.seconds, 0, -1):
                        if pause.is_set():
                            return
                        notify(seconds)
                        await asyncio.sleep(1)
                except (errors.RPCError, ValueError) as exc:
                    job.setdefault('errors', []).append(type(exc).__name__)
                    break
            job.update(peer_index=i+1, cursor=0)
            state.checkpoint()
        job['done'] = True
    finally:
        state.save()


async def remove_selected(client, state, items, progress):
    if (await client.get_me()).id != state.account_id:
        raise ValueError()
    client.flood_sleep_threshold = 0
    removed = 0
    total = sum(len(selection) for _, selection in items)
    try:
        for i, (row, selection) in enumerate(items, 1):
            progress((i, len(items)))
            try:
                if int(row['peer']) >= 0: continue
                peer = await client.get_input_entity(int(row['peer']))
                mid = row['id']
                current = (await full(client, peer, [mid])).get(mid)
                if current is None or set(current) != set(row['reactions']):
                    continue
                remaining = [x for x in current if x not in selection]
                keep = [types.ReactionCustomEmoji(int(x[1:])) if x.startswith('◇')
                        else types.ReactionEmoji(x) for x in remaining]
                await client(functions.messages.SendReactionRequest(peer=peer, msg_id=mid, reaction=keep or None))
                after = (await full(client, peer, [mid])).get(mid)
                if after is not None and set(after) == set(remaining):
                    removed += len(selection)
                    row.update(removed=not after, reactions=after)
                    state.checkpoint()
            except errors.FloodWaitError as exc:
                return removed, total, exc.seconds
            except (errors.RPCError, ValueError):
                pass
            if i < len(items):
                await asyncio.sleep(1)
    finally:
        state.save()
    return removed, total, 0
