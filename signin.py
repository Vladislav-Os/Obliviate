import i18n
from i18n import tr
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
    for label, key in [(tr('Копировать'),'c'), (tr('Вставить'),'v'), (tr('Выделить всё'),'a')]:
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
        self.language_button = ttk.Button(self, style='Login.TButton', text=i18n.alternative(),
                                          command=app.switch_language)
        self.language_button.place(relx=1, x=-8, y=6, anchor='ne')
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
            ttk.Button(self.card, style='Login.TButton', text=tr('Открыть ') + url + ' ↗',
                       command=lambda: webbrowser.open(url)).pack(anchor='w', pady=4)

        heading = {'site': tr('Войдите на сайт Telegram'), 'apps': tr('Откройте раздел приложений'),
                   'form': tr('Заполните Create new application')}[page]
        ttk.Label(self.card, style='Login.TLabel', text=tr('Obliviate   /   Настройка Telegram'), font=(UI_FONT, 10)).pack(anchor='w')
        ttk.Label(self.card, style='Login.TLabel', text=heading, font=(UI_FONT, 13, 'bold')).pack(anchor='w', pady=4)
        if page == 'site':
            paragraph(tr('Для первого входа нужны два ключа Telegram. Получите их бесплатно в браузере. Оставьте это окно открытым.'))
            link('https://my.telegram.org/')
            paragraph(tr('1. В Your Phone Number введите свой номер с кодом страны, например +7 XXX XXX XX XX. Нажмите Next.'))
            paragraph(tr('2. В Telegram откройте служебное сообщение от Telegram. Скопируйте код целиком, включая буквы.'))
            paragraph(tr('3. На сайте вставьте код в Confirmation code и нажмите Sign In. Вернитесь сюда.'))
            primary = (tr('Я вошёл на сайт'), 'apps')
            secondary = (tr('У меня есть ключи'), 'api')
        elif page == 'apps':
            paragraph(tr('На сайте нажмите API development tools или откройте этот раздел по ссылке ниже.'))
            link('https://my.telegram.org/apps')
            paragraph(tr('Что появилось в браузере?'))
            paragraph(tr('Create new application — нужно один раз заполнить форму. Нажмите «Заполнить форму» для подсказок.'))
            paragraph(tr('App api_id и App api_hash — ключи уже готовы. Оставьте страницу открытой и нажмите «Ввести ключи».'))
            primary = (tr('Заполнить форму'), 'form')
            secondary = (tr('Ввести ключи'), 'api')
        else:
            paragraph(tr('Заполните поля на сайте. Выделите пример и нажмите {}C, чтобы скопировать его.').format(MOD))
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
                    ttk.Label(line, style='Login.TLabel', text=tr('Оставьте пустым') if label == 'URL' else tr('Выберите Desktop')).pack(side='left')
            paragraph(tr('Если Short name занят, замените последние четыре цифры. Нажмите Create application внизу формы. Оставьте страницу с ключами открытой.'))
            primary = (tr('Приложение создано'), 'api')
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
            button((tr('Назад'), 'site' if page == 'apps' else 'apps'), 'left')
        if secondary:
            button(secondary, 'left')
        first.focus_set()

    def show(self, stage, delivery=None):
        self.language_button.configure(text=i18n.alternative())
        if stage in ('code', 'password'):
            self.language_button.place_forget()
        else:
            self.language_button.place(relx=1, x=-8, y=6, anchor='ne')
            self.language_button.lift()
        if stage in ('site', 'apps', 'form'):
            return self.guide(stage)
        self.stage = stage
        for widget in self.card.winfo_children():
            widget.destroy()
        where = {'sms': tr('Проверьте SMS.'), 'email': tr('Проверьте почту.'),
                 'telegram_app': tr('Откройте служебный чат Telegram.')}.get(delivery, tr('Проверьте способ доставки в Telegram.'))
        title, hint, fields, action = {
            'api': (tr('1 из 3   ·   Подключение Telegram'),
                    tr('В App configuration скопируйте число App api_id и строку App api_hash по очереди. {}C копирует, {}V вставляет. Не передавайте ключи другим людям.').format(MOD, MOD),
                    [('App api_id', str(self.credentials[0] or '')), ('App api_hash', self.credentials[1])], tr('Далее')),
            'phone': (tr('2 из 3   ·   Номер телефона'), tr('Введите номер своего аккаунта с кодом страны. Например, +7 XXX XXX XX XX.'),
                      [(tr('Телефон'), self.phone or '+')], tr('Получить код')),
            'code': (tr('3 из 3   ·   Подтверждение входа'), where + tr(' Введите новый код для ') + self.phone + tr('. Код для сайта здесь не подойдёт.'),
                     [(tr('Код входа'), '')], tr('Войти')),
            'password': (tr('Двухэтапная проверка'), tr('Введите облачный пароль, который вы задали в Telegram.'),
                         [(tr('Пароль Telegram'), '')], tr('Войти')),
        }[stage]
        if stage == 'api' and self.source:
            title = tr('Вход по файлу сессии')
            hint = tr('Файл выбран. Введите API ID и API hash. В стандартной сессии Telethon этих данных нет. Телефон и код при действующей сессии не понадобятся.')
            action = tr('Войти')
        ttk.Label(self.card, style='Login.TLabel', text='Obliviate', font=('Georgia', 16, 'bold', 'italic')).pack(anchor='w')
        ttk.Label(self.card, style='Login.TLabel', text=title, font=(UI_FONT, 12, 'bold')).pack(anchor='w', pady=(8, 3))
        width = round(445*self.app.scale)
        ttk.Label(self.card, style='Login.TLabel', text=hint, wraplength=width).pack(anchor='w')
        if stage == 'api':
            ttk.Button(self.card, style='Login.TButton', text=tr('Открыть my.telegram.org/apps ↗'),
                       command=lambda: webbrowser.open('https://my.telegram.org/apps')).pack(anchor='w', pady=4)
        self.inputs = []
        for label, value in fields:
            line = ttk.Frame(self.card)
            line.pack(fill='x', pady=(4, 0))
            ttk.Label(line, style='Login.TLabel', text=label, width=16).pack(side='left')
            entry = ttk.Entry(line, style='Login.TEntry', show='*' if label in ('App api_hash', tr('Пароль Telegram')) else '')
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
            ttk.Button(row, style='Login.TButton', text=tr('Как получить ключи'), command=self.instructions).pack(side='left')
            ttk.Button(row, style='Login.TButton', text=tr('Отменить импорт') if self.source else tr('Импорт сессии'),
                       command=self.change_source).pack(side='left', padx=5)
        else:
            ttk.Button(row, style='Login.TButton', text=tr('Назад') if stage == 'phone' else tr('Изменить номер'),
                       command=lambda: self.show('api' if stage == 'phone' else 'phone')).pack(side='left')
        if stage == 'phone':
            ttk.Button(row, style='Login.TButton', text=tr('Импорт сессии'), command=self.app.import_session).pack(side='left', padx=6)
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
        self.note.configure(text=tr('Подключаемся к Telegram…') if busy else '')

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
                self.error(tr('Вставьте число из поля App api_id.'))
                self.inputs[0].focus_set()
                return
            if not re.fullmatch('[a-fA-F0-9]{32}', secret):
                return self.error(tr('Проверьте App api_hash. Нужны все 32 символа.'))
            self.credentials = int(value), secret
            try:
                self.app.configure_api(*self.credentials)
            except OSError:
                return self.error(tr('Не удалось сохранить настройки. Проверьте права записи.'))
            if self.source:
                return self.app.connect_session(self.source)
            self.show('phone')
            return
        if self.stage == 'phone':
            value = re.sub(r'[\s()-]', '', value)
            if not re.fullmatch(r'\+[1-9][0-9]{5,14}', value):
                return self.error(tr('Введите номер с плюсом и кодом страны.'))
            self.phone = value
        elif self.stage == 'code':
            value = ''.join(value.split())
        if not value:
            return self.error(tr('Заполните поле для входа.'))
        self.app.authenticate(self.stage, value)
