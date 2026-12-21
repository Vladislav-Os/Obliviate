import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import main
from search import ScanState


class CompactUITest(unittest.TestCase):
    def test_filter_and_preview_at_small_size(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(main, 'api_id', 1), patch.object(main, 'api_hash', 'test'), \
             patch.object(main.App, 'run'):
            app = main.App()
            try:
                app.theme_file = Path(directory) / 'theme.txt'
                app.window.geometry('520x380')
                app.account = SimpleNamespace(id=7, first_name='Тест')
                app.state = ScanState(Path(directory) / 'state.json', 7)
                now = datetime.now(timezone.utc).isoformat()
                app.state.data['rows'] = {'-10': {'name': 'Группа', 'messages': {
                    '1': [now, 'текст'], '2': [now, '[медиа]']}, 'kinds': {'1': 'Текст', '2': 'Фото'}}}
                app.update_rows(app.state.rows())
                app.tree.selection_set('-10')
                app.window.update()
                app.message_filter = (None, None, 'Фото')
                app.apply_filter()
                self.assertEqual(len(app.visible_rows['-10'][1]), 1)
                app.window.update()
                self.assertIn(main.tr('Фото'), app.details.get('1.0', 'end'))
                app.toggle_message('-10', 2)
                for dark in (True, False):
                    app.dark.set(dark)
                    app.switch_theme()
                    app.window.update()
                    self.assertEqual(app.selection_snapshot(), {'-10': [2]})
                    self.assertGreater(app.details.winfo_height(), 40)
                    self.assertEqual(tuple(app.tree['displaycolumns']), ('count', 'skip'))
                    self.assertEqual(app.theme_file.read_text(), 'dark' if dark else 'light')
                app.message_filter = (None, None, None)
                stamp = datetime.now(timezone.utc)
                messages = [(i, stamp, 'Комментарий ' + str(i) + ' текст' * 20) for i in range(10, 160)]
                app.update_rows({'-10': ('Группа', messages)})
                app.window.update()
                for _ in range(15):
                    app.details.event_generate('<MouseWheel>', delta=-120)
                app.window.update()
                def top():
                    index = app.details.index('@0,0')
                    return app.details.get(index, index + ' + 100 chars'), app.details.dlineinfo(index)[1]
                before = top()
                self.assertGreater(app.details.yview()[0], 0)
                with patch.object(app.details, 'delete', wraps=app.details.delete) as delete:
                    app.update_rows({'-10': ('Группа', messages), '-20': ('Другой', messages[:1])})
                    app.window.update()
                    delete.assert_not_called()
                self.assertEqual(top(), before)
                app.update_rows({'-10': ('Группа', [(200, stamp, 'Новое')] + messages)})
                app.window.update()
                self.assertEqual(top(), before)
                app.show_more('-10')
                app.window.update()
                self.assertEqual(top(), before)
                app.toggle_message('-10', 15)
                app.toggle_message('-10', 16)
                app.update_rows({'-10': ('Группа', messages), '-20': ('Другой', [(7, stamp, 'Второй чат')])})
                app.window.update()
                self.assertEqual(app.selection_snapshot(), {'-10': [15, 16]})
                for key in ('-20', '-10', '-20'):
                    app.tree.see(key)
                    app.window.update()
                    x, y, w, h = app.tree.bbox(key)
                    self.assertEqual(app.tree.identify_row(y+h//2), key)
                    for event in ('<ButtonPress-1>', '<ButtonRelease-1>'):
                        app.tree.event_generate(event, x=x+40, y=y+h//2)
                    app.window.update()
                    self.assertEqual(app.tree.selection(), (key,))
                    self.assertEqual(app.details.yview()[0], 0)
                    self.assertEqual(app.selection_snapshot(), {})
                    self.assertEqual('Второй чат' in app.details.get('1.0', 'end'), key == '-20')
                x, y, w, h = app.tree.bbox('-20', 'skip')
                for expected in (True, False):
                    button = app.skip_buttons['-20']
                    self.assertTrue(button.winfo_ismapped())
                    button.invoke()
                    app.window.update()
                    self.assertEqual('-20' in app.state.data['excluded'], expected)
                    self.assertIn('Второй чат', app.details.get('1.0', 'end'))
                app.update_rows({str(-k): ('Чат', messages[:1]) for k in range(20, 70)})
                app.window.update()
                app.tree.yview_moveto(0)
                app.window.update()
                app.skip_buttons['-20'].event_generate('<MouseWheel>', delta=-120)
                app.window.update()
                self.assertGreater(app.tree.yview()[0], 0)
                app.tree.yview_moveto(1)
                app.window.update()
                self.assertNotIn('-20', app.skip_buttons)
                self.assertIn('-69', app.skip_buttons)
                for key, button in app.skip_buttons.items():
                    self.assertEqual(app.tree.identify_row(button.winfo_y()+5), key)
                app.show_details()
                app.window.update()
                self.assertTrue(app.inspector.winfo_exists())
            finally:
                app.window.destroy()
                app.worker.shutdown(wait=False)

class DeleteResumeTest(unittest.TestCase):
    def test_resume_after_delete(self):
        from unittest.mock import Mock
        for resume, counts in [(True, {'deleted': 2}), (True, None), (False, {'deleted': 1})]:
            app = Mock()
            app.pending_edit = app.pending_delete = None
            app.scanning = app.closing = False
            app.state.data = {'stage': 'groups'}
            app.run.side_effect = lambda work, complete: complete(counts)
            with patch.object(main.messagebox, 'showinfo') as dialog:
                main.App.delete(app, {'-10': [1, 2]}, confirmed=True, resume=resume)
                dialog.assert_not_called()
            self.assertEqual(app.scan.call_count, int(resume))
