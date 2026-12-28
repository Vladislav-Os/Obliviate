import reaction_search
import i18n
from i18n import tr
from brand import UI_FONT, SYMBOL_FONT
from pathlib import Path
import asyncio
import hashlib
import os
import queue
import threading
import sys
import time
import webbrowser
from collections import deque
import sqlite3
import vault
import io
import re
from contextlib import closing
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from concurrent.futures import ThreadPoolExecutor
from dotenv import dotenv_values
from telethon import TelegramClient, errors, types
from signin import SignIn
from ui_tg_auth import TgAuthManager
from search import search_own_messages, ScanState, message_link
from message_tools import KINDS, legacy_kind, matches_filter, parse_chat_reference, fetch_photo, message_kind
from deletion import delete_selected, retry_snapshot, report_counts
from left_groups import format_wait
from date_entry import DateEntry, parse_date, default_period
from stars_dialog import StarsPanel

DATA = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Obliviate'
if sys.platform == 'darwin':
    DATA = Path.home() / 'Library' / 'Application Support' / 'Obliviate'
elif getattr(sys, 'frozen', False):
    # Keep credentials outside the distributable and separate portable folders.
    folder = os.path.normcase(str(Path(sys.executable).resolve().parent))
    DATA = DATA / 'profiles' / hashlib.sha256(folder.encode('utf-8')).hexdigest()
SESSION = 'cleaner'
api_id, api_hash = 0, ''
auth = TgAuthManager(DATA)


def initialize():
    global api_id, api_hash
    handle = vault.open_profile(DATA)
    path = DATA / '.env.vault'
    if path.exists():
        raw = vault.read(path, b'api').decode('utf-8-sig')
        config = dotenv_values(stream=io.StringIO(raw), interpolate=False)
        api_id = int(next((config[k] for k in ('TELEGRAM_API_ID','API_ID','TG_API_ID') if config.get(k)), '0'))
        api_hash = next((config[k] for k in ('TELEGRAM_API_HASH','API_HASH','TG_API_HASH') if config.get(k)), '')
    return handle


class EditDialog(simpledialog.Dialog):
    def __init__(self, parent, body):
        self.original = body
        super().__init__(parent, title=tr('Редактировать сообщение'))

    def body(self, frame):
        self.editor = tk.Text(frame, width=45, height=5, wrap='word', font=(UI_FONT, 10))
        self.editor.pack(fill='both', expand=True, padx=8, pady=8)
        self.editor.insert('1.0', self.original)
        return self.editor

    def buttonbox(self):
        controls = ttk.Frame(self)
        ttk.Button(controls, text=tr('Сохранить'), command=self.ok).pack(side='left', padx=5)
        ttk.Button(controls, text=tr('Отмена'), command=self.cancel).pack(side='left', padx=5)
        controls.pack(pady=(0, 8))
        self.bind('<Escape>', self.cancel)

    def apply(self):
        self.result = self.editor.get('1.0', 'end-1c')


class FilterDialog(simpledialog.Dialog):
    def __init__(self, parent, current):
        self.current = current
        super().__init__(parent, title=tr('Фильтр сообщений'))

    def body(self, frame):
        start, end, kind = self.current
        if start is None and end is None:
            start, end = default_period()
        self.kind = tk.StringVar(value=tr(kind) or tr('Все типы'))
        self.start = DateEntry(frame, start)
        self.end = DateEntry(frame, end)
        for row, (label, entry) in enumerate(((tr('С даты'), self.start), (tr('По дату'), self.end))):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', padx=6, pady=4)
            entry.grid(row=row, column=1, padx=6)
        ttk.Label(frame, text=tr('Тип')).grid(row=2, column=0, sticky='w', padx=6)
        ttk.Combobox(frame, textvariable=self.kind, values=(tr('Все типы'), *map(tr, KINDS)), state='readonly', width=16).grid(row=2, column=1, padx=6)

    def buttonbox(self):
        bar = ttk.Frame(self)
        bar.pack(pady=6)
        ttk.Button(bar, text=tr('За всё время'), command=self.clear_dates).pack(side='left', padx=3)
        ttk.Button(bar, text=tr('Применить'), command=self.ok).pack(side='left', padx=3)
        ttk.Button(bar, text=tr('Отмена'), command=self.cancel).pack(side='left', padx=3)
        self.bind('<Return>', self.ok)
        self.bind('<Escape>', self.cancel)

    def clear_dates(self):
        from date_entry import MASK
        for field in (self.start, self.end):
            field.value.set(MASK)
            field.icursor(0)

    def validate(self):
        try:
            start = parse_date(self.start.get())
            end = parse_date(self.end.get())
            if start and end and start > end: raise ValueError()
            self.value = (start, end, None if self.kind.get() == tr('Все типы') else next(k for k in KINDS if tr(k) == self.kind.get()))
            return True
        except ValueError:
            messagebox.showwarning(tr('Фильтр'), tr('Проверьте даты в формате ДД.ММ.ГГГГ и порядок периода.'), parent=self)
            return False

    def apply(self):
        self.result = self.value


class MeasuredClient(TelegramClient):
    metrics_state = None

    async def __call__(self, request, *args, **kwargs):
        state = self.metrics_state
        if state is None:
            return await super().__call__(request, *args, **kwargs)
        stage = state.data['stage']
        started = time.monotonic()
        try:
            return await super().__call__(request, *args, **kwargs)
        finally:
            stats = state.data.setdefault('metrics', {}).setdefault('api', {})
            calls = stats.setdefault(stage, [0, 0])
            calls[0] += len(request) if isinstance(request, (tuple, list)) else 1
            calls[1] += round((time.monotonic()-started)*1000)


from appearance import Appearance, stage_info
from brand import enable_dpi


class App(Appearance):
    def __init__(self):
        i18n.load(DATA)
        enable_dpi()
        self.window = tk.Tk()
        self.scale = max(1, round(self.window.winfo_fpixels("1i") / 96, 2))
        if sys.platform == 'darwin':
            self.window.createcommand('tk::mac::Quit', self.close)
            self.window.bind('<Command-f>', lambda _: self.filter_entry.focus_set())
        self.window.title(tr('Obliviate — мои сообщения'))
        self.window.geometry(f'{round(740*self.scale)}x{round(480*self.scale)}')
        self.window.minsize(round(520*self.scale), round(380*self.scale))
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.pause_event = threading.Event()
        self.reacting = self.reaction_mode = False
        self.current_peer = None
        self.scanning = False
        self.waiting_for_left = False
        self.closing = False
        self.logout_pending = False
        self.state = None
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.rows = {}
        self.visible_rows = {}
        self.selected_messages = set()
        self.preview_limits = {}
        self.preview_snapshot = None
        self.preview_starts = {}
        self.preview_context = None
        self.account = None
        self.busy = False
        self.events = queue.Queue()
        self.pending_delete = None
        self.pending_edit = None
        self.pending_photo = None
        self.stars_view = None
        self.message_filter = (None, None, None)
        self.delete_notice_until = 0
        self.manual_pause_requested = False
        self.activity = deque(maxlen=5)
        self.last_activity = time.monotonic()
        self.window.after(100, self.progress)
        top = ttk.Frame(self.window, padding=(10, 8, 10, 4))
        top.pack(fill='x')
        self.status = tk.StringVar(value=tr('Проверка авторизации…'))
        header = ttk.Frame(top)
        header.pack(fill='x')
        self.brand = ttk.Label(header, text=' Obliviate', font=('Georgia', 15, 'bold', 'italic'))
        self.brand.grid(row=0, column=0, sticky='w', padx=(0, 13))
        controls = ttk.Frame(header)
        self.action_controls = controls
        controls.grid(row=0, column=1, sticky='w')
        self.buttons = []
        for title, command in [(tr('Войти'), self.login), (tr('Импорт сессии'), self.import_session), (tr('Найти сообщения'), self.toggle_scan), (tr('Удалить выбранные'), self.delete)]:
            button = ttk.Button(controls, text=title, command=command)
            button.pack(side='left', padx=2)
            self.buttons.append(button)
        self.buttons[2].state(['disabled'])
        self.buttons[3].state(['disabled'])
        self.more = ttk.Menubutton(header, text=tr('Ещё'))
        self.menu = tk.Menu(self.more, tearoff=False)
        self.more.configure(menu=self.menu)
        for label, command in [(tr('Фильтр сообщений…'), self.set_filter), (tr('Добавить чат…'), self.add_group),
                               (tr('Результаты удаления…'), self.retry_deletions)]:
            self.menu.add_command(label=label, command=command)
        self.more.grid(row=0, column=2, sticky='w', padx=2)
        search_row = ttk.Frame(top)
        search_row.pack(fill='x', pady=(4, 0))
        self.comments = ttk.Button(search_row, text=tr('Комментарии'), command=lambda: self.change_view(False))
        self.reactions_button = ttk.Button(search_row, text=tr('Мои реакции'), command=lambda: self.change_view(True))
        self.stars_button = ttk.Button(search_row, text=tr('Звёзды'), command=self.show_stars)
        for button in (self.comments, self.reactions_button, self.stars_button):
            button.pack(side='left', padx=(0, 4))
            button.state(['disabled'])
        self.marked_reactions = set()
        self.remove_marked = ttk.Button(controls, style='Delete.TButton', command=self.remove_reactions)
        self.choose_button = ttk.Button(controls, text=tr('Выбрать чат'), command=self.choose_chat)
        self.skip_now = ttk.Button(controls, text=tr('Пропустить'), command=self.skip_current)
        self.search_label = ttk.Label(search_row, text=tr('Поиск'))
        self.search_label.pack(side='left', padx=(0, 6))
        self.filter_text = tk.StringVar()
        self.filter_entry = ttk.Entry(search_row, textvariable=self.filter_text)
        self.filter_button = ttk.Button(search_row, text=tr('Фильтры'), command=self.set_filter)
        self.filter_button.pack(side='right', padx=(5,0))
        self.reset_filter = ttk.Button(search_row, text=tr('Сбросить'), command=self.reset_filters)
        self.filter_entry.pack(side='left', fill='x', expand=True)
        self.filter_entry.bind('<Escape>', lambda _: self.filter_text.set(''))
        self.window.bind('<Control-f>', lambda _: self.filter_entry.focus_set())
        self.summary = ttk.Label(top, text=tr('Найдено: 0 сообщений'), font=(UI_FONT, 10, 'bold'))
        self.summary.pack(anchor='w', pady=(2, 0))
        self.summary.bind('<Button-1>', lambda _: self.show_details())
        self.activity_bar = ttk.Progressbar(top, mode='indeterminate', length=150)
        self.activity_bar.pack(fill='x', pady=(2, 0))
        self.activity_text = tk.StringVar(value=tr('Проверка авторизации…'))
        activity_label = ttk.Label(top, textvariable=self.activity_text, wraplength=680)
        activity_label.pack(anchor='w', fill='x')
        activity_label.configure(cursor='hand2')
        activity_label.bind('<Button-1>', lambda _: self.show_details())
        activity_label.bind('<Configure>', lambda event: activity_label.configure(wraplength=max(100, event.width)))
        self.takeout_notice = ttk.Frame(top, style='Notice.TFrame', padding=(12, 8))
        self.takeout_notice.columnconfigure(0, weight=1)
        self.takeout_title = ttk.Label(self.takeout_notice, style='NoticeTitle.TLabel',
                                       text=tr('Требуется подтверждение Telegram'))
        self.takeout_title.grid(row=0, column=0, sticky='w')
        self.takeout_body = ttk.Label(self.takeout_notice, style='Notice.TLabel', justify='left',
                                      text=tr('Откройте официальный Telegram на телефоне, нажмите Allow, затем подтвердите здесь.'))
        self.takeout_body.grid(row=1, column=0, sticky='ew', pady=(3, 5))
        self.takeout_notice.bind('<Configure>', lambda event: self.takeout_body.configure(wraplength=max(180, event.width-30)))
        self.takeout_button = ttk.Button(self.takeout_notice, style='Primary.TButton',
                                         text=tr('Подтвердил в Telegram'), command=self.retry_takeout)
        self.takeout_button.grid(row=2, column=0, sticky='w')
        self.menu.add_command(label=tr('Ход поиска…'), command=self.show_details)
        content = ttk.Frame(self.window, padding=(10, 2, 10, 8))
        self.content = content
        content.pack(fill='both', expand=True)
        content.columnconfigure(0, weight=1)
        self.split_file = DATA / 'split.txt'
        try:
            self.split = max(.05, min(.95, float(self.split_file.read_text())))
        except (OSError, ValueError):
            self.split = .52
        self.divider = tk.Canvas(content, height=round(11*self.scale), width=1,
                                 highlightthickness=0, cursor='sb_v_double_arrow')
        self.divider.grid(row=1, column=0, sticky='ew')
        self.divider.bind('<Configure>', self.draw_divider)
        self.divider.bind('<B1-Motion>', self.drag_divider)
        self.divider.bind('<ButtonRelease-1>', self.save_split)
        self.divider.bind('<Double-Button-1>', self.reset_split)
        content.bind('<Configure>', self.layout_split)
        table_panel = ttk.Frame(content)
        table_panel.grid(row=0, column=0, sticky='nsew')
        table_panel.columnconfigure(0, weight=1)
        table_panel.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table_panel, columns=('kind', 'count', 'first', 'last', 'skip'), selectmode='browse', show='tree headings', height=4)
        self.tree.heading('#0', text=tr('Чат / группа'))
        for key, title, width in [('kind',tr('Тип'),70),('count',tr('Сообщений'),85),('first',tr('Первое'),95),('last',tr('Последнее'),95)]:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=round(width*self.scale), minwidth=45)
        self.tree.column('#0', width=round(190*self.scale), minwidth=100)
        self.tree.column('count', width=round(105*self.scale), anchor='center', stretch=False)
        self.tree.heading('skip', text=tr('Поиск в группе'))
        self.tree.column('skip', width=round(135*self.scale), anchor='center', stretch=False)
        self.tree.grid(row=0, column=0, sticky='nsew')
        table_scroll = ttk.Scrollbar(table_panel, orient='vertical', command=self.tree.yview)
        table_scroll.grid(row=0, column=1, sticky='ns')
        self.skip_buttons = {}
        self.skip_layout_pending = False

        def scrolled(first, last):
            table_scroll.set(first, last)
            self.schedule_skip_layout()

        self.tree.configure(yscrollcommand=scrolled)
        self.tree.bind('<ButtonRelease-1>', self.schedule_skip_layout, add='+')
        self.tree.bind('<B1-Motion>', self.schedule_skip_layout, add='+')
        self.tree.bind('<<TreeviewSelect>>', self.preview)
        self.tree.bind('<Button-1>', self.select_chat)
        preview_panel = ttk.Frame(content)
        preview_panel.grid(row=2, column=0, sticky='nsew')
        preview_panel.columnconfigure(0, weight=1)
        preview_panel.rowconfigure(1, weight=1)
        self.preview_label = ttk.Label(preview_panel, text=tr('Ваши сообщения · отметьте нужные для удаления'), font=(UI_FONT, 9, 'bold'))
        self.preview_label.grid(row=0, column=0, sticky='w')
        self.details = tk.Text(preview_panel, height=2, wrap='word', state='disabled', font=(UI_FONT, 9))
        self.details.grid(row=1, column=0, sticky='nsew')
        preview_scroll = ttk.Scrollbar(preview_panel, orient='vertical', command=self.details.yview)
        preview_scroll.grid(row=1, column=1, sticky='ns')
        self.details.configure(yscrollcommand=preview_scroll.set)
        ttk.Label(self.window, textvariable=self.status, padding=(10, 2, 10, 4)).pack(side='bottom', fill='x', before=content)
        self.setup_style(DATA)
        self.message_top = [self.summary, self.activity_bar, activity_label]
        self.menu.add_separator()
        self.menu.add_command(label=i18n.alternative(), command=self.switch_language)
        self.menu.add_command(label=tr('Выйти'), command=self.logout)
        self.filter_text.trace_add('write', lambda *_: self.apply_filter())
        self.signin = None
        if not api_id or not api_hash:
            self.login('api')
        else:
            self.run(self.check, self.checked)

    def switch_language(self):
        if self.busy and not self.scanning:
            return
        try:
            i18n.switch(DATA)
        except OSError:
            messagebox.showwarning('Obliviate', tr('Не удалось сохранить язык'), parent=self.window)
            return
        self.window.title(tr('Obliviate — мои сообщения'))
        self.more.configure(text=tr('Ещё'))
        self.comments.configure(text=tr('Комментарии'))
        self.choose_button.configure(text=tr('Выбрать чат'))
        self.skip_now.configure(text=tr('Пропустить'))
        self.stars_button.configure(text=tr('Звёзды'))
        self.reactions_button.configure(text=tr('Мои реакции'))
        self.takeout_title.configure(text=tr('Требуется подтверждение Telegram'))
        self.takeout_body.configure(text=tr('Откройте официальный Telegram на телефоне, нажмите Allow, затем подтвердите здесь.'))
        self.takeout_button.configure(text=tr('Подтвердил в Telegram'))
        self.search_label.configure(text=tr('Поиск'))
        self.reset_filter.configure(text=tr('Сбросить'))
        self.preview_label.configure(text=tr('Ваши сообщения · отметьте нужные для удаления'))
        for button, title in zip(self.buttons, ('Войти', 'Импорт сессии', 'Найти сообщения', 'Удалить выбранные')):
            button.configure(text=tr(title))
        for column, title in zip(('#0', 'kind', 'count', 'first', 'last', 'skip'),
                                 ('Чат / группа', 'Тип', 'Сообщений', 'Первое', 'Последнее', 'Поиск в группе')):
            self.tree.heading(column, text=tr(title))
        labels = iter(('Фильтр сообщений…', 'Добавить чат…', 'Результаты удаления…', 'Ход поиска…',
                       'Тёмная тема', i18n.alternative(), 'Выйти'))
        for index in range(self.menu.index('end') + 1):
            if self.menu.type(index) in ('command', 'checkbutton'):
                self.menu.entryconfigure(index, label=tr(next(labels)))
        if self.signin:
            form = self.signin
            if form.stage == 'api':
                form.remember()
            if form.stage == 'phone':
                form.phone = form.inputs[0].get()
            form.show(form.stage)
        self.status.set('')
        self.activity_text.set('')
        self.update_filter_label()
        self.preview_snapshot = None
        self.apply_filter()
        self.refresh_controls()
        if self.reaction_mode:
            self.change_view(True)
            return
        if self.state and not self.scanning:
            if self.state.data['stage'] == 'complete':
                self.show_scan_summary()
            else:
                self.activity_text.set(tr('Поиск на паузе'))

    def update_filter_label(self):
        start, end, kind = self.message_filter
        period = '–'.join(t.strftime('%d.%m.%y') if t else '…' for t in (start, end)) if start or end else ''
        self.filter_button.configure(text=' '.join(filter(None, (tr(kind), period))) or tr('Фильтры'))

    def configure_api(self, number, secret):
        global api_id, api_hash
        vault.write(DATA / '.env.vault', f'TG_API_ID={number}\nTG_API_HASH={secret}\n'.encode(), b'api', verify=True)
        api_id, api_hash = number, secret

    def change_view(self, reactions):
        if self.busy or not self.account:
            return
        if self.stars_view:
            self.close_stars()
        self.marked_reactions.clear()
        self.remove_marked.pack_forget()
        self.reaction_mode = reactions
        self.preview_snapshot = None
        self.reaction_snapshot = None
        self.tree.heading('count', text=tr('Реакции' if reactions else 'Сообщений'))
        self.preview_label.configure(text=tr('Мои реакции' if reactions else 'Ваши сообщения · отметьте нужные для удаления'))
        self.filter_text.set('')
        self.activity_bar.stop()
        self.activity_bar.configure(mode='determinate', maximum=1, value=0)
        if reactions:
            self.buttons[3].pack_forget()
            self.filter_button.pack_forget()
            self.reset_filter.pack_forget()
            self.activity_text.set(tr('Поиск только в группах и каналах'))
            self.status.set('')
        else:
            self.more.grid()
            self.choose_button.pack_forget()
            self.skip_now.pack_forget()
            self.buttons[3].pack(side='left', padx=2)
            self.filter_button.pack(side='right', before=self.filter_entry, padx=(5,0))
            if any(self.message_filter):
                self.reset_filter.pack(side='right', before=self.filter_entry)
            if self.state.data['stage'] == 'complete':
                self.show_scan_summary()
            else:
                self.activity_text.set(tr('Поиск на паузе'))
                self.status.set('')
        self.apply_filter()
        self.refresh_controls()

    def reaction_controls(self):
        data = self.state.data.get('reaction_scan', {})
        self.more.grid_remove()
        self.sync_removal()
        btn = self.buttons[2]
        resume = bool(data.get('peers')) and not data.get('done')
        btn.configure(text=tr('Пауза' if self.reacting else 'Продолжить поиск' if resume else 'Все чаты'))
        btn.state(['disabled'] if self.busy and (not self.reacting or self.reaction_pause.is_set()) else ['!disabled'])
        if self.reacting:
            self.choose_button.pack_forget()
            self.skip_now.pack(side='left', padx=3)
            self.skip_now.state(['!disabled'] if self.current_peer and self.current_peer[0] not in self.state.data.get('excluded', {}) else ['disabled'])
        else:
            self.skip_now.pack_forget()
            self.choose_button.pack(side='left', padx=3)
            self.choose_button.state(['disabled'] if self.busy else ['!disabled'])

    def skip_current(self):
        if self.current_peer and self.current_peer[0] not in self.state.data.get('excluded', {}):
            self.toggle_exclusion(self.current_peer[0])

    def reaction_task(self, action, done):
        def work():
            try:
                return asyncio.run(self.with_client(action)), None
            except Exception as exc:
                return None, type(exc).__name__
        def finish(result):
            value, error = result
            self.reacting = False
            self.current_peer = None
            if self.closing:
                self.window.destroy()
                return
            self.apply_filter()
            if error:
                self.activity_text.set(tr('Ошибка: {}').format(error))
                self.status.set('')
            else:
                done(value)
        self.run(work, finish)
        self.refresh_controls()

    def choose_chat(self):
        def show(peers):
            self.status.set('')
            selected = self.tree.selection()
            peers = sorted(peers, key=lambda x: (str(x['id']) not in selected, x['title'].casefold()))
            win = tk.Toplevel(self.window)
            win.title(tr('Выбрать чат'))
            win.transient(self.window)
            win.grab_set()
            query = tk.StringVar()
            entry = ttk.Entry(win, textvariable=query)
            entry.pack(fill='x', padx=8, pady=8)
            entry.focus_set()
            tree = ttk.Treeview(win, show='tree', selectmode='browse', height=12)
            tree.column('#0', width=400)
            button = ttk.Button(win, text=tr('Найти реакции'))
            button.pack(side='bottom', pady=8)
            scroll = ttk.Scrollbar(win, command=tree.yview)
            scroll.pack(side='right', fill='y')
            tree.configure(yscrollcommand=scroll.set)
            tree.pack(fill='both', expand=True)
            def populate(*_):
                tree.delete(*tree.get_children())
                for item in peers:
                    if query.get().casefold() in item['title'].casefold():
                        tree.insert('', 'end', iid=str(item['id']), text=item['title'])
                if tree.get_children():
                    tree.selection_set(tree.get_children()[0])
            def start(*_):
                if not tree.selection(): return
                key = tree.selection()[0]
                name = tree.item(key, 'text')
                excluded = self.state.data.get('excluded', {})
                if key in excluded:
                    if not messagebox.askyesno(name, tr('Вернуть в поиск') + '?', parent=win): return
                    del excluded[key]
                win.destroy()
                self.toggle_reactions({'id': int(key), 'title': name})
            query.trace_add('write', populate)
            populate()
            button.configure(command=start)
            win.bind('<Return>', start)
            win.bind('<Escape>', lambda _: win.destroy())
            tree.bind('<Double-1>', start)
        self.status.set(tr('Ищем чаты'))
        self.reaction_task(reaction_search.dialogs, show)

    def toggle_reactions(self, single=None):
        if self.reacting:
            self.reaction_pause.set()
            self.activity_text.set(tr('Сохраняем позицию…'))
            self.refresh_controls()
            return
        if self.busy: return
        data = self.state.data.setdefault('reaction_scan', {'results': []})
        if single:
            job = data.setdefault('targets', {}).setdefault(str(single['id']), {})
            if job.get('done'): job.clear()
            job['peers'] = [single]
        else:
            job = data
            if job.get('done'):
                for key in ('peers','peer_index','cursor','messages_checked','done','errors','unverified_messages'):
                    job.pop(key, None)
        self.filter_text.set('')
        token = self.reaction_pause = threading.Event()
        self.reacting = True
        self.current_peer = None
        self.activity_text.set(tr('Поиск запущен'))
        self.status.set('')
        updates = queue.SimpleQueue()
        async def search(client):
            if (await client.get_me()).id != self.state.account_id: raise ValueError()
            if not job.get('peers'):
                job['peers'] = await reaction_search.dialogs(client)
            await reaction_search.scan(client, self.state, job, self.reaction_pause, updates.put)
        def tick():
            if token is not self.reaction_pause or not self.reacting or token.is_set(): return
            if not updates.empty():
                while not updates.empty():
                    key, name, n, total, count, wait = updates.get()
                self.current_peer = key, name
                self.activity_bar.configure(maximum=total, value=n-1)
                self.activity_text.set(tr('Чат {} из {} · проверено сообщений: {} · {}').format(n,total,count,name))
                self.status.set(tr('Ожидание Telegram: {} сек.').format(wait) if wait else '')
                self.apply_filter()
            self.window.after(400, tick)
        def done(_):
            if job.get('done'):
                self.activity_bar.configure(maximum=1, value=1)
            self.activity_text.set(tr('Поиск завершён' if job.get('done') else 'Поиск на паузе'))
            self.status.set(tr('Сообщений: {} · ошибок: {} · не проверено: {}').format(
                job.get('messages_checked',0), len(job.get('errors',[])), job.get('unverified_messages',0)))
        self.reaction_task(search, done)
        tick()

    def render_reactions(self):
        query = self.filter_text.get().strip().casefold()
        groups = {}
        data = self.state.data.get('reaction_scan', {})
        for row in list(data.get('results', [])):
            if int(row['peer']) >= 0 or row.get('removed'): continue
            if query and query not in ' '.join([row['title'], row['message'], *row['reactions']]).casefold(): continue
            groups.setdefault(row['peer'], (row['title'], []))[1].append(row)
        if self.current_peer:
            key, name = self.current_peer
            groups.setdefault(key, (name, []))
        self.reaction_groups = groups
        for key in self.tree.get_children():
            if key not in groups: self.tree.delete(key)
        total = 0
        for key, (name, rows) in groups.items():
            rows.sort(key=lambda r: r['id'], reverse=True)
            count = sum(len(r['reactions']) for r in rows)
            total += count
            values = ('', count, rows[-1]['date'][:10] if rows else '', rows[0]['date'][:10] if rows else '', '')
            if self.tree.exists(key): self.tree.item(key, text=name, values=values)
            else: self.tree.insert('', 'end', iid=key, text=name, values=values)
        if not self.tree.selection():
            first = next((k for k, (_, rr) in groups.items() if rr), None)
            if first: self.tree.selection_set(first)
        self.summary.configure(text=tr('Мои реакции') + f' · {total}')
        self.preview_reactions()
        self.refresh_controls()

    def insert_message_body(self, body):
        # Reserve the left gutter for controls, including on wrapped lines.
        indent = round(32 * self.scale)
        self.details.tag_configure('message-body', lmargin1=indent, lmargin2=indent)
        self.details.insert('end', '\n')
        self.details.insert('end', tr('[медиа]') if body == '[медиа]' else body, 'message-body')

    def preview_reactions(self):
        sel = self.tree.selection()
        key = sel[0] if sel else None
        name, rows = self.reaction_groups.get(key, ('', []))
        limit = self.preview_limits.get(key, 100)
        page = rows[:limit]
        self.marked_reactions.intersection_update((key, r['id'], e) for r in rows for e in r['reactions'])
        self.sync_removal()
        snapshot = frozenset(self.marked_reactions), key, len(rows), [(r['id'], r['reactions'], r['message']) for r in page], self.link_color
        if self.reaction_snapshot == snapshot: return
        old = self.reaction_snapshot
        self.reaction_snapshot = snapshot
        box = self.details
        pos = box.index('@0,0') if old and old[1] == key else '1.0'
        box.configure(state='normal')
        box.delete('1.0', 'end')
        for tag in box.tag_names():
            if tag.startswith('action-'): box.tag_delete(tag)
        if not rows:
            box.insert('end', tr('Выберите чат в таблице' if not key else 'Реакций пока нет'))
        if rows:
            targets = {(key, r['id'], e) for r in page for e in r['reactions']}
            label = tr('Снять выделение') if targets <= self.marked_reactions else tr('Отметить все')
            self.add_action(f'{label} ({len(targets)})', 'action-select', lambda: self.mark_reactions(targets))
            box.insert('end', '  ·  ' + name + '\n\n')
        box.tag_configure('reaction-header', background='#233b50' if self.dark.get() else '#e5f1fa',
                          spacing1=4, spacing3=4)
        box.tag_lower('reaction-header')
        for row in page:
            header_start = box.index('end-1c')
            for n, emoji in enumerate(row['reactions']):
                pair = (key, row['id'], emoji)
                tag = f"action-check-{row['id']}-{n}"
                check = '☑' if pair in self.marked_reactions else '☐'
                self.add_action(f'{check} {emoji}', tag, lambda x=pair: self.mark_reactions({x}))
                box.tag_configure(tag, underline=False, font=(SYMBOL_FONT, 12))
                box.insert('end', '   ')
            box.insert('end', row['date'][:10])
            self.insert_message_body(row['message'])
            box.tag_add('reaction-header', header_start, header_start + ' lineend +1c')
            if row.get('link'):
                box.insert('end', '  ·  ')
                self.add_action(row['link'], f"action-url-{row['id']}", lambda url=row['link']: webbrowser.open(url))
            box.insert('end', '\n\n')
        if len(rows)>limit:
            self.add_action(tr('Показать ещё {}').format(min(100,len(rows)-limit)), 'action-more', lambda: self.show_more(key))
        box.configure(state='disabled')
        box.yview(pos)

    def sync_removal(self):
        n = len(self.marked_reactions)
        self.remove_marked.configure(text=tr('Снять выбранные') + (f' ({n})' if n else ''))
        self.remove_marked.state(['!disabled'] if n and not self.busy else ['disabled'])
        self.remove_marked.pack(side='left', padx=2)
        self.preview_label.configure(text=tr('Для снятия реакций нажмите «Пауза»') if self.reacting else tr('Отметьте реакции для снятия'))

    def mark_reactions(self, targets):
        if self.busy and not self.reacting: return
        if targets <= self.marked_reactions:
            self.marked_reactions.difference_update(targets)
        else:
            self.marked_reactions.update(targets)
        self.preview_reactions()

    def remove_reactions(self):
        if self.busy or not self.reaction_mode or not self.tree.selection(): return
        key = self.tree.selection()[0]
        name, rows = self.reaction_groups[key]
        items = [(r, {e for e in r['reactions'] if (key,r['id'],e) in self.marked_reactions}) for r in rows]
        items = [(r, selected) for r, selected in items if selected]
        count = sum(len(selected) for _, selected in items)
        question = tr('Снять реакции ({}) в чате «{}»? Сообщения останутся в Telegram.').format(count, name)
        if not count or not messagebox.askyesno(tr('Снять выбранные'), question, parent=self.window): return
        updates = queue.SimpleQueue()
        def tick():
            if not self.busy: return
            while not updates.empty():
                i, size = updates.get()
                self.activity_text.set(tr('Снимаем реакции · {} из {}').format(i, size))
                self.activity_bar.configure(maximum=size, value=i-1)
            self.window.after(250, tick)
        def done(result):
            removed, total, wait = result
            self.activity_bar.configure(maximum=total, value=removed)
            self.activity_text.set(tr('Снято: {} · не подтверждено: {}').format(removed,total-removed))
            self.status.set(tr('Ожидание Telegram: {} сек.').format(wait) if wait else '')
        self.activity_text.set(tr('Снимаем реакцию…'))
        self.reaction_task(lambda client: reaction_search.remove_selected(client,self.state,items,updates.put),done)
        tick()

    def show_stars(self):
        if self.busy or self.stars_view or not self.account:
            return
        self.change_view(False)
        self.filter_button.state(['disabled'])
        self.status.set('')
        self.search_label.configure(text=tr('Канал'))
        self.saved_top = [(widget, widget.pack_info()) for widget in self.message_top]
        for widget, _ in self.saved_top:
            widget.pack_forget()
        self.action_controls.grid_remove()
        self.more.grid_remove()
        self.message_panels = self.content.grid_slaves()
        for panel in self.message_panels:
            panel.grid_remove()
        self.stars_view = StarsPanel(self, self.content)
        self.refresh_controls()
        self.stars_view.grid(row=0, column=0, rowspan=3, sticky='nsew')

    def close_stars(self):
        if not self.stars_view or self.busy:
            return
        self.stars_button.state(['!disabled'])
        self.reactions_button.state(['!disabled'])
        self.filter_button.state(['!disabled'])
        self.search_label.configure(text=tr('Поиск'))
        self.stars_view.destroy()
        self.stars_view = None
        for panel in self.message_panels:
            panel.grid()
        for widget, info in self.saved_top:
            widget.pack_configure(info)
        self.action_controls.grid()
        self.more.grid()
        self.refresh_controls()

    def progress(self):
        latest = None
        while not self.events.empty():
            event = self.events.get_nowait()
            if isinstance(event, dict):
                latest = event
            else:
                self.waiting_for_left = event.startswith(tr('Ожидание Telegram для поиска покинутых групп'))
                if time.monotonic() >= self.delete_notice_until or self.waiting_for_left:
                    self.status.set(tr('При следующем запуске ожидание сохранится') if self.waiting_for_left else event)
                self.last_activity = time.monotonic()
                self.activity.append(f'{time.strftime("%H:%M:%S")}  {event}')
        if latest is not None and self.scanning: self.update_rows(latest)
        if self.scanning:
            data = self.state.data
            title, n, size = stage_info(data)
            if size:
                self.activity_bar.stop()
                self.activity_bar.configure(mode='determinate', maximum=size, value=n)
            elif str(self.activity_bar['mode']) != 'indeterminate':
                self.activity_bar.configure(mode='indeterminate', maximum=100)
                self.activity_bar.start(40)
            takeout_wait = (data.get('left_wait_until', 0) > time.time()
                            and data.get('left_wait_reason', 'takeout') == 'takeout'
                            and not self.pause_event.is_set())
            if takeout_wait:
                if not self.state.takeout_retry.is_set():
                    self.takeout_button.state(['!disabled'])
                if not self.takeout_notice.winfo_manager():
                    self.takeout_notice.pack(anchor='w', fill='x', after=self.activity_bar, pady=(5, 4))
            else:
                self.takeout_notice.pack_forget()
            remaining = max(data.get('left_wait_until', 0), data.get('wait_until', 0)) - time.time()
            elapsed = int(time.monotonic() - self.last_activity)
            if self.pause_event.is_set():
                label = tr('Сохраняем позицию…')
            elif remaining > 0:
                label = tr('Ожидание Telegram · {} · продолжим автоматически').format(format_wait(remaining))
            else:
                label = tr('{}  ·  обновление {} с назад').format(title, elapsed)
            self.activity_text.set(label)
        else:
            self.takeout_notice.pack_forget()
        self.window.after(100, self.progress)

    def retry_takeout(self):
        if not self.scanning or not self.state: return
        data = self.state.data
        if data.get('left_wait_reason', 'takeout') != 'takeout' or data.get('left_wait_until', 0) <= time.time():
            return
        self.state.takeout_retry.set()
        self.takeout_button.state(['disabled'])
        self.status.set(tr('Проверяем подтверждение Telegram…'))

    def run(self, work, done):
        if self.busy: return
        self.busy = True
        for button in self.buttons: button.state(['disabled'])
        if self.signin: self.signin.pending(True)
        future = self.worker.submit(work)
        def poll():
            if not future.done():
                self.window.after(100, poll)
                return
            self.busy = False
            if self.signin: self.signin.pending(False)
            for button in self.buttons: button.state(['!disabled'])
            try:
                done(future.result())
                if not self.closing: self.refresh_controls()
            except Exception as exc:
                if self.signin:
                    self.signin.error(tr('Не удалось войти. Проверьте подключение и повторите попытку.'))
                    return
                self.logout_pending = False
                self.status.set(tr('Операция завершилась с ошибкой'))
                self.scanning = False
                self.activity_bar.stop()
                self.activity_text.set(tr('Поиск остановлен из-за ошибки'))
                self.refresh_controls()
                explanations = {
                    'ChannelPrivateError': tr('Telegram не даёт доступ к этому чату.'),
                    'UsernameNotOccupiedError': tr('Чат с таким именем не найден.'),
                    'FloodWaitError': tr('Telegram просит подождать перед следующим запросом.'),
                    'ValueError': str(exc),
                }
                messagebox.showerror(tr('Операция не завершена'), explanations.get(type(exc).__name__, tr('Ошибка: {}').format(type(exc).__name__)))
        self.window.after(100, poll)

    async def with_client(self, action, session=None):
        client = MeasuredClient(session or vault.ProtectedSession(DATA / 'cleaner.session.vault'), api_id, api_hash, flood_sleep_threshold=60)
        try:
            await client.connect()
            return await action(client)
        finally:
            if client.session is not None:
                await client.disconnect()


    def check(self, session=None):
        async def check(client):
            return await client.get_me() if await client.is_user_authorized() else None
        return asyncio.run(self.with_client(check, session))

    def checked(self, account):
        self.account = account
        print('authorized=' + str(bool(account)), flush=True)
        self.status.set(tr('Аккаунт: {} ({})').format(account.first_name, account.id) if account else tr('Требуется вход'))
        if not account:
            self.buttons[2].pack_forget()
            self.buttons[3].pack_forget()
            self.more.grid_remove()
            self.stars_button.state(['disabled'])
            self.reactions_button.state(['disabled'])
            self.login()
            return
        if self.signin:
            self.signin.destroy()
            self.signin = None
        for button in self.buttons[:2]: button.pack_forget()
        if not self.more.winfo_manager(): self.more.grid()
        self.stars_button.state(['!disabled'])
        self.reactions_button.state(['!disabled'])
        for button in self.buttons[2:]:
            if not button.winfo_manager(): button.pack(side='left', padx=2)
        self.state = ScanState(vault.scan_path(DATA, account.id), account.id)
        self.update_rows(self.state.rows())
        self.refresh_controls()
        if self.state.data['stage'] == 'complete' and 'left_discovery_done' not in self.state.data:
            self.state.data['stage'] = 'left'
            self.state.save()
            self.scan()
            return
        if self.state.data['stage'] == 'complete':
            self.show_scan_summary()
        elif self.state.data.get('manual_pause', False):
            self.status.set(tr('Поиск приостановлен. Результаты сохранены.'))
            self.activity_text.set(tr('Поиск на паузе'))
        else:
            self.scan()

    def refresh_controls(self):
        if not self.account or not self.state: return
        self.schedule_skip_layout()
        for btn, active in [(self.comments, not self.reaction_mode and not self.stars_view),
                            (self.reactions_button, self.reaction_mode), (self.stars_button, self.stars_view)]:
            btn.configure(style='Primary.TButton' if active else 'TButton')
            btn.state(['disabled'] if self.busy or not self.account else ['!disabled'])
        if self.reaction_mode:
            self.reaction_controls()
            return
        self.more.state(['disabled'] if self.busy and not (self.scanning or self.reacting) else ['!disabled'])
        for index in range(1, 3):
            self.menu.entryconfigure(index, state='disabled' if self.busy else 'normal')
        button = self.buttons[2]
        if self.scanning:
            button.configure(text=tr('Пауза'))
            button.state(['disabled'] if self.pause_event.is_set() else ['!disabled'])
        else:
            label = tr('Новый поиск') if self.state.data['stage'] == 'complete' else tr('Продолжить поиск')
            button.configure(text=label)
            button.state(['disabled'] if self.busy else ['!disabled'])
        count = sum(map(len, self.selection_snapshot().values()))
        self.buttons[3].configure(text=tr('Удалить ({})').format(count) if count else tr('Удалить выбранное'))
        self.buttons[3].state(['!disabled'] if count and (not self.busy or self.scanning and not self.pause_event.is_set()) else ['disabled'])

    def schedule_skip_layout(self, event=None):
        if not self.skip_layout_pending:
            self.skip_layout_pending = True
            self.tree.after_idle(self.layout_skip_buttons)

    def layout_skip_buttons(self):
        self.skip_layout_pending = False
        visible = set()
        tree = self.tree
        keys = tree.get_children()
        first, last = tree.yview()
        for key in keys[max(0, int(first * len(keys)) - 1):int(last * len(keys)) + 2]:
            box = tree.bbox(key, 'skip')
            if not box:
                continue
            x, y, width, height = box
            if y + height > tree.winfo_height() or width < 20:
                continue
            visible.add(key)
            restore = self.state and key in self.state.data.get('excluded', {})
            label = tr('Вернуть в поиск') if restore else tr('Не искать')
            button = self.skip_buttons.get(key)
            if button is None:
                button = ttk.Button(tree, cursor='hand2', command=lambda k=key: self.toggle_exclusion(k))
                button.bind('<MouseWheel>', self.scroll_from_button)
                self.skip_buttons[key] = button
            button.configure(text=label, style='Restore.TButton' if restore else 'Skip.TButton')
            button.state(['disabled'] if self.busy and not (self.scanning or self.reacting) else ['!disabled'])
            button.place(x=x+6, y=y+2, width=width-12, height=height-4)
        for key in self.skip_buttons.keys() - visible:
            self.skip_buttons.pop(key).destroy()

    def scroll_from_button(self, event):
        self.tree.event_generate('<MouseWheel>', delta=event.delta)
        return 'break'

    def select_chat(self, event):
        if self.tree.identify_region(event.x, event.y) not in ('tree', 'cell'):
            return
        key = self.tree.identify_row(event.y)
        if key:
            column = self.tree.identify_column(event.x)
            if column == '#' + str(len(self.tree['displaycolumns'])) and 'skip' in self.tree['displaycolumns']:
                return 'break'
            self.tree.focus_set()
            self.tree.focus(key)
            self.tree.selection_set(key)
            return 'break'

    def toggle_exclusion(self, key):
        if not self.state or (self.busy and not (self.scanning or self.reacting)):
            return
        excluded = dict(self.state.data.get('excluded', {}))
        if key in excluded:
            del excluded[key]
            notice = tr('Группа вернётся при новом поиске.')
        else:
            excluded[key] = self.current_peer[1] if self.current_peer and key == self.current_peer[0] else self.tree.item(key, 'text')
            notice = tr('Группа исключена из поиска. Найденные сообщения сохранены.')
        self.state.data['excluded'] = excluded
        if not (self.scanning or self.reacting):
            self.state.save()
        self.apply_filter()
        self.status.set(notice)

    def toggle_scan(self):
        if self.reaction_mode:
            return self.toggle_reactions()
        if self.scanning: self.pause()
        else: self.scan()

    def reset_filters(self):
        self.message_filter = (None, None, None)
        self.filter_button.configure(text=tr('Фильтры'))
        self.reset_filter.pack_forget()
        self.apply_filter()

    def set_filter(self):
        if self.reaction_mode: return
        dialog = FilterDialog(self.window, self.message_filter)
        if dialog.result is not None:
            self.message_filter = dialog.result
            if any(dialog.result):
                self.reset_filter.pack(side='right', before=self.filter_entry)
                self.update_filter_label()
            else:
                self.reset_filters()
            self.apply_filter()
            if self.message_filter[2] and not self.scanning:
                self.enrich_kinds()

    def add_group(self):
        value = simpledialog.askstring(tr('Добавить группу'), tr('Ссылка t.me, @username или ID группы / канала:'), parent=self.window)
        if not value: return
        try: reference = parse_chat_reference(value)
        except ValueError as exc:
            messagebox.showwarning(tr('Группа'), str(exc))
            return
        async def resolve(client):
            entity = await client.get_entity(reference)
            if isinstance(entity, types.Chat) or (isinstance(entity, types.Channel) and
                    (entity.megagroup or entity.gigagroup or entity.broadcast) and not getattr(entity, 'monoforum', False)):
                from telethon import utils
                return str(utils.get_peer_id(entity)), entity.title, isinstance(entity, types.Channel) and entity.broadcast
            raise ValueError(tr('Указанный адрес не является группой или каналом.'))
        def complete(result):
            key, title, channel = result
            data = self.state.data
            data.setdefault('manual_peers', {})[key] = [title, channel]
            if channel:
                data['channels'][key] = title
                for field in ('linked_done', 'channel_done'):
                    if key in data[field]: data[field].remove(key)
                data['post_cursor'].pop(key, None)
            else:
                data['groups'][key] = title
                if key in data['group_done']: data['group_done'].remove(key)
                data['group_cursor'].pop(key, None)
            if data['stage'] == 'complete': data['stage'] = 'links' if channel else 'groups'
            elif channel and data['stage'] in ('groups', 'comments', 'recovery'): data['stage'] = 'links'
            elif not channel and data['stage'] in ('comments', 'recovery'): data['stage'] = 'groups'
            self.state.save()
            self.scan()
        self.run(lambda: asyncio.run(self.with_client(resolve)), complete)

    def enrich_kinds(self):
        if self.busy or not self.state: return
        self.status.set(tr('Уточнение типов сообщений…'))
        async def enrich(client):
            account = await client.get_me()
            if account.id != self.account.id: raise RuntimeError('account_changed')
            updated = 0
            for key, row in self.state.data['rows'].items():
                kinds = row.setdefault('kinds', {})
                missing = [int(mid) for mid in row['messages'] if mid not in kinds]
                if not missing: continue
                try:
                    peer = await client.get_entity(int(key))
                    for start in range(0, len(missing), 100):
                        messages = await client.get_messages(peer, ids=missing[start:start+100])
                        for msg in messages:
                            if isinstance(msg, types.Message) and msg.sender_id == account.id and msg.chat_id == int(key):
                                kinds[str(msg.id)] = message_kind(msg)
                                updated += 1
                        self.state.save()
                except (errors.RPCError, ValueError):
                    continue
            return updated
        def complete(count):
            self.apply_filter()
            self.status.set(tr('Типы уточнены: {}. Недоступные сообщения остаются неизвестными.').format(count))
        self.run(lambda: asyncio.run(self.with_client(enrich)), complete)

    def photo(self, key, mid):
        if self.busy:
            if self.scanning and not self.pending_photo:
                self.pending_photo = (key, mid)
                self.pause(manual=False)
            return
        self.show_photo(key, mid)

    def show_photo(self, key, mid, resume=False):
        self.status.set(tr('Загрузка миниатюры…'))
        async def load(client):
            account = await client.get_me()
            if account.id != self.account.id: raise RuntimeError('account_changed')
            peer = await client.get_entity(int(key))
            return await fetch_photo(client, peer, mid, account.id)
        def work():
            try: return asyncio.run(self.with_client(load)), None
            except (errors.RPCError, ValueError, OSError) as exc: return None, exc
        def complete(result):
            image, exc = result
            if exc: messagebox.showwarning(tr('Фото'), tr('Не удалось загрузить миниатюру.'))
            else:
                from PIL import ImageTk
                win = tk.Toplevel(self.window)
                win.title(tr('Фото'))
                win.transient(self.window)
                picture = ImageTk.PhotoImage(image, master=win)
                label = ttk.Label(win, image=picture)
                label.image = picture
                label.pack(padx=8, pady=8)
                ttk.Button(win, text=tr('Закрыть'), command=win.destroy).pack(pady=(0, 8))
            self.status.set(tr('Просмотр фото завершён.'))
            if resume: self.scan()
        self.run(work, complete)

    def import_session(self):
        from tkinter import filedialog
        if self.account or self.busy or not self.signin:
            return
        path = filedialog.askopenfilename(parent=self.window, title=tr('Выберите свою сессию Telethon'),
                                          filetypes=[('Telethon session', '*.session')])
        if not path:
            return
        source = Path(path).resolve()
        if source == (DATA / 'cleaner.session').resolve():
            return self.signin.error(tr('Выберите другой файл сессии.'))
        try:
            with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
                if not db.execute('SELECT 1 FROM sessions WHERE length(auth_key)=256').fetchone():
                    return self.signin.error(tr('В файле нет ключа авторизации Telethon.'))
        except sqlite3.Error:
            return self.signin.error(tr('Файл занят или не является сессией Telethon.'))
        self.signin.source = source
        if self.signin.stage == 'api':
            self.signin.remember()
            self.signin.show('api')
        else:
            self.connect_session(source)

    def connect_session(self, source):
        target = DATA / 'cleaner.session.vault'
        def copy():
            # Check the candidate in isolation before replacing an expired local login.
            if target.exists():
                current = self.check()
                if current:
                    return current, 'active'
            candidate = vault.ProtectedSession(image=vault.session_bytes(source))
            account = self.check(candidate)
            if account:
                candidate.install(target)
            return account, 'import'
        def done(result):
            account, status = result
            if status == 'active':
                self.signin.error(tr('Здесь уже есть активная сессия. Для другого аккаунта используйте новую папку.'))
            elif account:
                self.checked(account)
            else:
                self.signin.error(tr('Сессия недействительна. Выберите другой файл или войдите по номеру.'))
        self.run(copy, done)

    def login(self, stage='phone'):
        if self.busy or self.account: return
        if not self.signin:
            self.signin = SignIn(self, (api_id, api_hash))
        self.signin.show(stage if api_id and api_hash else 'api')

    def authenticate(self, stage, value):
        tasks = {
            'phone': lambda: auth.start(session_name=SESSION, api_id=api_id, api_hash=api_hash, phone=value),
            'code': lambda: auth.confirm(session_name=SESSION, code=value),
            'password': lambda: auth.password(session_name=SESSION, password=value),
        }
        self.run(tasks[stage], self.auth_result)

    def auth_result(self, result):
        stage = result.get('stage')
        if result.get('ok'):
            if stage in ('authorized', 'already_authorized'):
                return self.run(self.check, self.checked)
            if stage == 'code_sent':
                return self.signin.show('code', result.get('delivery'))
            if stage == 'password_needed':
                return self.signin.show('password')
        error = result.get('error')
        if error in ('no_active_flow', 'code_expired', 'bad_stage'):
            self.signin.show('phone')
            return self.signin.error(tr('Срок входа истёк. Запросите новый код.'))
        if error == 'ApiIdInvalidError':
            self.signin.show('api')
        self.signin.error({
            'ApiIdInvalidError': tr('Проверьте оба значения на my.telegram.org/apps.'),
            'PhoneNumberInvalidError': tr('Telegram не распознал номер. Проверьте код страны.'),
            'code_invalid': tr('Неверный код. Введите последний полученный код.'),
            'password_invalid': tr('Неверный облачный пароль. Попробуйте ещё раз.'),
            'phone_number_flood': tr('Слишком много запросов. Попробуйте позже.'),
            'phone_number_banned': tr('Telegram заблокировал этот номер.'),
            'flood_wait': tr('Telegram просит подождать {} с.').format(result.get('wait_sec', 0)),
        }.get(error, tr('Не удалось войти. Проверьте подключение и данные входа.')))

    def pause(self, manual=True):
        if manual: self.manual_pause_requested = True
        self.pause_event.set()
        self.refresh_controls()
        self.status.set(tr('Сохранение позиции…'))

    def logout(self):
        if not self.account or self.logout_pending or (self.busy and not self.scanning) or self.pause_event.is_set() and self.scanning:
            return
        if not messagebox.askyesno(tr('Выйти из Obliviate?'),
                tr('Завершить эту сессию Telegram и удалить ключи, настройки и результаты поиска из этого профиля?\n\nСообщения в Telegram останутся. Если сессия импортирована, её копии тоже перестанут работать.'),
                default='no', parent=self.window):
            return
        if self.scanning:
            self.logout_pending = True
            self.pause(manual=False)
        else:
            self.finish_logout()

    def finish_logout(self):
        self.logout_pending = False
        self.status.set(tr('Завершаем сеанс Telegram…'))
        async def revoke(client):
            me = await client.get_me()
            if not me or me.id != self.account.id:
                return False
            return await client.log_out()

        def work():
            try:
                return asyncio.run(self.with_client(revoke))
            except Exception:
                return False

        def done(ok):
            if not ok:
                self.status.set(tr('Выход не подтверждён. Данные сохранены.'))
                messagebox.showwarning(tr('Выйти'), tr('Telegram не подтвердил выход. Проверьте подключение и повторите попытку.'))
                return
            try:
                vault.cleanup(DATA, forget=True)
            except Exception:
                messagebox.showwarning(tr('Выход'), tr('Сессия завершена. Не все локальные файлы удалось удалить. Проверьте папку профиля.'))
            self.closing = True
            self.window.destroy()
        self.run(work, done)
        self.refresh_controls()

    def close(self):
        if self.reacting:
            self.closing = True
            self.reaction_pause.set()
        elif self.scanning:
            self.closing = True
            self.pause(manual=False)
        elif not self.busy:
            self.window.destroy()

    def scan(self):
        if not self.account or self.busy: return
        if self.state.data['stage'] == 'complete':
            manual = self.state.data.get('manual_peers', {}).copy()
            report = self.state.data.get('deletion_report')
            old = self.state
            self.state = ScanState(old.path, self.account.id, fresh=True)
            if 'reaction_scan' in old.data:
                self.state.data['reaction_scan'] = old.data['reaction_scan']
            self.state.data['excluded'] = old.data.get('excluded', {})
            self.state.data['post_sources'] = old.data.get('post_sources', {})
            self.state.data['manual_peers'] = manual
            if report: self.state.data['deletion_report'] = report
            for key, (title, channel) in manual.items():
                self.state.data['channels' if channel else 'groups'][key] = title
            self.update_rows({})
        self.state.data['manual_pause'] = False
        self.state.save()
        self.pause_event.clear()
        self.manual_pause_requested = False
        self.last_activity = time.monotonic()
        self.waiting_for_left = False
        self.activity_bar.configure(mode='indeterminate', maximum=100)
        self.activity_bar.start(40)
        self.activity_text.set(tr('Поиск запущен'))
        self.scanning = True
        self.status.set(tr('Поиск во всех доступных группах…'))
        async def search(client):
            client.metrics_state = self.state
            cached_ids = client.session.cached_ids()
            task = asyncio.create_task(search_own_messages(client, self.account.id, cached_ids, self.events.put, self.state, self.events.put))
            while not task.done():
                if self.pause_event.is_set():
                    task.cancel()
                    try: await task
                    except asyncio.CancelledError: pass
                    self.state.data['manual_pause'] = self.manual_pause_requested
                    self.state.save()
                    return None
                await asyncio.sleep(0.1)
            return await task
        self.run(lambda: asyncio.run(self.with_client(search)), self.scanned)
        self.refresh_controls()

    def selection_snapshot(self):
        snapshot = {}
        for key in self.tree.selection():
            if key not in self.visible_rows: continue
            ids = [mid for mid, _, _ in self.visible_rows[key][1] if (key, mid) in self.selected_messages]
            if ids: snapshot[key] = ids
        return snapshot

    def update_rows(self, rows):
        self.rows = rows
        self.apply_filter()

    def apply_filter(self):
        if self.stars_view:
            return self.stars_view.filter_rows()
        if self.reaction_mode:
            return self.render_reactions()
        query = self.filter_text.get().strip().casefold()
        visible = {}
        for key, (name, messages) in self.rows.items():
            kinds = self.state.data['rows'].get(key, {}).get('kinds', {}) if self.state else {}
            start, end, kind = self.message_filter
            matches = [message for message in messages
                       if (not query or query in message[2].casefold())
                       and matches_filter(message[1], kinds.get(str(message[0]), legacy_kind(message[2])),
                                          start, end, {kind} if kind else None)]
            if matches: visible[key] = (name, matches)
        self.visible_rows = visible
        allowed = {(key, mid) for key, (_, messages) in visible.items() for mid, _, _ in messages}
        self.selected_messages.intersection_update(allowed)
        total = sum(len(messages) for _, messages in self.rows.values())
        matches = sum(len(messages) for _, messages in visible.values())
        summary = tr('Найдено: {} сообщений · {} чатов').format(total, len(self.rows))
        if query or any(self.message_filter): summary += tr(' · показано: {}').format(matches)
        self.summary.configure(text=summary)
        excluded = self.state.data.get('excluded', {}) if self.state else {}
        if excluded:
            self.summary.configure(text=summary + tr(' · исключено групп: {}').format(len(excluded)))
        inactive = {k: v for k, v in excluded.items() if k not in visible and not query and not any(self.message_filter)}
        for key in self.tree.get_children():
            if key not in visible and key not in inactive: self.tree.delete(key)
        for key, name in inactive.items():
            values = (tr('Группа'), 0, '', '', '')
            if self.tree.exists(key): self.tree.item(key, text=name, values=values)
            else: self.tree.insert('', 'end', iid=key, text=name, values=values)
        for key, (name, messages) in visible.items():
            values = (tr('Группа'), len(messages), min(m[1] for m in messages).date(), max(m[1] for m in messages).date(), '')
            if self.tree.exists(key): self.tree.item(key, text=name, values=values)
            else: self.tree.insert('', 'end', iid=key, text=name, values=values)
        if query and visible and not self.tree.selection():
            self.tree.selection_set(next(iter(visible)))
        self.schedule_skip_layout()
        self.preview()

    def toggle_message(self, key, mid):
        pair = (key, mid)
        if pair in self.selected_messages: self.selected_messages.remove(pair)
        else: self.selected_messages.add(pair)
        self.preview()

    def toggle_all_messages(self, key):
        pairs = {(key, mid) for mid, _, _ in self.visible_rows[key][1]}
        if pairs.issubset(self.selected_messages): self.selected_messages.difference_update(pairs)
        else: self.selected_messages.update(pairs)
        self.preview()

    def show_more(self, key):
        self.preview_limits[key] = self.preview_limits.get(key, 100) + 100
        self.preview()

    def scanned(self, result):
        self.scanning = False
        self.activity_bar.stop()
        self.activity_text.set(tr('Поиск на паузе') if result is None else tr('Поиск завершён'))
        self.update_rows(self.state.rows())
        if result is None:
            self.status.set(tr('Поиск приостановлен. Позиция сохранена.'))
            self.refresh_controls()
        else:
            _, skipped = result
            self.show_scan_summary()
            self.refresh_controls()
        if self.closing: self.window.destroy()
        elif self.logout_pending: self.finish_logout()
        elif self.pending_photo:
            photo = self.pending_photo
            self.pending_photo = None
            self.show_photo(*photo, resume=True)
        elif self.pending_edit:
            edit = self.pending_edit
            self.pending_edit = None
            self.perform_edit(*edit, resume=True)
        elif self.pending_delete:
            snapshot = self.pending_delete
            self.pending_delete = None
            self.delete(snapshot=snapshot, confirmed=True, retry=self.pending_retry, resume=result is None and not self.manual_pause_requested)
        elif result is not None and self.message_filter[2] and any(
                len(row.get('kinds', {})) < len(row['messages']) for row in self.state.data['rows'].values()):
            self.enrich_kinds()

    def scan_counts(self):
        data = self.state.data if self.state else {}
        stats = data.get('coverage_stats', {})
        groups = len(data.get('group_done', []))
        channels = len(data.get('channel_done', []))
        threads = stats.get('skipped_threads', 0) + stats.get('scanned_threads', 0)
        return (tr('группы {}/{} · каналы {}/{} · обработано веток {:,}').format(groups, len(data.get('groups', {})), channels, len(data.get('fallback', [])), threads).replace(',', ' '))

    def show_scan_summary(self):
        data = self.state.data
        total = len(data.get('fallback', []))
        done = len(data.get('channel_done', []))
        unavailable = data.get('coverage_stats', {}).get('unavailable_threads', 0)
        errors_count = len(data.get('errors', []))
        self.activity_bar.configure(mode='determinate', maximum=1, value=1)
        self.activity_text.set(tr('Готово · {}').format(self.scan_counts()))
        if data.get('left_discovery_error'):
            self.status.set(tr('Покинутые группы проверить не удалось. Для повтора начните новый поиск.'))
        else:
            self.status.set(tr('Ошибок запросов: {} · закрытых веток: {}').format(errors_count, unavailable) if errors_count or unavailable else tr('Отметьте нужные сообщения.'))

    def add_action(self, text, tag, callback):
        self.details.insert('end', text, tag)
        self.details.tag_configure(tag, foreground=self.link_color, underline=True)
        self.details.tag_bind(tag, '<Button-1>', lambda _: callback())
        self.details.tag_bind(tag, '<Enter>', lambda _: self.details.configure(cursor='hand2'))
        self.details.tag_bind(tag, '<Leave>', lambda _: self.details.configure(cursor='xterm'))

    def preview(self, _=None):
        if self.reaction_mode:
            return self.preview_reactions()
        keys = tuple(k for k in self.tree.selection() if k in self.visible_rows)
        self.selected_messages = {pair for pair in self.selected_messages if pair[0] in keys}
        context = keys, self.filter_text.get().strip(), self.message_filter
        pages = {}
        for key in keys:
            name, messages = self.visible_rows[key]
            limit = self.preview_limits.get(key, 100)
            kinds = self.state.data['rows'].get(key, {}).get('kinds', {}) if self.state else {}
            items = tuple((mid, date, body, kinds.get(str(mid)),
                           self.state.link(key, mid) if self.state else message_link(key, mid))
                          for mid, date, body in messages[:limit])
            pages[key] = name, len(messages), items
        snapshot = context, pages, frozenset(self.selected_messages), self.link_color, bool(self.visible_rows)
        if snapshot == self.preview_snapshot:
            self.refresh_controls()
            return

        # Preserve the wrapped line and partial pixel offset within the top message.
        anchor = None
        if context == self.preview_context and self.preview_starts:
            top = self.details.index('@0,0')
            line, column = map(int, top.split('.'))
            info = self.details.dlineinfo(top)
            for pair, start in self.preview_starts.items():
                if start > line:
                    break
                if info:
                    anchor = pair, line - start, column, info[1]
        starts = {}
        self.details.configure(state='normal')
        self.details.delete('1.0', 'end')
        for tag in self.details.tag_names():
            if tag.startswith('action-'): self.details.tag_delete(tag)
        if not self.visible_rows and (self.filter_text.get().strip() or any(self.message_filter)):
            self.details.insert('end', tr('Совпадений нет. Измените поисковый запрос.'))
        elif not keys:
            self.details.insert('end', tr('Выберите чат в таблице, затем отметьте нужные сообщения.'))
        for key, (name, count, items) in pages.items():
            messages = self.visible_rows[key][1]
            self.details.insert('end', name + '  ·  ')
            all_selected = all((key, mid) in self.selected_messages for mid, _, _ in messages)
            self.add_action(tr('Снять все') if all_selected else tr('Отметить все'), f'action-all-{key}', lambda k=key: self.toggle_all_messages(k))
            self.details.insert('end', '\n')
            limit = len(items)
            for mid, date, body, kind, link in items:
                starts[key, mid] = int(self.details.index('end-1c').split('.')[0])
                checked = (key, mid) in self.selected_messages
                tag = f'action-check-{key}-{mid}'
                self.add_action('☑' if checked else '☐', tag, lambda k=key, m=mid: self.toggle_message(k, m))
                self.details.tag_configure(tag, underline=False, font=(SYMBOL_FONT, 12))
                self.details.insert('end', f'  {date:%Y-%m-%d %H:%M}')
                self.insert_message_body(body)
                self.details.insert('end', '\n')
                self.add_action(tr('Редактировать'), f'action-edit-{key}-{mid}', lambda k=key, m=mid, t=body: self.edit(k, m, t))
                if kind == 'Фото' or (not kind and body == '[медиа]'):
                    self.details.insert('end', '  ·  ')
                    self.add_action(tr('Фото'), f'action-photo-{key}-{mid}', lambda k=key, m=mid: self.photo(k, m))
                if link:
                    self.details.insert('end', '  ·  ')
                    self.add_action(link, f'action-link-{key}-{mid}', lambda url=link: webbrowser.open(url, new=2))
                self.details.insert('end', '\n\n')
            if len(messages) > limit:
                self.add_action(tr('Показать ещё {}').format(min(100, len(messages) - limit)), f'action-more-{key}', lambda k=key: self.show_more(k))
                self.details.insert('end', '\n')
        self.details.configure(state='disabled')
        self.preview_snapshot = snapshot
        self.preview_context = context
        self.preview_starts = starts
        if anchor and anchor[0] in starts:
            pair, offset, column, y = anchor
            index = f'{starts[pair] + offset}.{column}'
            self.details.yview(index)
            info = self.details.dlineinfo(index)
            if info:
                self.details.yview_scroll(info[1] - y, 'pixels')
        else:
            self.details.yview('1.0')
        self.refresh_controls()

    def edit(self, key, mid, body):
        if not self.account or self.pending_edit or self.pending_delete or (self.busy and not self.scanning): return
        original = '' if body == '[медиа]' else body
        dialog = EditDialog(self.window, original)
        if dialog.result is None or dialog.result == original: return
        text = dialog.result
        if not text.strip():
            messagebox.showinfo(tr('Редактирование'), tr('Введите новый текст сообщения.'))
            return
        if self.scanning:
            self.pending_edit = (key, mid, original, text)
            self.pause(manual=False)
        else:
            self.perform_edit(key, mid, original, text)

    def perform_edit(self, key, mid, original, text, resume=False):
        self.status.set(tr('Сохранение сообщения…'))
        async def change(client):
            me = await client.get_me()
            if me.id != self.account.id: raise RuntimeError('account_changed')
            entity = await client.get_entity(int(key))
            msg = await client.get_messages(entity, ids=mid)
            if not isinstance(msg, types.Message) or msg.sender_id != me.id or msg.chat_id != int(key):
                raise ValueError(tr('Сообщение недоступно или принадлежит другому автору.'))
            if (msg.message or '') != original:
                self.state.data['rows'][key]['messages'][str(mid)][1] = msg.message or '[медиа]'
                self.state.save()
                return 'changed'
            updated = await client.edit_message(entity, mid, text, parse_mode=None)
            self.state.data['rows'][key]['messages'][str(mid)][1] = updated.message or text
            self.state.save()
            return 'saved'
        def work():
            try:
                return asyncio.run(self.with_client(change)), None
            except (errors.RPCError, ValueError) as exc:
                return None, exc
        def complete(result):
            status, exc = result
            self.update_rows(self.state.rows())
            if exc:
                explanations = {'MessageEditTimeExpiredError': tr('Telegram больше не разрешает редактировать это сообщение.'),
                                'MessageAuthorRequiredError': tr('Telegram не разрешает редактировать сообщение от этого аккаунта.'),
                                'ChatWriteForbiddenError': tr('В этом чате запрещено писать и редактировать сообщения.')}
                messagebox.showwarning(tr('Редактирование'), explanations.get(type(exc).__name__, tr('Не удалось сохранить сообщение: {}').format(type(exc).__name__)))
            elif status == 'changed':
                messagebox.showinfo(tr('Редактирование'), tr('Текст уже изменился в Telegram. Проверьте обновлённое сообщение и повторите редактирование.'))
            else:
                self.status.set(tr('Сообщение изменено в Telegram.'))
            if resume: self.scan()
        self.run(work, complete)
        self.refresh_controls()

    def retry_deletions(self):
        report = self.state.data.get('deletion_report', {})
        if not report:
            messagebox.showinfo(tr('Отчёт удаления'), tr('Удалений пока не было.'))
            return
        counts = report_counts(report)
        snapshot = retry_snapshot(report)
        description = self.report_text(counts)
        if snapshot:
            if messagebox.askyesno(tr('Отчёт удаления'), description + tr('\n\nПовторить неудачные операции?')):
                self.delete(snapshot, confirmed=True, retry=True)
        else: messagebox.showinfo(tr('Отчёт удаления'), description)

    @staticmethod
    def report_text(counts):
        return (tr('Удалено: {}\nУже отсутствуют: {}\nОшибки: {}\nОжидают: {}\nДругой автор: {}').format(counts.get('deleted', 0), counts.get('absent', 0), counts.get('failed', 0), counts.get('pending', 0), counts.get('foreign', 0)))

    def delete(self, snapshot=None, confirmed=False, retry=False, resume=False):
        if self.reaction_mode: return
        if snapshot is None:
            snapshot = self.selection_snapshot()
        if not snapshot or not self.account or self.pending_edit or self.pending_delete: return
        count = sum(map(len, snapshot.values()))
        if not confirmed and not messagebox.askyesno(tr('Удаление для всех'), tr('Безвозвратно удалить {} ваших сообщений в {} группах?').format(count, len(snapshot))): return
        if self.scanning:
            self.pending_delete = snapshot
            self.pending_retry = retry
            self.pause(manual=False)
            return
        self.delete_notice_until = 0
        self.status.set(tr('Удаление…'))
        self.activity_text.set(tr('Удаляем сообщения · затем продолжим поиск') if resume else tr('Удаляем сообщения…'))
        async def remove(client):
            return await delete_selected(client, self.state, snapshot, self.events.put, retry=retry)
        def work():
            try:
                return asyncio.run(self.with_client(remove))
            except Exception:
                return None
        def complete(counts):
            self.update_rows(self.state.rows())
            if counts is None:
                notice = tr('Удаление прервано. Проверьте результат в Telegram.')
            else:
                notice = tr('Удалено сообщений: {}').format(counts.get('deleted', 0))
                if any(counts.get(k) for k in ('failed', 'foreign', 'pending', 'absent')):
                    notice += tr(' · Подробности в «Ещё → Результаты удаления»')
            if resume and self.state.data['stage'] != 'complete' and not self.closing:
                self.scan()
                if self.scanning:
                    notice += tr(' · Поиск продолжается')
            else:
                self.activity_text.set(tr('Поиск завершён') if self.state.data['stage'] == 'complete' else tr('Поиск на паузе'))
            self.delete_notice_until = time.monotonic() + 8
            self.status.set(notice)
        self.run(work, complete)
        self.refresh_controls()

if __name__ == '__main__':
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w', encoding='utf8')
    if sys.stderr is None:
        sys.stderr = sys.stdout
    try:
        profile_handle = initialize()
    except Exception:
        if sys.platform == 'darwin':
            messagebox.showerror('Obliviate', tr('Не удалось открыть защищённый профиль. Закройте другие копии Obliviate и проверьте доступ к связке ключей macOS. Не удаляйте файлы профиля.'))
            raise SystemExit(1)
        messagebox.showerror('Obliviate', tr('Не удалось открыть защищённый профиль. Закройте другие копии Obliviate и проверьте, что вошли под тем же пользователем Windows. Не удаляйте файлы профиля.'))
        raise SystemExit(1)
    try:
        App().window.mainloop()
    finally:
        profile_handle.Close()

