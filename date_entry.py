from i18n import tr
"""Compact date entry with a fixed DD.MM.YYYY mask."""
import re
import sys
from datetime import date
import tkinter as tk
from tkinter import ttk

MASK = '__.__.____'
SLOTS = (0, 1, 3, 4, 6, 7, 8, 9)


def default_period(today=None):
    today = today or date.today()
    try:
        previous = today.replace(year=today.year - 1)
    except ValueError:
        previous = today.replace(year=today.year - 1, day=28)
    return previous, today


def display_date(value):
    return value.strftime('%d.%m.%Y') if value else MASK


def parse_date(value):
    value = value.strip()
    if not value or value == MASK: return None
    if not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', value):
        raise ValueError(tr('Введите дату целиком.'))
    day, month, year = map(int, value.split('.'))
    return date(year, month, day)


class DateEntry(ttk.Entry):
    def __init__(self, parent, value=None, **kwargs):
        self.value = tk.StringVar(parent, value=display_date(value))
        super().__init__(parent, textvariable=self.value, width=12, **kwargs)
        self.bind('<KeyPress>', self.on_key)
        self.bind('<<Paste>>', self.paste)
        self.bind('<<Cut>>', self.cut)
        self.bind('<FocusIn>', lambda _: self.after_idle(self.place_cursor))
        self.bind('<ButtonRelease-1>', lambda _: self.after_idle(self.place_cursor))

    def place_cursor(self):
        if self.winfo_exists() and not self.selection_present():
            pos = self.index('insert')
            self.icursor(next((slot for slot in SLOTS if slot >= pos), 10))

    def selected_range(self):
        if self.selection_present(): return self.index('sel.first'), self.index('sel.last')
        pos = self.index('insert')
        return pos, pos

    def replace(self, text='', backward=False):
        chars = list(self.value.get())
        start, end = self.selected_range()
        for slot in SLOTS:
            if start <= slot < end: chars[slot] = '_'
        if not text and start == end:
            candidates = [slot for slot in SLOTS if slot < start] if backward else [slot for slot in SLOTS if slot >= start]
            if candidates:
                slot = candidates[-1] if backward else candidates[0]
                chars[slot] = '_'
                start = slot
        pos = start
        for digit in text:
            slot = next((s for s in SLOTS if s >= pos), None)
            if slot is None: break
            chars[slot] = digit
            pos = slot + 1
        self.value.set(''.join(chars))
        self.selection_clear()
        self.icursor(next((s for s in SLOTS if s >= pos), 10))

    def on_key(self, event):
        if event.state & (0xC if sys.platform == 'darwin' else 0x4):
            if event.keysym.lower() == 'a':
                self.selection_range(0, 'end')
                self.icursor('end')
                return 'break'
            return None
        if event.keysym in ('BackSpace', 'Delete'):
            self.replace(backward=event.keysym == 'BackSpace')
            return 'break'
        if event.char and event.char in '0123456789':
            self.replace(event.char)
            return 'break'
        if event.char and event.char in './':
            pos = self.index('insert')
            self.icursor(next((s for s in SLOTS if s > pos), 10))
            return 'break'
        if event.keysym in ('Tab', 'ISO_Left_Tab', 'Left', 'Right', 'Home', 'End', 'Return', 'Escape'):
            return None
        return 'break'

    def paste(self, _=None):
        try: value = self.clipboard_get().strip()
        except tk.TclError: return 'break'
        match = re.fullmatch(r'(\d{2})[./-](\d{2})[./-](\d{4})', value)
        if match:
            value = ''.join(match.groups())
        elif re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            value = value[8:10] + value[5:7] + value[:4]
        if re.fullmatch(r'\d{8}', value):
            self.selection_range(0, 'end')
            self.replace(value)
        return 'break'

    def cut(self, _=None):
        if self.selection_present():
            self.clipboard_clear()
            self.clipboard_append(self.selection_get())
            self.replace()
        return 'break'
