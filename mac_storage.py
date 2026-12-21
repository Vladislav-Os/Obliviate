"""macOS backend. No plaintext fallback when Keychain is unavailable."""
import base64
import os
import stat
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SERVICE = 'org.obliviate.desktop'
ACCOUNT = 'local-profile-v1'
MAGIC = b'Obliviate-Mac-1\0'
_cipher = None
_store = None


def safe_file(path):
    info = path.lstat()
    if info.st_uid != os.getuid() or not (stat.S_ISDIR(info.st_mode) or
            (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise ValueError('Unsafe profile entry')


def load_key(store, existing):
    global _cipher, _store
    password = store.get_password(SERVICE, ACCOUNT)
    if password is None:
        if existing:
            raise ValueError('Missing Keychain entry for existing profile')
        password = base64.b64encode(AESGCM.generate_key(bit_length=256)).decode('ascii')
        store.set_password(SERVICE, ACCOUNT, password)
        if store.get_password(SERVICE, ACCOUNT) != password:
            raise ValueError('Keychain verification failed')
    _cipher = AESGCM(base64.b64decode(password, validate=True))
    _store = store


def clear_key():
    global _cipher, _store
    _store.delete_password(SERVICE, ACCOUNT)
    _cipher = _store = None


def protect(raw, purpose):
    nonce = os.urandom(12)
    return MAGIC + nonce + _cipher.encrypt(nonce, raw, MAGIC + purpose)


def read(path, purpose):
    safe_file(path)
    data = path.read_bytes()
    if not data.startswith(MAGIC):
        raise ValueError('Invalid Mac profile')
    start = len(MAGIC)
    return _cipher.decrypt(data[start:start+12], data[start+12:], MAGIC + purpose)


class ProfileLock:
    def __init__(self, folder):
        import fcntl
        self.fd = os.open(folder / '.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self.Close()
            raise

    def Close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def open_profile(folder):
    from keyring.backends.macOS import Keyring
    from vault import OWNED, cleanup, migrate
    os.umask(0o077)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    safe_file(folder)
    folder.chmod(0o700)
    lock = ProfileLock(folder)
    try:
        for file in folder.iterdir():
            if OWNED.fullmatch(file.name):
                safe_file(file)
                file.chmod(0o600)
        load_key(Keyring(), any(folder.glob('*.vault')))
        migrate(folder)
        cleanup(folder)
        return lock
    except BaseException:
        lock.Close()
        raise
