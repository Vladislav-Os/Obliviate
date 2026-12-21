# Building Obliviate

Build from a fresh clone of [the repository](https://github.com/Vladislav-Os/Obliviate). Keep user profiles and Telegram sessions outside the source tree.

## Windows x64

Install Python 3.11, then run in PowerShell from the repository root.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-windows-build.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\Build-Portable.ps1
```

The build creates `release/Obliviate-Windows.zip` and a SHA-256 file. The build script checks package contents. Dependency versions are pinned in `requirements-windows-build.txt` and `requirements.txt`.

## macOS

Download the exact wheels listed in `macos/wheels.sha256` into `.build/mac-wheels`. The builder verifies each hash and uses only the listed files.

```powershell
.\.venv\Scripts\python.exe macos/build.py
```

The resulting ZIP requires Python 3.13 from python.org on macOS. Test on Apple Silicon and Intel before distributing a new build.

## Signing and verification

The current Windows executable is unsigned. Signing requires a code-signing certificate and an authorized signing process. Verify SHA-256 checksums against the release manifest. Checksums detect corruption and changes relative to the published manifest.

## Local protection

Windows uses user-scoped DPAPI. Software running as the same Windows user may be able to decrypt the profile. Protect the Windows account and device. macOS stores the encryption key in Keychain.

See [Project README](../README.md).
