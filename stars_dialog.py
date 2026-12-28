"""Compact view of paid Star reactions."""
import asyncio
import tkinter as tk
from tkinter import ttk, messagebox
import webbrowser

from i18n import tr
from paid_stars import fetch_paid_reactions, hide_sender


class StarsPanel(ttk.Frame):
    def __init__(self, app, parent):
        super().__init__(parent, padding=10)
        self.app = app
        self.rows = []
        self.win = self
        frame = self
        self.checked = 0
        self.loading = False
        self.find = ttk.Button(frame, text=tr('Найти звёзды'), command=self.search, style='Primary.TButton')
        self.find.pack(anchor='w')
        self.bar = ttk.Progressbar(frame, mode='indeterminate')
        self.status = tk.StringVar(value=tr('Загрузка истории звёзд…'))
        ttk.Label(frame, textvariable=self.status, wraplength=460).pack(anchor='w', pady=(0, 6))
        panel = ttk.Frame(frame)
        panel.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(panel, columns=('date', 'amount'), show='tree headings', selectmode='browse')
        for key, label, width in [('#0', tr('Канал'), 230), ('date', tr('Дата'), 100), ('amount', tr('Звёзд'), 65)]:
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, minwidth=55, stretch=key == '#0')
        scroll = ttk.Scrollbar(panel, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        buttons = ttk.Frame(frame)
        buttons.pack(fill='x', pady=(8, 0))
        self.open_button = ttk.Button(buttons, text=tr('Открыть пост'), command=self.open_post)
        self.open_button.pack(side='left', padx=(0, 5))
        self.hide_button = ttk.Button(buttons, text=tr('Скрыть имя'), command=self.hide)
        self.hide_button.pack(side='left')
        ttk.Button(buttons, text=tr('К сообщениям'), command=self.close).pack(side='right')
        self.tree.bind('<<TreeviewSelect>>', lambda _: self.controls())
        self.tree.bind('<Double-1>', lambda _: self.open_post())
        self.controls()
        self.search()

    def search(self):
        if self.app.busy: return
        self.loading = True
        self.checked = 0
        self.status.set(tr('Загрузка истории звёзд…'))
        self.bar.pack(fill='x', after=self.find)
        self.bar.start(40)
        def tick():
            if self.loading:
                self.status.set(tr('Проверено операций: {}').format(self.checked))
                self.after(300, tick)
        self.execute(lambda client: fetch_paid_reactions(client, lambda n: setattr(self,'checked',n)), self.loaded)
        tick()

    def close(self):
        if self.app.busy:
            return
        self.app.close_stars()

    def selected(self):
        selection = self.tree.selection()
        return self.rows[int(selection[0])] if selection else None

    def controls(self):
        self.find.state(['disabled'] if self.app.busy else ['!disabled'])
        row = self.selected()
        self.open_button.state(['!disabled'] if row and row.link and not self.app.busy else ['disabled'])
        self.hide_button.state(['!disabled'] if row and row.peer and row.message_id and not self.app.busy else ['disabled'])

    def execute(self, action, done):
        def work():
            try:
                return asyncio.run(self.app.with_client(action)), None
            except Exception as exc:
                return None, type(exc).__name__
        def complete(result):
            value, error = result
            self.loading = False
            self.bar.stop()
            self.bar.pack_forget()
            self.find.configure(text=tr('Найти заново'))
            if error:
                self.status.set(tr('Ошибка: {}').format(error))
                messagebox.showwarning(tr('Звёзды'), tr('Операция не завершена'), parent=self.win)
            else:
                done(value)
            self.controls()
        self.app.run(work, complete)
        self.controls()

    def loaded(self, rows):
        self.rows = rows
        self.filter_rows()

    def filter_rows(self):
        self.tree.delete(*self.tree.get_children())
        query = self.app.filter_text.get().strip().casefold()
        for i, row in enumerate(self.rows):
            if query not in row.title.casefold(): continue
            date = row.date.astimezone().strftime('%d.%m.%Y') if row.date else '—'
            self.tree.insert('', 'end', iid=str(i), text=row.title, values=(date, str(row.amount)))
        self.status.set(tr('Проверено операций: {}').format(self.checked) + ' · ' + tr('Отправок найдено: {}').format(len(self.tree.get_children())))

    def open_post(self):
        row = self.selected()
        if row and row.link:
            webbrowser.open(row.link, new=2)

    def hide(self):
        row = self.selected()
        if not row or not row.peer or not row.message_id or self.app.busy:
            return
        if not messagebox.askyesno(tr('Скрыть имя'), tr('Скрыть имя в рейтинге отправителей этого поста? Telegram также изменит настройку видимости для будущих реакций.'), parent=self.win):
            return
        self.status.set(tr('Сохраняем настройку…'))
        def saved(ok):
            self.status.set(tr('Имя скрыто в рейтинге этого поста') if ok else tr('Настройка не изменена'))
        self.execute(lambda client: hide_sender(client, row, self.app.account.id), saved)
