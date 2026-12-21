import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import main


class LoginTest(unittest.TestCase):
    def test_first_run(self):
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                main, DATA=Path(folder), api_id=0, api_hash=''), patch.object(main.App, 'run') as run:
            with patch.object(main.App, 'progress'):
                app = main.App()
            self.addCleanup(app.worker.shutdown)
            self.addCleanup(app.window.destroy)
            app.window.geometry('%dx%d' % app.window.minsize())
            form = app.signin
            self.assertEqual(form.stage, 'api')
            for page in ('site', 'apps', 'form', 'api'):
                form.show(page)
                app.window.update()
                self.assertLessEqual(form.card.winfo_height(), form.winfo_height(), page)
                self.assertLessEqual(form.card.winfo_width(), form.winfo_width(), page)
            form.submit()
            app.window.update()
            self.assertLessEqual(form.card.winfo_height(), form.winfo_height())
            self.assertEqual(form.stage, 'api')
            form.inputs[0].insert(0, '123')
            form.inputs[1].insert(0, 'a'*32)
            import sqlite3
            source = Path(folder)/'fake.session'
            db = sqlite3.connect(source)
            db.execute('CREATE TABLE sessions(auth_key BLOB)')
            db.execute('INSERT INTO sessions VALUES(zeroblob(256))')
            db.commit()
            db.close()
            original = source.read_bytes()
            with patch('tkinter.filedialog.askopenfilename', return_value=str(source)):
                form.change_source()
            self.assertEqual(form.source, source.resolve())
            form.instructions()
            form.show('api')
            with patch.object(app, 'connect_session') as connect:
                form.submit()
                connect.assert_called_once_with(source.resolve())
            self.assertEqual(original, source.read_bytes())
            form.change_source()
            form.submit()
            self.assertEqual(form.stage, 'phone')
            form.inputs[0].insert('end', '1 234 567 890')
            form.submit()
            run.assert_called_once()
            self.assertEqual(form.phone, '+1234567890')
            app.auth_result(dict(ok=True, stage='code_sent', delivery='sms'))
            app.auth_result(dict(ok=False, error='code_invalid'))
            self.assertEqual(form.stage, 'code')
            app.auth_result(dict(ok=True, stage='password_needed'))
            self.assertEqual(form.inputs[0].cget('show'), '*')
            app.auth_result(dict(ok=False, error='no_active_flow'))
            self.assertEqual(form.stage, 'phone')
            self.assertEqual(form.inputs[0].get(), form.phone)

    def test_session_import_isolated(self):
        import sqlite3
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as folder, patch.object(main, 'DATA', Path(folder)):
            source = Path(folder)/'source.session'
            from telethon.sessions import SQLiteSession
            from telethon.crypto import AuthKey
            import vault
            db = SQLiteSession(str(source))
            db.auth_key = AuthKey(data=b'a'*256)
            db.close()
            target = Path(folder)/'cleaner.session.vault'
            target.write_bytes(b'previous')
            original = source.read_bytes()
            app = Mock()
            app.run.side_effect = lambda work, done: done(work())
            app.check.side_effect = [object(), None, None, None, 'authorized']
            for _ in range(2):
                main.App.connect_session(app, source)
                self.assertEqual(target.read_bytes(), b'previous')
                app.checked.assert_not_called()
            main.App.connect_session(app, source)
            app.checked.assert_called_once_with('authorized')
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(vault.ProtectedSession(target).auth_key.key, b'a'*256)
            self.assertEqual(set(Path(folder).iterdir()), {source, target})

class ClipboardTest(unittest.TestCase):
    def test_copy_paste_with_mask_and_layouts(self):
        from types import SimpleNamespace
        from signin import bind_api_clipboard, ttk, tk
        window = tk.Tk()
        self.addCleanup(window.destroy)
        for mask in ('', '*'):
            entry = ttk.Entry(window, show=mask)
            entry.pack()
            window.update()
            handle = bind_api_clipboard(entry)
            entry.insert(0, '123456')
            with patch.object(entry, 'clipboard_clear'), patch.object(entry, 'clipboard_append') as copy, \
                    patch.object(entry, 'clipboard_get', return_value=' 789\n'):
                for c, v in [('c','v'), ('Cyrillic_es','Cyrillic_em')]:
                    entry.selection_range(1,4)
                    handle(SimpleNamespace(keycode=67, keysym=c))
                    copy.assert_called_with('234')
                    handle(SimpleNamespace(keycode=86, keysym=v))
                    self.assertEqual(entry.get(), '178956')
                    handle(SimpleNamespace(keycode=65))
                    entry.clipboard_get.return_value='123456'
                    entry.event_generate('<<Paste>>')
                    self.assertEqual(entry.get(), '123456')
                    entry.clipboard_get.return_value=' 789\n'
                entry.selection_range(0, 'end')
                entry.event_generate('<<Copy>>')
                copy.assert_called_with('123456')
                self.assertEqual(entry.cget('show'), mask)
