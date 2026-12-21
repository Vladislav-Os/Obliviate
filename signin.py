from brand import UI_FONT
import sys

MOD = "⌘" if sys.platform == "darwin" else "Ctrl+"
import re
import webbrowser
import tkinter as tk
from tkinter import ttk


def bind_api_clipboard(entry):
    """Use the selected underlying text even when the hash is masked."""
    def edit(action):
        if entry.instate(['disabled']):
            return 'break'
        if action == 'a':
            entry.selection_range(0, 'end')
            entry.icursor('end')
            return 'break'
        start = end = entry.index('insert')
        if entry.selection_present():
            start, end = entry.index('sel.first'), entry.index('sel.last')
        try:
            if action in ('c', 'x'):
                if start == end:
                    return 'break'
                value = entry.get()[start:end]
                entry.clipboard_clear()
                entry.clipboard_append(value)
                if action == 'c':
                    return 'break'
                value = ''
            else:
                value = entry.clipboard_get().strip()
                if not value:
                    return 'break'
        except tk.TclError:
            return 'break'
        entry.delete(start, end)
        entry.insert(start, value)
        entry.icursor(start + len(value))
        entry.selection_clear()
        entry.xview('insert')
        return 'break'

    def shortcut(event):
        # Windows virtual keys are stable across English and Russian layouts.
        action = {65:'a', 67:'c', 86:'v', 88:'x'}.get(event.keycode)
        if action:
            return edit(action)

    if sys.platform == 'win32':
        entry.bind('<Control-KeyPress>', shortcut)
    for action, name in [('a','SelectAll'), ('c','Copy'), ('x','Cut'), ('v','Paste')]:
        handler = lambda event, key=action: edit(key)
        entry.bind(f'<<{name}>>', handler)
        if sys.platform == 'darwin':
            entry.bind(f'<Command-{action}>', handler)
    menu = tk.Menu(entry, tearoff=False)
    for label, key in [('Копировать','c'), ('Вставить','v'), ('Выделить всё','a')]:
        menu.add_command(label=label, accelerator=MOD + key.upper(), command=lambda k=key: edit(k))

    def popup(event):
        entry.focus_set()
        menu.entryconfigure(0, state='normal' if entry.selection_present() else 'disabled')
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return 'break'

    entry.bind('<Button-3>', popup)
    if sys.platform == 'darwin':
        entry.bind('<Button-2>', popup)
        entry.bind('<Control-Button-1>', popup)
    return shortcut


class SignIn(ttk.Frame):
    def __init__(self, app, credentials):
        super().__init__(app.window)
        self.app = app
        self.credentials = credentials
        for base in ('TLabel', 'TEntry', 'TButton', 'Primary.TButton'):
            app.style.configure('Login.' + base, font=(UI_FONT, -round(13*app.scale)))
        self.phone = ''
        self.source = None
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.card = ttk.Frame(self)
        self.card.place(relx=.5, rely=.5, anchor='center', width=round(450*app.scale))

    def remember(self):
        self.credentials = tuple(w.get() for w in self.inputs)

    def change_source(self):
        self.remember()
        if self.source:
            self.source = None
            self.show('api')
        else:
            self.app.import_session()

    def instructions(self):
        self.remember()
        self.show('site')

    def guide(self, page):
        self.stage = page
        for widget in self.card.winfo_children():
            widget.destroy()
        width = round(445*self.app.scale)

        def paragraph(text):
            ttk.Label(self.card, style='Login.TLabel', text=text, wraplength=width, justify='left').pack(anchor='w', pady=3)

        def link(url):
            ttk.Button(self.card, style='Login.TButton', text='Открыть ' + url + ' ↗',
                       command=lambda: webbrowser.open(url)).pack(anchor='w', pady=4)

        heading = {'site': 'Войдите на сайт Telegram', 'apps': 'Откройте раздел приложений',
                   'form': 'Заполните Create new application'}[page]
        ttk.Label(self.card, style='Login.TLabel', text='Obliviate   /   Настройка Telegram', font=(UI_FONT, 10)).pack(anchor='w')
        ttk.Label(self.card, style='Login.TLabel', text=heading, font=(UI_FONT, 13, 'bold')).pack(anchor='w', pady=4)
        if page == 'site':
            paragraph('Для первого входа нужны два ключа Telegram. Получите их бесплатно в браузере. Оставьте это окно открытым.')
            link('https://my.telegram.org/')
            paragraph('1. В Your Phone Number введите свой номер с кодом страны, например +7 XXX XXX XX XX. Нажмите Next.')
            paragraph('2. В Telegram откройте служебное сообщение от Telegram. Скопируйте код целиком, включая буквы.')
            paragraph('3. На сайте вставьте код в Confirmation code и нажмите Sign In. Вернитесь сюда.')
            primary = ('Я вошёл на сайт', 'apps')
            secondary = ('У меня есть ключи', 'api')
        elif page == 'apps':
            paragraph('На сайте нажмите API development tools или откройте этот раздел по ссылке ниже.')
            link('https://my.telegram.org/apps')
            paragraph('Что появилось в браузере?')
            paragraph('Create new application — нужно один раз заполнить форму. Нажмите «Заполнить форму» для подсказок.')
            paragraph('App api_id и App api_hash — ключи уже готовы. Оставьте страницу открытой и нажмите «Ввести ключи».')
            primary = ('Заполнить форму', 'form')
            secondary = ('Ввести ключи', 'api')
        else:
            paragraph(f'Заполните поля на сайте. Выделите пример и нажмите {MOD}C, чтобы скопировать его.')
            for label, text in [('App title', 'My Obliviate Desktop'), ('Short name', 'MyObliviate4826'),
                                ('URL', ''), ('Platform', ''), ('Description', 'Personal tool to find my own messages')]:
                line = ttk.Frame(self.card)
                line.pack(fill='x', pady=2)
                ttk.Label(line, style='Login.TLabel', text=label, width=14).pack(side='left')
                if text:
                    value = ttk.Entry(line, style='Login.TEntry')
                    value.insert(0, text)
                    value.state(['readonly'])
                    value.pack(fill='x', expand=True)
                else:
                    ttk.Label(line, style='Login.TLabel', text='Оставьте пустым' if label == 'URL' else 'Выберите Desktop').pack(side='left')
            paragraph('Если Short name занят, замените последние четыре цифры. Нажмите Create application внизу формы. Оставьте страницу с ключами открытой.')
            primary = ('Приложение создано', 'api')
            secondary = None
        row = ttk.Frame(self.card)
        row.pack(fill='x', pady=(6, 0))
        def button(pair, side, style='TButton'):
            label, target = pair
            item = ttk.Button(row, text=label, style="Login." + style, command=lambda: self.show(target))
            item.pack(side=side, padx=2)
            return item
        first = button(primary, 'right', 'Primary.TButton')
        if page != 'site':
            button(('Назад', 'site' if page == 'apps' else 'apps'), 'left')
        if secondary:
            button(secondary, 'left')
        first.focus_set()

    def show(self, stage, delivery=None):
        if stage in ('site', 'apps', 'form'):
            return self.guide(stage)
        self.stage = stage
        for widget in self.card.winfo_children():
            widget.destroy()
        where = {'sms': 'Проверьте SMS.', 'email': 'Проверьте почту.',
                 'telegram_app': 'Откройте служебный чат Telegram.'}.get(delivery, 'Проверьте способ доставки в Telegram.')
        title, hint, fields, action = {
            'api': ('1 из 3   ·   Подключение Telegram',
                    f'В App configuration скопируйте число App api_id и строку App api_hash по очереди. {MOD}C копирует, {MOD}V вставляет. Не передавайте ключи другим людям.',
                    [('App api_id', str(self.credentials[0] or '')), ('App api_hash', self.credentials[1])], 'Далее'),
            'phone': ('2 из 3   ·   Номер телефона', 'Введите номер своего аккаунта с кодом страны. Например, +7 XXX XXX XX XX.',
                      [('Телефон', self.phone or '+')], 'Получить код'),
            'code': ('3 из 3   ·   Подтверждение входа', where + ' Введите новый код для ' + self.phone + '. Код для сайта здесь не подойдёт.',
                     [('Код входа', '')], 'Войти'),
            'password': ('Двухэтапная проверка', 'Введите облачный пароль, который вы задали в Telegram.',
                         [('Пароль Telegram', '')], 'Войти'),
        }[stage]
        if stage == 'api' and self.source:
            title = 'Вход по файлу сессии'
            hint = 'Файл выбран. Введите API ID и API hash. В стандартной сессии Telethon этих данных нет. Телефон и код при действующей сессии не понадобятся.'
            action = 'Войти'
        ttk.Label(self.card, style='Login.TLabel', text='Obliviate', font=('Georgia', 16, 'bold', 'italic')).pack(anchor='w')
        ttk.Label(self.card, style='Login.TLabel', text=title, font=(UI_FONT, 12, 'bold')).pack(anchor='w', pady=(8, 3))
        width = round(445*self.app.scale)
        ttk.Label(self.card, style='Login.TLabel', text=hint, wraplength=width).pack(anchor='w')
        if stage == 'api':
            ttk.Button(self.card, style='Login.TButton', text='Открыть my.telegram.org/apps ↗',
                       command=lambda: webbrowser.open('https://my.telegram.org/apps')).pack(anchor='w', pady=4)
        self.inputs = []
        for label, value in fields:
            line = ttk.Frame(self.card)
            line.pack(fill='x', pady=(4, 0))
            ttk.Label(line, style='Login.TLabel', text=label, width=16).pack(side='left')
            entry = ttk.Entry(line, style='Login.TEntry', show='*' if label in ('App api_hash', 'Пароль Telegram') else '')
            entry.insert(0, value)
            entry.pack(fill='x', expand=True)
            if stage == 'api':
                bind_api_clipboard(entry)
            entry.bind('<Return>', self.enter)
            self.inputs.append(entry)
        self.note = ttk.Label(self.card, style='Login.TLabel', text='', wraplength=width)
        self.note.pack(anchor='w', pady=4)
        row = ttk.Frame(self.card)
        row.pack(fill='x')
        ttk.Button(row, text=action, style='Login.Primary.TButton', command=self.submit).pack(side='right')
        if stage == 'api':
            ttk.Button(row, style='Login.TButton', text='Как получить ключи', command=self.instructions).pack(side='left')
            ttk.Button(row, style='Login.TButton', text='Отменить импорт' if self.source else 'Импорт сессии',
                       command=self.change_source).pack(side='left', padx=5)
        else:
            ttk.Button(row, style='Login.TButton', text='Назад' if stage == 'phone' else 'Изменить номер',
                       command=lambda: self.show('api' if stage == 'phone' else 'phone')).pack(side='left')
        if stage == 'phone':
            ttk.Button(row, style='Login.TButton', text='Импорт сессии', command=self.app.import_session).pack(side='left', padx=6)
        self.inputs[0].focus_set()
        # Keep keyboard navigation inside the sign-in form.
        first, last = self.inputs[0], row.winfo_children()[-1]
        last.bind('<Tab>', lambda _: first.focus_set() or 'break')
        first.bind('<Shift-Tab>', lambda _: last.focus_set() or 'break')

    def enter(self, event):
        if len(self.inputs) == 2 and event.widget == self.inputs[0]:
            self.inputs[1].focus_set()
        else:
            self.submit()
        return 'break'

    def pending(self, busy):
        for child in self.card.winfo_children():
            for w in [child, *child.winfo_children()]:
                if isinstance(w, (ttk.Entry, ttk.Button)):
                    w.state(['disabled' if busy else '!disabled'])
        self.note.configure(text='Подключаемся к Telegram…' if busy else '')

    def error(self, text):
        self.note.configure(text=text, foreground='#ffaaaa' if self.app.dark.get() else '#a52723')
        self.inputs[-1].focus_set()

    def submit(self):
        if self.app.busy:
            return
        value = self.inputs[0].get()
        if self.stage == 'api':
            secret = self.inputs[1].get().strip()
            if not re.fullmatch('[0-9]{1,10}', value.strip()) or not 0 < int(value) < 2**31:
                self.error('Вставьте число из поля App api_id.')
                self.inputs[0].focus_set()
                return
            if not re.fullmatch('[a-fA-F0-9]{32}', secret):
                return self.error('Проверьте App api_hash. Нужны все 32 символа.')
            self.credentials = int(value), secret
            try:
                self.app.configure_api(*self.credentials)
            except OSError:
                return self.error('Не удалось сохранить настройки. Проверьте права записи.')
            if self.source:
                return self.app.connect_session(self.source)
            self.show('phone')
            return
        if self.stage == 'phone':
            value = re.sub(r'[\s()-]', '', value)
            if not re.fullmatch(r'\+[1-9][0-9]{5,14}', value):
                return self.error('Введите номер с плюсом и кодом страны.')
            self.phone = value
        elif self.stage == 'code':
            value = ''.join(value.split())
        if not value:
            return self.error('Заполните поле для входа.')
        self.app.authenticate(self.stage, value)
