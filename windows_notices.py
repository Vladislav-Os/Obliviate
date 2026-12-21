"""Include the installed runtime notices in Windows packages."""
from importlib.metadata import distribution
from pathlib import Path
import sys


def build(output):
    base = Path(sys.base_prefix)
    parts = ['Obliviate | Bundled software licenses', 'Python', (base/'LICENSE.txt').read_text('utf8'),
             'Tk', (base/'tcl/tk8.6/license.terms').read_text('utf8')]
    for name in ('Telethon', 'rsa', 'pyasn1', 'pyaes', 'Pillow', 'python-dotenv', 'pywin32', 'PyInstaller'):
        dist = distribution(name)
        files = [f for f in dist.files if '.dist-info/' in str(f)
                 and f.name.lower().startswith(('license', 'copying'))]
        if not files:
            raise RuntimeError(f'Missing license for {name}')
        parts.append(f'{name} {dist.version}')
        for file in files:
            raw = dist.locate_file(file).read_bytes()
            try:
                parts.append(raw.decode('utf8'))
            except UnicodeDecodeError:
                parts.append(raw.decode('cp1252'))
    (output/'THIRD-PARTY.txt').write_text('\n\n'.join(parts), encoding='utf8')


if __name__ == '__main__':
    build(Path(sys.argv[1]))
