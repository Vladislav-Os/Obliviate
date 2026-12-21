import ctypes
import sys
from pathlib import Path
from PIL import Image, ImageTk

UI_FONT = 'Helvetica Neue' if sys.platform == 'darwin' else 'Segoe UI'
SYMBOL_FONT = 'Apple Symbols' if sys.platform == 'darwin' else 'Segoe UI Symbol'
ASSETS = Path(__file__).resolve().parent / 'assets'


def enable_dpi():
    if sys.platform == 'win32':
        ctypes.windll.user32.SetProcessDPIAware()


def paint_brand(app, dark):
    if hasattr(app, 'mark'):
        return
    with Image.open(ASSETS / 'Obliviate-52.png') as image:
        image.thumbnail((round(35*app.scale),)*2, Image.Resampling.LANCZOS)
        app.mark = ImageTk.PhotoImage(image, master=app.window)
    app.brand.configure(image=app.mark, compound='left')
    if sys.platform == 'win32':
        app.window.iconbitmap(default=str(ASSETS / 'Obliviate.ico'))
    else:
        app.window.iconphoto(True, app.mark)
