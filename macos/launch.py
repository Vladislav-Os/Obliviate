"""Launch from the read-only macOS application bundle, without global packages."""
import platform
import runpy
from pathlib import Path
import sys

resources = Path(__file__).resolve().parent
arch = platform.machine()
if sys.platform != 'darwin' or arch not in ('arm64', 'x86_64') or sys.version_info[:2] != (3, 13):
    raise SystemExit(1)
sys.path.extend(str(resources / name) for name in ('app', arch, 'common'))
try:
    runpy.run_path(str(resources/'app'/'main.py'), run_name='__main__')
except SystemExit as exc:
    # Profile access failures already have their own explanation in the UI.
    if exc.code != 1:
        raise
