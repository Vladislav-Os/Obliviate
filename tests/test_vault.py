import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch, AsyncMock

import win32security as sec
import win32api
import win32con
from telethon.sessions import SQLiteSession
from telethon.crypto import AuthKey
import main
import vault
from search import ScanState


class ProfileTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_migrate_resume_and_cleanup(self):
        base = self.root
        old = base/'cleaner.session'
        db = SQLiteSession(str(old))
        db.set_dc(2, '127.0.0.1', 443)
        db.auth_key = AuthKey(data=b'x'*256)
        db.takeout_id = 556
        db._conn.execute("INSERT INTO entities VALUES(-100,42,NULL,NULL,'dummy',0)")
        db.close()
        data = ScanState(base/'unused', 77).data
        data.update(stage='groups', group_cursor={'-100': 55}, manual_pause=True,
                    excluded={'-90': 'example'}, rows={'-100': {'name':'dummy','messages':
                    {'55':['2020-01-01T00:00:00','private example']}}})
        (base/'scan-77.json').write_text(json.dumps(data))
        (base/'.env').write_text('TG_API_ID=42\nTG_API_HASH=example')
        (base/'scan-77-z04a.tmp').write_bytes(b'private example')
        (base/'scan-77.tmp').write_bytes(b'private example')
        (base/'other.tmp').write_text('leave')
        with patch.multiple(main, DATA=base, api_hash='', api_id=0):
            h = main.initialize()
            self.addCleanup(h.Close)
            self.assertEqual((main.api_id, main.api_hash), (42, 'example'))
            with self.assertRaises(Exception):
                vault.open_profile(base)
            self.assertFalse(old.exists())
            self.assertFalse((base/'.env').exists())
            self.assertFalse((base/'scan-77.json').exists())
            saved = base/'cleaner.session.vault'
            loaded = vault.ProtectedSession(saved)
            self.assertEqual(loaded.cached_ids(), [-100])
            self.assertEqual(loaded.takeout_id, 556)
            self.assertEqual(loaded.auth_key.key, b'x'*256)
            loaded.takeout_id = 778
            loaded.close()
            self.assertEqual(vault.ProtectedSession(saved).takeout_id, 778)
            scan = vault.scan_path(base, 77)
            state = ScanState(scan, 77)
            self.assertEqual(state.data, data)
            state.save()
            self.assertEqual(ScanState(scan, 77).data['group_cursor'], {'-100':55})
            self.assertEqual(len(list(base.glob('*.vault'))), 3)
            token = sec.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
            user = sec.GetTokenInformation(token, sec.TokenUser)[0]
            expected = {str(user), str(sec.CreateWellKnownSid(sec.WinLocalSystemSid, None))}
            for f in [base, *base.glob('*.vault')]:
                acl = sec.GetFileSecurity(str(f), sec.DACL_SECURITY_INFORMATION).GetSecurityDescriptorDacl()
                self.assertEqual({str(acl.GetAce(i)[2]) for i in range(acl.GetAceCount())}, expected)
                if f != base:
                    raw = f.read_bytes()
                    self.assertTrue(raw.startswith(vault.MAGIC))
                    self.assertNotIn(b'example', raw)
                    self.assertNotIn(b'x'*256, raw)
            vault.cleanup(base, forget=True)
            self.assertEqual({f.name for f in base.iterdir()}, {'other.tmp','app.log'})

    def test_failed_migration_preserves_original(self):
        p = self.root/'.env'
        p.write_bytes(b'original')
        with patch.object(vault, 'read', return_value=b'wrong'), self.assertRaises(ValueError):
            vault.open_profile(self.root)
        self.assertEqual(p.read_bytes(), b'original')
        self.assertFalse(list(self.root.glob('*.tmp')))

    def test_active_legacy_profile_is_untouched(self):
        p = self.root/'.env'
        p.write_bytes(b'original')
        with (self.root/'app.log').open('a'), self.assertRaises(Exception):
            vault.open_profile(self.root)
        self.assertEqual(p.read_bytes(), b'original')

    def test_logout_checks_server_before_cleanup(self):
        for ok in (False, True):
            app = Mock()
            app.account.id = 77
            client = AsyncMock()
            client.get_me.return_value = SimpleNamespace(id=77)
            client.log_out.return_value = ok
            async def execute(action):
                return await action(client)
            app.with_client = execute
            app.run.side_effect = lambda work, done: done(work())
            with patch.object(main.messagebox,'showwarning'), patch.object(vault,'cleanup') as cleanup:
                main.App.finish_logout(app)
                self.assertEqual(cleanup.called, ok)
                self.assertEqual(app.window.destroy.called, ok)
