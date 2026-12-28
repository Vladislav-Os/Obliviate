"""Read outgoing paid reactions and change their public visibility."""
from dataclasses import dataclass
from decimal import Decimal
from datetime import datetime

from telethon import functions, types, utils

from search import message_link


@dataclass
class StarReaction:
    date: datetime | None
    title: str
    amount: Decimal
    peer: object | None
    message_id: int | None
    link: str | None


def reaction_rows(status):
    chats = {utils.get_peer_id(chat): chat for chat in status.chats}
    for tx in status.history or []:
        if not getattr(tx, 'reaction', False) or any(getattr(tx, flag, False) for flag in ('refund', 'failed', 'pending')):
            continue
        peer = getattr(tx.peer, 'peer', None)
        if not isinstance(peer, types.PeerChannel):
            continue
        chat = chats.get(utils.get_peer_id(peer))
        username = getattr(chat, 'username', None)
        mid = getattr(tx, 'msg_id', None)
        link = message_link(utils.get_peer_id(peer), mid, username) if mid else None
        amount = tx.amount
        value = abs(Decimal(amount.amount) + Decimal(amount.nanos) / Decimal(10**9))
        input_peer = None
        if chat is not None:
            try:
                input_peer = utils.get_input_peer(chat)
            except (TypeError, ValueError):
                pass
        yield StarReaction(tx.date, getattr(chat, 'title', None) or str(utils.get_peer_id(peer)),
                           value, input_peer, mid, link)


async def fetch_paid_reactions(client, progress=None):
    offset = ''
    seen = set()
    rows = []
    checked = 0
    while True:
        status = await client(functions.payments.GetStarsTransactionsRequest(
            peer=types.InputPeerSelf(), offset=offset, limit=100, outbound=True))
        rows.extend(reaction_rows(status))
        if progress:
            checked += len(status.history or [])
            progress(checked)
        next_offset = getattr(status, 'next_offset', None)
        if not next_offset:
            return rows
        if next_offset in seen:
            raise ValueError('repeated_stars_page')
        seen.add(next_offset)
        offset = next_offset


async def hide_sender(client, row, account_id):
    if not row.peer or not row.message_id:
        raise ValueError('missing_message')
    me = await client.get_me()
    if not me or me.id != account_id:
        raise ValueError('account_changed')
    return await client(functions.messages.TogglePaidReactionPrivacyRequest(
        peer=row.peer, msg_id=row.message_id, private=types.PaidReactionPrivacyAnonymous()))
