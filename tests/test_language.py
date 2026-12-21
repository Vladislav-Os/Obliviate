from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
import main, i18n
from types import SimpleNamespace

class LanguageTest(unittest.TestCase):
    def tearDown(self):
        i18n.language = 'en'

    def test_switch_login_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(main, 'DATA', Path(tmp)), patch.object(main, 'api_id', 0):
            app = main.App()
            try:
                self.assertEqual(app.more['text'], 'More')
                app.signin.inputs[0].insert(0, '42')
                app.signin.language_button.invoke()
                self.assertEqual(app.signin.inputs[0].get(), '42')
                self.assertEqual(app.more['text'], 'Ещё')
                self.assertEqual(app.menu.entrycget(7, 'label'), 'English')
                i18n.language = 'en'
                i18n.load(Path(tmp))
                self.assertEqual(i18n.language, 'ru')
                app.switch_language()
                self.assertEqual(app.tree.heading('skip')['text'], 'Group search')
            finally:
                app.window.update_idletasks()
                for timer in app.window.tk.call('after', 'info'):
                    app.window.after_cancel(timer)
                app.window.destroy()

    def test_switch_while_searching(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(main, 'DATA', Path(tmp)), patch.object(main, 'api_id', 1), patch.object(main,'api_hash','test'), patch.object(main.App,'run'):
            app = main.App()
            try:
                app.account = SimpleNamespace(id=7)
                app.state = main.ScanState(Path(tmp)/'test.json', 7)
                app.busy = app.scanning = True
                app.message_filter = (None, None, 'Фото')
                app.switch_language()
                self.assertEqual(app.buttons[2]['text'], 'Пауза')
                self.assertEqual(app.takeout_title['text'], 'Требуется подтверждение Telegram')
                self.assertIn('Откройте', app.takeout_body['text'])
                self.assertEqual(app.takeout_button['text'], 'Подтвердил в Telegram')
                app.switch_language()
                self.assertEqual(app.filter_button['text'], 'Photo')
                self.assertEqual(app.takeout_title['text'], 'Telegram approval required')
                self.assertEqual(app.message_filter[2], 'Фото')
                self.assertFalse(app.pause_event.is_set())
            finally:
                app.window.update_idletasks()
                for timer in app.window.tk.call('after', 'info'):
                    app.window.after_cancel(timer)
                app.window.destroy()
