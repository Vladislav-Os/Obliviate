"""Protected profile storage shared by Windows and macOS."""
import sys
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from telethon.sessions import SQLiteSession

if sys.platform == 'darwin':
    from mac_storage import MAGIC, open_profile, protect, read, safe_file, clear_key
else:
    from windows_storage import MAGIC, open_profile, protect, read, safe_file


TEMP = re.compile(r'(?:\.obliviate-[\w-]+|scan-\d+(?:-[\w-]+)?)\.tmp')
OWNED = re.compile(r'results-[0-9a-f]{64}\.vault|(?:\.env|cleaner\.session|scan-\d+\.json)(?:\.vault)?|cleaner\.session-(?:journal|wal|shm)|(?:theme|split|language)\.txt|(?:app|error|run|(?:fallback|extended)-(?:error|run))\.log')


def scan_path(folder, account):
    # Do not expose numeric Telegram IDs in directory listings.
    key = hashlib.sha256(str(account).encode('ascii')).hexdigest()
    return folder / f'results-{key}.vault'


def write(path, raw, purpose, verify=False):
    encrypted = protect(raw, purpose)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.obliviate-', suffix='.tmp', delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(encrypted)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if verify and read(tmp, purpose) != raw:
            raise ValueError('Migration verification failed')
        deadline = time.monotonic() + 60
        delay = .05
        while True:
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(delay)
                delay = min(delay * 2, 1)
    finally:
        tmp.unlink(missing_ok=True)


def session_bytes(source):
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise ValueError('Invalid SQLite session')
        db.execute('SELECT auth_key FROM sessions LIMIT 1').fetchone()
        return db.serialize()


class ProtectedSession(SQLiteSession):
    """Keep Telethon's SQLite schema and entity cache entirely in RAM."""
    def __init__(self, path=None, *, image=None):
        self.target = path
        self._image = read(path, b'session') if image is None and path and path.exists() else image
        self._deleted = False
        self._pending_save = False
        super().__init__()

    def _cursor(self):
        if self._conn is None:
            self._conn = sqlite3.connect(':memory:', check_same_thread=False)
            self._conn.execute('PRAGMA trusted_schema=OFF')
            self._conn.execute('PRAGMA temp_store=MEMORY')
            if self._image is not None:
                self._conn.deserialize(self._image)
                self._image = None
        return super()._cursor()

    def save(self):
        if self._deleted or self._conn is None:
            return
        self._pending_save |= self._conn.in_transaction
        super().save()
        if self.target and (self._pending_save or not self.target.exists()):
            write(self.target, self._conn.serialize(), b'session')
            self._pending_save = False

    def close(self):
        self.save()

    def delete(self):
        self._deleted = True
        if self.target:
            self.target.unlink(missing_ok=True)
        return True

    def cached_ids(self):
        return [r[0] for r in self._conn.execute('SELECT id FROM entities WHERE id < 0')]

    def install(self, path):
        self.save()
        write(path, self._conn.serialize(), b'session', verify=True)


def migrate(folder):
    # Validate all candidates before retiring any legacy files. A crash can
    # leave both formats. Never silently choose between differing versions.
    retired = []
    for old in [folder / '.env', folder / 'cleaner.session', *folder.glob('scan-*.json')]:
        if not old.exists() or not OWNED.fullmatch(old.name):
            continue
        safe_file(old)
        if old.name == 'cleaner.session':
            raw, purpose = session_bytes(old), b'session'
            ProtectedSession(image=raw).close()
        elif old.name == '.env':
            raw, purpose = old.read_bytes(), b'api'
            raw.decode('utf8')
        else:
            raw, purpose = old.read_bytes(), b'scan'
            if str(json.loads(raw)['account']) != old.stem[5:]:
                raise ValueError('Wrong scan owner')
        target = (scan_path(folder, old.stem[5:]) if purpose == b'scan'
                  else old.with_name(old.name + '.vault'))
        if not target.exists():
            write(target, raw, purpose, verify=True)
        if read(target, purpose) != raw:
            raise ValueError('Conflicting copies')
        retired.append(old)
    for old in retired:
        old.unlink()


def cleanup(folder, forget=False):
    for path in folder.iterdir():
        if path.name == 'app.log':  # exclusive handle, deleted on close
            continue
        if TEMP.fullmatch(path.name) or (OWNED.fullmatch(path.name) and
                (forget or path.suffix == '.log' or path.name.startswith('cleaner.session-'))):
            safe_file(path)
            path.unlink()
        # Old import code could leave a single unencrypted temporary database.
        if re.fullmatch(r'tmp[\w-]{8}', path.name) and path.is_dir():
            safe_file(path)
            for item in path.iterdir():
                if re.fullmatch(r'import\.session(?:-journal|-wal|-shm)?', item.name):
                    safe_file(item)
                    item.unlink()
            if not any(path.iterdir()):
                path.rmdir()
    if forget and sys.platform == 'darwin':
        clear_key()
