import hashlib
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

import privacy_guard as guard


class GuardTest(unittest.TestCase):
    def test_secrets(self):
        for name, data in [('file.txt', b'api_hash=' + b'f'*32),
                           ('safe.txt', b'SQLite format 3\x00'),
                           ('plain.bin', b'Obliviate-DPAPI-1\x00'),
                           ('settings.env.bak', b''), ('scan-9.json', b''),
                           ('copy.session-journal', b''), ('cleaner.session.vault', b'')]:
            with self.assertRaises(ValueError):
                guard.inspect_blob(name, data)

    def test_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'sample.zip'
            expected = {'Obliviate/README.txt':hashlib.sha256(b'ok').digest()}
            with zipfile.ZipFile(path,'w') as z:
                z.writestr('Obliviate/README.txt', b'ok')
            guard.inspect_archive(path, expected)
            with zipfile.ZipFile(path,'a') as z:
                z.writestr('Obliviate/.env',b'')
            with self.assertRaises(ValueError):
                guard.inspect_archive(path, expected)

    def test_staged_content(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            subprocess.run(['git','init','-q'],cwd=work,check=True)
            file = work/'readme.md'
            file.write_bytes(b'API_HASH=' + b'2'*32)
            subprocess.run(['git','add','readme.md'],cwd=work,check=True)
            file.write_text('clean copy')
            cmd = [guard.sys.executable,str(guard.ROOT/'privacy_guard.py'),'staged']
            result = subprocess.run(cmd, cwd=work, capture_output=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b'Possible credential',result.stderr)
            self.assertNotIn(b'2'*32,result.stderr)
            subprocess.run(['git','add','readme.md'],cwd=work,check=True)
            subprocess.run(cmd,cwd=work,check=True)
