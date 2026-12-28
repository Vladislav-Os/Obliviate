"""Build a universal Mac app wrapper with locked offline site packages."""
import hashlib
import io
import os
import plistlib
import stat
import struct
import sys
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from privacy_guard import inspect_blob, check_sources

MAC = ROOT/'macos'
RES = 'Obliviate.app/Contents/Resources/'
EXE = 'Obliviate.app/Contents/MacOS/Obliviate'
SOURCES = ('main', 'i18n', 'mac_storage', 'vault', 'brand', 'appearance', 'date_entry', 'deletion',
           'left_groups', 'message_tools', 'recovery', 'search', 'signin', 'ui_tg_auth',
           'paid_stars', 'reaction_search', 'stars_dialog')


def icon():
    # Repackage the original supplied icon sizes without resampling.
    parts = []
    with Image.open(ROOT/'assets/Obliviate.ico') as source:
        for tag, size in [(b'icp4',16),(b'icp5',32),(b'icp6',64),(b'ic07',128),(b'ic08',256)]:
            b = io.BytesIO()
            source.ico.getimage((size, size)).save(b, format='PNG')
            parts.append(tag + struct.pack('>I', len(b.getvalue()) + 8) + b.getvalue())
    body = b''.join(parts)
    return b'icns' + struct.pack('>I', len(body)+8) + body


def build():
    check_sources()
    target = ROOT/'release/macos/Obliviate-macOS.zip'
    target.parent.mkdir(parents=True,exist_ok=True)
    tmp = target.with_suffix('.zip.tmp')
    manifest = {}
    def add(name, data, vendor=False):
        if name in manifest or PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts or '\\' in name:
            raise ValueError('Unexpected path')
        if not vendor:
            inspect_blob(name, data, True)
        elif name.lower().endswith(('.session','.json.vault','.db','.sqlite','.log','.env','.exe','.dll','.pyd','.tmp')):
            raise ValueError('Unexpected package data')
        if name.endswith('.py'):
            compile(data, name, 'exec')
        entry = zipfile.ZipInfo(name)
        entry.create_system = 3
        mode = 0o755 if name == EXE or name.endswith(('.so','.dylib')) else 0o644
        entry.external_attr = (stat.S_IFREG | mode) << 16
        z.writestr(entry,data,compress_type=zipfile.ZIP_DEFLATED,compresslevel=5)
        manifest[name] = hashlib.sha256(data).digest()

    with zipfile.ZipFile(tmp,'w') as z:
        add('LICENSE.txt',(ROOT/'LICENSE').read_bytes())
        add('README.txt',(MAC/'README.txt').read_bytes())
        add('Obliviate.app/Contents/Info.plist',plistlib.dumps(dict(
            CFBundleExecutable='Obliviate', CFBundleName='Obliviate', CFBundleDisplayName='Obliviate',
            CFBundleIdentifier='org.obliviate.desktop', CFBundleVersion='6', CFBundleShortVersionString='0.1.5',
            CFBundleInfoDictionaryVersion='6.0', CFBundlePackageType='APPL', CFBundleIconFile='Obliviate.icns',
            LSMinimumSystemVersion='14.0', NSHighResolutionCapable=True)))
        add(EXE,(MAC/'Obliviate').read_bytes().replace(b'\r\n',b'\n'))
        add(RES+'Obliviate.icns',icon())
        add(RES+'launch.py',(MAC/'launch.py').read_bytes())
        add(RES+'app/assets/Obliviate-52.png',(ROOT/'assets/Obliviate-52.png').read_bytes())
        for module in SOURCES:
            add(RES+'app/'+module+'.py',(ROOT/(module+'.py')).read_bytes())
        for line in (MAC/'wheels.sha256').read_text('ascii').splitlines():
            digest, filename = line.split()
            raw = (ROOT/'.build/mac-wheels'/filename).read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError('Wheel checksum mismatch')
            dest = 'arm64' if filename.endswith('_arm64.whl') else 'x86_64' if filename.endswith('_x86_64.whl') else 'common'
            with zipfile.ZipFile(io.BytesIO(raw)) as wheel:
                for item in wheel.infolist():
                    if not item.is_dir():
                        add(RES+dest+'/'+item.filename,wheel.read(item),True)

    with zipfile.ZipFile(tmp) as result:
        if set(result.namelist()) != set(manifest):
            raise ValueError('Incomplete archive')
        for key, digest in manifest.items():
            if hashlib.sha256(result.read(key)).digest() != digest:
                raise ValueError('Invalid member')
        assert result.getinfo(EXE).external_attr >> 16 & stat.S_IXUSR
        assert result.read(EXE).startswith(b'#!/bin/sh\n')
        assert plistlib.loads(result.read('Obliviate.app/Contents/Info.plist'))['CFBundleExecutable']=='Obliviate'
        for arch, cpu in [('arm64',0x100000c),('x86_64',0x1000007)]:
            binaries = [name for name in manifest if name.startswith(RES+arch+'/') and name.endswith(('.so','.dylib'))]
            assert any('PIL/_imaging.' in n for n in binaries) and any('_cffi_backend' in n for n in binaries)
            for name in binaries:
                assert struct.unpack_from('<I',result.read(name),4)[0]==cpu, name
        rust=result.read(RES+'common/cryptography/hazmat/bindings/_rust.abi3.so')
        assert struct.unpack_from('>II', rust) == (0xcafebabe,2)
        assert {struct.unpack_from('>I',rust,n)[0] for n in (8,28)}=={0x100000c,0x1000007}
    os.replace(tmp,target)
    Path(str(target)+'.sha256').write_text(hashlib.sha256(target.read_bytes()).hexdigest()+'  '+target.name+'\n','ascii')
    print(len(manifest),'files checked',target.stat().st_size,'bytes')


if __name__ == '__main__':
    build()
