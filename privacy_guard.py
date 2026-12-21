"""Local checks only. Never print file contents, credentials or chat identifiers."""
import ast
import hashlib
import io
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

PRIVATE = re.compile(r'(?i)(?:^|/)(?:\.private|profiles|tdata)(?:/|$)|(?:^|/)\.env(?:$|[._~-])|(?:^|/)scan-\d+|\.(?:session|vault|sqlite3?|db|tmp|log|bak|backup|dump|key|pem|pfx|old|orig|swp)(?:$|[-._~])|~$')
SECRET = re.compile(rb"""(?ix)
    (?:api[_-]?hash|auth[_-]?key|(?:string|tg)[_-]?session|bot[_-]?token)["']?\s*[:=]\s*["']?[a-z0-9_+/=-]{24,}
    |(?<![a-f0-9])[a-f0-9]{32}(?![a-f0-9])
    |\b\d{6,13}:[a-z0-9_-]{32,}
    |-----BEGIN\ [A-Z\ ]*PRIVATE\ KEY-----
    |"(?:group_cursor|phone_code_hash|thread_cursor|deletion_report)"\s*:\s*\{
""")
ROOT = Path(__file__).resolve().parent


def inspect_blob(name, data, release=False):
    path = PurePosixPath(name.replace('\\', '/'))
    if path.is_absolute() or '..' in path.parts or ':' in name:
        raise ValueError('Unsafe path')
    if PRIVATE.search(path.as_posix()) and path.name != '.env.example':
        raise ValueError('Private filename')
    if data.startswith((b'SQLite format 3\0', b'Obliviate-DPAPI-1\0')):
        raise ValueError('Private database')
    if not release and path.suffix.lower() in ('.zip', '.7z', '.rar', '.exe', '.pyc'):
        raise ValueError('Binary distribution in source tree')
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        data = data.decode('utf-16').encode()
    # Tk 8.6 includes hexadecimal pixel data in its two stock EPS images.
    if release and path.suffix == '.eps' and hashlib.sha256(data).hexdigest() in {
        '76207d8dfde189a29dc0e76adb7eaaa606b96bc6c1c831f34d1c85b1c5b51dd3',
        '87fd9e46dbb5f2bf1529afb411182c9fb9c58e23d830c66a233af0c256bb8eff',
    }:
        return
    if b'\0' not in data[:4096] and SECRET.search(data):
        raise ValueError('Possible credential or scan data')


def check_sources():
    for f in [*ROOT.glob('*.py'), *ROOT.glob('*.ps1'), *ROOT.glob('README.*'), *ROOT.glob('tests/*.py')]:
        inspect_blob(f.name, f.read_bytes())


def check_git(staged):
    def git(*args):
        return subprocess.check_output(['git', *args])
    files = (git('diff','--cached','--name-only','-z','--diff-filter=ACMRT') if staged
             else git('ls-files','-z'))
    for raw in files.split(b'\0'):
        if not raw:
            continue
        name = os.fsdecode(raw)
        try:
            inspect_blob(name, git('show', ':' + name))
        except ValueError as exc:
            raise ValueError(f'{exc}. Review staged paths and credentials locally.') from None


def inspect_archive(path, expected):
    with zipfile.ZipFile(path) as z:
        if len(z.infolist()) != len(expected) or set(z.namelist()) != set(expected):
            raise ValueError('Unexpected archive contents')
        for name, digest in expected.items():
            data = z.read(name)
            inspect_blob(name, data, True)
            if hashlib.sha256(data).digest() != digest:
                raise ValueError('Archive content mismatch')
            if name.endswith('/base_library.zip'):
                with zipfile.ZipFile(io.BytesIO(data)) as inner:
                    for item in inner.namelist():
                        if not item.endswith('.pyc'):
                            raise ValueError('Unexpected nested file')
                        inspect_blob(item, inner.read(item), True)


def check_compiled(exe):
    # Only read the build produced locally, never arbitrary external archives.
    import marshal
    import types
    from PyInstaller.archive.readers import CArchiveReader

    def check_constants(code):
        for value in code.co_consts:
            if isinstance(value, types.CodeType):
                check_constants(value)
            elif isinstance(value, (bytes, str)):
                content = value.encode() if isinstance(value, str) else value
                if SECRET.search(content):
                    raise ValueError('Suspicious constant in compiled application')

    bundle = CArchiveReader(str(exe))
    check_constants(marshal.loads(bundle.extract('main')))
    modules = bundle.open_embedded_archive('PYZ.pyz')
    if 'vault' not in modules.toc:
        raise ValueError('Missing protected storage')
    for file in ROOT.glob('*.py'):
        if file.stem in modules.toc:
            check_constants(modules.extract(file.stem))


def package(dist):
    check_sources()
    folder = dist/'Obliviate'
    toc = ast.literal_eval((ROOT/'.build/work/Obliviate/COLLECT-00.toc').read_text('utf8'))[0]
    allowed = {'Obliviate.exe', 'README.txt', 'LICENSE.txt', 'THIRD-PARTY.txt'}
    for name, source, kind in toc:
        if kind == 'EXECUTABLE':
            continue
        path = Path(name)
        if kind == 'DATA' and path.parts[0] not in ('_tk_data','_tcl_data','tcl8','assets') and name != 'base_library.zip':
            raise ValueError('Unexpected data file in build manifest')
        if path.parts[0] == 'assets' and path.name not in ('Obliviate.ico', 'Obliviate-52.png'):
            raise ValueError('Unexpected asset')
        allowed.add('_internal/' + path.as_posix())
    files = {p.relative_to(folder).as_posix():p for p in folder.rglob('*') if p.is_file()}
    if set(files) != allowed:
        raise ValueError('Unexpected build file or missing dependency')
    check_compiled(files['Obliviate.exe'])
    archive = dist/'Obliviate-Windows.zip'
    temp = archive.with_suffix('.zip.tmp')
    expected = {}
    try:
        with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED, compresslevel=3) as z:
            for name, file in files.items():
                data = file.read_bytes()
                inspect_blob(name, data, True)
                key = 'Obliviate/' + name
                expected[key] = hashlib.sha256(data).digest()
                z.writestr(key, data)
        inspect_archive(temp, expected)
        os.replace(temp, archive)
        Path(str(archive)+'.sha256').write_text(hashlib.sha256(archive.read_bytes()).hexdigest().upper()+'\n','ascii')
        print('Verified release:', len(files), 'files')
    finally:
        temp.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['sources']:
            check_sources()
        elif sys.argv[1:] in (['staged'], ['tracked']):
            check_git(sys.argv[1] == 'staged')
        elif len(sys.argv) == 3 and sys.argv[1] == 'package':
            package(Path(sys.argv[2]))
        else:
            raise ValueError('Unknown check')
    except ValueError as e:
        raise SystemExit('Obliviate privacy guard: ' + str(e))
