from contextlib import closing
import win32api
import win32con
import win32crypt
import win32file
import win32security as security

MAGIC = b'Obliviate-DPAPI-1\0'

def safe_file(path):
    info = path.lstat()
    if info.st_file_attributes & win32con.FILE_ATTRIBUTE_REPARSE_POINT or (path.is_file() and info.st_nlink != 1):
        raise ValueError('Unsafe profile entry')


def restrict(path):
    safe_file(path)
    with closing(security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)) as token:
        user = security.GetTokenInformation(token, security.TokenUser)[0]
    acl = security.ACL()
    # FILE_ALL_ACCESS for the token owner and SYSTEM, inherited by children.
    for sid in (user, security.CreateWellKnownSid(security.WinLocalSystemSid, None)):
        acl.AddAccessAllowedAceEx(security.ACL_REVISION, 3 if path.is_dir() else 0,
                                  0x1F01FF, sid)
    sd = security.SECURITY_DESCRIPTOR()
    sd.SetSecurityDescriptorDacl(True, acl, False)
    sd.SetSecurityDescriptorControl(security.SE_DACL_PROTECTED, security.SE_DACL_PROTECTED)
    security.SetFileSecurity(str(path), security.DACL_SECURITY_INFORMATION, sd)


def protect(raw, purpose):
    return MAGIC + win32crypt.CryptProtectData(raw, 'Obliviate', purpose, None, None, 1)


def read(path, purpose):
    safe_file(path)
    data = path.read_bytes()
    if not data.startswith(MAGIC):
        raise ValueError('Invalid protected file')
    return win32crypt.CryptUnprotectData(data[len(MAGIC):], purpose, None, None, 1)[1]


def open_profile(folder):
    from vault import OWNED, migrate, cleanup
    folder.mkdir(parents=True, exist_ok=True)
    safe_file(folder)
    lock = folder / 'app.log'
    if lock.exists():
        safe_file(lock)
    # Earlier Windows builds hold app.log open while doing a search.
    handle = win32file.CreateFile(str(lock), win32con.GENERIC_WRITE | win32con.DELETE, 0,
                                  None, win32con.OPEN_ALWAYS, win32con.FILE_FLAG_DELETE_ON_CLOSE, None)
    try:
        restrict(folder)
        for file in folder.iterdir():
            if file != lock and OWNED.fullmatch(file.name):
                restrict(file)
        migrate(folder)
        cleanup(folder)
        return handle
    except BaseException:
        handle.Close()
        raise


