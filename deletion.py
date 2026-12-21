"""Delete only verified own messages and persist per-message outcomes."""
from i18n import tr
import asyncio
from telethon import errors, types


def retry_snapshot(report):
    result = {}
    for key, entries in report.items():
        ids = [int(mid) for mid, item in entries.items() if item['status'] in ('failed', 'pending')]
        if ids: result[key] = ids
    return result


def report_counts(report):
    counts = {}
    for entries in report.values():
        for item in entries.values():
            status = item['status']
            counts[status] = counts.get(status, 0) + 1
    return counts


async def delete_selected(client, state, snapshot, progress=lambda _: None, retry=False):
    account = await client.get_me()
    if account.id != state.account_id: raise RuntimeError('account_changed')
    data = state.data
    if not retry:
        data['deletion_report'] = {key: {str(mid): {'status': 'pending'} for mid in ids}
                                   for key, ids in snapshot.items()}
        state.save()
    report = data.setdefault('deletion_report', {})
    for key, ids in snapshot.items():
        entries = report.get(key, {})
        for start in range(0, len(ids), 50):
            batch_ids = [mid for mid in ids[start:start+50] if str(mid) in entries
                         and entries[str(mid)]['status'] in ('pending', 'failed')]
            if not batch_ids: continue
            progress(tr('Удаление · {}/{}').format(sum((report_counts(report).get(s, 0) for s in ('deleted', 'absent', 'failed', 'foreign'))), sum((len(v) for v in report.values()))))
            try:
                peer = await client.get_entity(int(key))
                messages = await client.get_messages(peer, ids=batch_ids)
                own = {m.id for m in messages if isinstance(m, types.Message)
                       and m.sender_id == account.id and m.chat_id == int(key)}
                other = {m.id for m in messages if isinstance(m, types.Message)} - own
                for mid in other: entries[str(mid)] = {'status': 'foreign'}
                for mid in set(batch_ids) - own - other: entries[str(mid)] = {'status': 'absent'}
                if own:
                    await client.delete_messages(peer, sorted(own), revoke=True)
                    remaining = await client.get_messages(peer, ids=list(own))
                    still_present = {m.id for m in remaining if isinstance(m, types.Message)}
                    for mid in own:
                        entries[str(mid)] = {'status': 'failed', 'error': 'still_present'} if mid in still_present else {'status': 'deleted'}
            except errors.FloodWaitError as exc:
                # Preserve pending IDs and respect the server's requested delay.
                state.save()
                progress(tr('Ожидание Telegram: {} сек.').format(exc.seconds))
                await asyncio.sleep(exc.seconds + 1)
                for mid in batch_ids:
                    if entries[str(mid)]['status'] == 'pending':
                        entries[str(mid)] = {'status': 'failed', 'error': 'flood_wait'}
            except (errors.RPCError, ValueError) as exc:
                for mid in batch_ids:
                    if entries[str(mid)]['status'] == 'pending':
                        entries[str(mid)] = {'status': 'failed', 'error': type(exc).__name__}
            row = data['rows'].get(key)
            if row:
                for mid in batch_ids:
                    if entries[str(mid)]['status'] in ('deleted', 'absent'):
                        row['messages'].pop(str(mid), None)
                        row.get('links', {}).pop(str(mid), None)
                        row.get('kinds', {}).pop(str(mid), None)
                if not row['messages']: data['rows'].pop(key, None)
            state.save()
            await asyncio.sleep(1)
    return report_counts(report)
