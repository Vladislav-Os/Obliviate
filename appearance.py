from i18n import tr
from brand import UI_FONT
from brand import paint_brand
import tkinter as tk
from tkinter import ttk
from pathlib import Path

STAGES = {
    'discover': ('Ищем чаты', None, None),
    'links': ('Обсуждения', 'linked_done', 'channels'),
    'groups': ('Группы', 'group_done', 'groups'),
    'comments': ('Каналы', 'channel_done', 'fallback'),
    'recovery': ('Повторная проверка', None, None),
    'left': ('Покинутые группы', None, None),
    'complete': ('Поиск завершён', None, None),
}


def stage_info(data):
    title, done, total = STAGES[data['stage']]
    title = tr(title)
    if total and data.get(total):
        n, size = len(data[done]), len(data[total])
        return tr('{} · {} из {}').format(title, n, size), n, size
    return title, 0, 0


class Appearance:
    def setup_style(self, folder):
        self.theme_file = Path(folder) / 'theme.txt'
        self.style = ttk.Style(self.window)
        self.style.theme_use('clam')
        try:
            dark = self.theme_file.read_text().strip() == 'dark'
        except OSError:
            dark = False
        self.dark = tk.BooleanVar(self.window, dark)
        self.menu.add_separator()
        self.menu.add_checkbutton(label=tr('Тёмная тема'), variable=self.dark, command=self.switch_theme)
        self.paint()
        self.tree.bind('<Configure>', self.fit_columns)

    def fit_columns(self, event):
        cols = ('count', 'skip') if event.width < 660*self.scale else ('count', 'first', 'last', 'skip')
        if tuple(self.tree['displaycolumns']) != cols:
            self.tree.configure(displaycolumns=cols)
        self.schedule_skip_layout()

    def switch_theme(self):
        self.paint()
        try:
            self.theme_file.write_text('dark' if self.dark.get() else 'light')
        except OSError:
            self.status.set(tr('Не удалось сохранить тему'))
        self.preview()

    def paint(self):
        dark = self.dark.get()
        bg, panel, fg, muted, line, link = (
            ('#17232f','#202f3f','#f3f7fc','#b1c2d4','#394c60','#79caff') if dark else
            ('#f2f6fa','#ffffff','#1b3144','#566d80','#d6e1eb','#08649d'))
        paint_brand(self, dark)
        self.link_color = link
        self.divider.configure(bg=bg)
        self.divider_colors = line, muted
        self.draw_divider()
        self.window.configure(bg=bg)
        s = self.style
        notice_bg, notice_fg, notice_edge = ('#423419', '#fff1c2', '#e8b84c') if dark else ('#fff3cc', '#583900', '#bd8200')
        s.configure('Notice.TFrame', background=notice_bg, bordercolor=notice_edge, borderwidth=2, relief='solid')
        s.configure('Notice.TLabel', background=notice_bg, foreground=notice_fg)
        s.configure('NoticeTitle.TLabel', background=notice_bg, foreground=notice_fg, font=(UI_FONT, 10, 'bold'))
        s.configure('.', background=bg, foreground=fg, fieldbackground=panel,
                    bordercolor=line, lightcolor=line, darkcolor=line, insertcolor=fg)
        s.configure('Treeview', background=panel, rowheight=round(25*self.scale), borderwidth=0)
        s.configure('Treeview.Heading', background=bg, foreground=muted, padding=3)
        s.map('Treeview', background=[('selected','#226ca4')], foreground=[('selected','white')])
        s.map('Treeview.Heading', background=[('active',line)])
        for name in ('TButton','TMenubutton'):
            s.configure(name, background=panel, padding=(6,4), width=0)
            s.map(name, background=[('pressed',line),('active',line)],
                  foreground=[('disabled',muted)])
        for name, base, ink, edge, hover in (
            ('Skip.TButton', '#263e54' if dark else '#edf5ff', '#c8e7ff' if dark else '#12518b',
             '#6594b9' if dark else '#6698c7', '#365875' if dark else '#d1e7ff'),
            ('Restore.TButton', '#183e38' if dark else '#e7f7f1', '#b4f5df' if dark else '#116047',
             '#52a98e' if dark else '#54a58b', '#285c50' if dark else '#c8efe0')):
            s.configure(name, background=base, foreground=ink, bordercolor=edge, lightcolor=base,
                        darkcolor=base, padding=(2, 0), borderwidth=1, font=(UI_FONT, 9))
            s.map(name, background=[('pressed', edge), ('active', hover)],
                  bordercolor=[('active', ink)], relief=[('pressed', 'sunken')])
        s.configure('Primary.TButton', background='#126ca7', foreground='white')
        s.map('Primary.TButton', background=[('active','#095788')], foreground=[('disabled','white')])
        s.configure('Delete.TButton', foreground='#ff9b99' if dark else '#ad292d')
        s.map('Delete.TButton', foreground=[('disabled',muted)])
        self.buttons[2].configure(style='Primary.TButton')
        self.buttons[3].configure(style='Delete.TButton')
        s.configure('TEntry', padding=3)
        s.map('TCombobox', fieldbackground=[('readonly',panel)], foreground=[('readonly',fg)])
        s.configure('Horizontal.TProgressbar', background='#2696cd', troughcolor=line,
                    borderwidth=0, thickness=5, lightcolor='#2696cd', darkcolor='#2696cd')
        self.details.configure(bg=panel, fg=fg, insertbackground=fg, relief='flat', padx=6, pady=3)
        self.window.option_add('*Background', bg)
        self.window.option_add('*Foreground', fg)
        self.window.option_add('*Text.background', panel)
        self.window.option_add('*Text.insertBackground', fg)
        self.menu.configure(background=panel, foreground=fg)

    def show_details(self):
        if hasattr(self, 'inspector') and self.inspector.winfo_exists():
            self.inspector.lift()
            return
        win = self.inspector = tk.Toplevel(self.window)
        win.title(tr('Ход поиска'))
        win.transient(self.window)
        content = tk.StringVar(win)
        ttk.Label(win, textvariable=content, wraplength=390, padding=14).pack(fill='both', expand=True)
        def update():
            data = self.state.data if self.state else {}
            stats = data.get('metrics', {})
            left = (tr('не удалось получить список') if data.get('left_discovery_error') else
                    tr('найдено {}').format(data['left_discovery_count']) if data.get('left_discovery_done')
                    else tr('запрос списка') if data.get('stage') == 'left' else tr('в очереди'))
            lines = [self.scan_counts(), tr('Покинутые группы и каналы · ') + left,
                     tr('Ошибок запросов · {}').format(len(data.get('errors', []))), '',
                     tr('Вызовы API и время ожидания ответов')]
            for stage, pair in stats.get('api', {}).copy().items():
                lines.append(tr('{} · {} · {:.1f} с').format(tr(STAGES[stage][0]), pair[0], pair[1] / 1000))
            lines.append(tr('Записей на диск · {} · {:.1f} с').format(stats.get('writes', 0), stats.get('disk_ms', 0) / 1000))
            content.set('\n'.join(lines + ['', *self.activity]))
            win.after(1000, update)
        update()

    def draw_divider(self, event=None):
        bar = self.divider
        x, y = bar.winfo_width()//2, bar.winfo_height()//2
        line, grip = self.divider_colors
        bar.delete('all')
        bar.create_line(0,y,2*x,y,fill=line)
        bar.create_line(x-18,y,x+18,y,fill=grip,width=3,capstyle='round')

    def layout_split(self, event=None):
        if getattr(self, 'stars_view', None):
            return
        panel = self.divider.master
        space = panel.winfo_height() - 10 - self.divider.winfo_reqheight()
        if space < 2: return
        top = max(min(space//2, round(62*self.scale)),
                  min(round(space*self.split), space-min(space//2, round(78*self.scale))))
        for row, height in ((0, top), (2, space-top)):
            widget = panel.grid_slaves(row=row)
            if widget:
                widget[0].grid_propagate(False)
                widget[0].configure(height=height, width=1)

    def drag_divider(self, event):
        panel = self.divider.master
        space = panel.winfo_height() - 10 - self.divider.winfo_reqheight()
        if space > 0:
            pos = event.y_root - panel.winfo_rooty() - 2 - self.divider.winfo_reqheight()/2
            self.split = max(.05, min(.95, pos/space))
            self.layout_split()

    def save_split(self, event):
        try:
            self.split_file.write_text(str(self.split))
        except OSError:
            self.status.set(tr('Не удалось сохранить положение разделителя'))

    def reset_split(self, event):
        self.split = .52
        self.layout_split()
