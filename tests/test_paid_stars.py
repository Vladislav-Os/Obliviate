import asyncio
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from telethon import types, functions

from paid_stars import reaction_rows, fetch_paid_reactions, hide_sender


def status(next_offset=None):
    date = datetime.now(timezone.utc)
    channel = types.Channel(id=123, title='Demo', photo=types.ChatPhotoEmpty(),
                            date=date, access_hash=456, username='demo_channel', broadcast=True)
    peer = types.StarsTransactionPeer(types.PeerChannel(123))
    def tx(**kwargs):
        return types.StarsTransaction(id='1', amount=types.StarsAmount(5, 0),
                                      date=date, peer=peer, **kwargs)
    return types.payments.StarsStatus(balance=types.StarsAmount(0, 0), chats=[channel], users=[],
        history=[tx(reaction=True, msg_id=17), tx(reaction=True, refund=True),
                 tx(gift=True), tx(reaction=True)], next_offset=next_offset)


class PaidStarsTest(unittest.TestCase):
    def test_integrated_panel_returns_to_messages(self):
        import main
        with patch.object(main, 'api_id', 1), patch.object(main, 'api_hash', 'test'), \
             patch.object(main.App, 'run'):
            app = main.App()
            try:
                app.account = SimpleNamespace(id=7)
                app.window.geometry('520x380')
                app.window.update()
                app.show_stars()
                app.window.update()
                self.assertIsNotNone(app.stars_view)
                self.assertIs(app.stars_view.winfo_toplevel(), app.window)
                app.close_stars()
                app.window.update()
                self.assertIsNone(app.stars_view)
                self.assertTrue(app.tree.winfo_ismapped())
            finally:
                for timer in app.window.tk.call('after', 'info'):
                    app.window.after_cancel(timer)
                app.window.destroy()

    def test_filter_and_link(self):
        rows = list(reaction_rows(status()))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].amount, Decimal(5))
        self.assertEqual(rows[0].link, 'https://t.me/demo_channel/17')
        self.assertIsNone(rows[1].link)

    def test_pagination_and_loop_guard(self):
        class Client:
            def __init__(self, pages):
                self.pages = iter(pages)
                self.offsets = []
            async def __call__(self, request):
                self.offsets.append(request.offset)
                self.assert_outbound = request.outbound
                return next(self.pages)
        client = Client([status('next'), status()])
        self.assertEqual(len(asyncio.run(fetch_paid_reactions(client))), 4)
        self.assertEqual(client.offsets, ['', 'next'])
        self.assertTrue(client.assert_outbound)
        with self.assertRaises(ValueError):
            asyncio.run(fetch_paid_reactions(Client([status('next'), status('next')])))

    def test_hide_requires_matching_account(self):
        class Client:
            def __init__(self):
                self.requests = []
            async def get_me(self):
                return SimpleNamespace(id=7)
            async def __call__(self, request):
                self.requests.append(request)
                return True
        client = Client()
        row = list(reaction_rows(status()))[0]
        with self.assertRaises(ValueError):
            asyncio.run(hide_sender(client, row, 8))
        self.assertFalse(client.requests)
        self.assertTrue(asyncio.run(hide_sender(client, row, 7)))
        self.assertIsInstance(client.requests[0], functions.messages.TogglePaidReactionPrivacyRequest)
        self.assertIsInstance(client.requests[0].private, types.PaidReactionPrivacyAnonymous)
