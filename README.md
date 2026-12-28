![Obliviate. Find your Telegram messages. Choose what to keep.](docs/images/cover-en.svg)

[Download for Windows and macOS](https://github.com/Vladislav-Os/Obliviate/releases/latest) · [Русская версия](README.ru.md) · [MIT license](LICENSE)

# Obliviate

Find a Telegram comment even if you no longer remember which group you posted it in. Obliviate searches your own messages in accessible groups and channel discussions. Review the results, open the originals, and decide what to keep.

The **Stars** section shows which channels received your paid reactions and lets you hide your name from a post’s public sender leaderboard.

Find and remove **likes and other emoji reactions** you left on Telegram posts and messages. **My reactions** checks accessible groups and channels in your dialog list. It skips private conversations and bots.

Next to Search, select **My reactions → Choose chat** to search one group or channel or **All chats** to scan all eligible groups and channels. **Skip** excludes the current chat from both searches. Pause, select individual reactions or all displayed reactions, then confirm with **Remove selected**. Paid Stars are separate.

## Install

| Platform | Download | Requirements |
| --- | --- | --- |
| Windows x64 | [Portable ZIP](https://github.com/Vladislav-Os/Obliviate/releases/latest/download/Obliviate-Windows.zip) | Extract the entire folder and run **Obliviate.exe**. Python is included. |
| macOS 14+ · beta | [Mac ZIP](https://github.com/Vladislav-Os/Obliviate/releases/latest/download/Obliviate-macOS.zip) | Intel or Apple Silicon. Install [Python 3.13 from python.org](https://www.python.org/downloads/macos/), extract the ZIP in Finder and move **Obliviate.app** to Applications. |

Both builds are unsigned. Windows may show a SmartScreen warning. Verify the ZIP against the release SHA256SUMS.txt and make sure it came from the official release. If you trust the file, select **More info → Run anyway**. The macOS bundle has been checked on Windows but has not been run on a Mac.

## First sign-in

1. Sign in at [my.telegram.org](https://my.telegram.org/) and open [API development tools](https://my.telegram.org/apps). Use your own API ID and API hash. The **Get API keys** guide walks you through each field.
2. Enter your credentials and sign in by phone or import your own Telethon session. Never share your keys, session file, or login codes.
3. Choose a chat to review your messages. You can change the language on the sign-in screen or under **More → Русский**. Your choice is saved locally.

[Windows instructions](README.txt) · [Mac instructions](macos/README.txt)

## Telegram may request export approval

To find groups you left, Obliviate requests a Telegram Takeout session. Telegram may send a **Data export request** to your official Telegram chat. If you started the search and recognize the device, open Telegram on your phone and tap **Allow**. Telegram may also offer a waiting period, often 24 hours. After the time shown in the message, resume the search on the same computer.

This approval lets Obliviate query accessible history. It does not delete messages. If you did not start the request, review **Settings → Devices** and terminate unfamiliar sessions.

## Search and review

Results appear as the scan runs. Pause and resume later, skip a busy group, or filter by text, date, and media type. Obliviate also checks groups you left when Telegram makes their history available.

![Search results with fictional groups](docs/images/search-en.png)

Select individual messages, preview photos, and edit messages where Telegram permits it. **Deletion is permanent.** Review the selection carefully before confirming. Forwarded copies and screenshots may remain.

![Selected messages in dark mode, using fictional data](docs/images/selection-en.png)

Both screenshots use fictional data.

Use **Stars** in the top toolbar to review outgoing paid reactions and open the original post when Telegram supplies its message ID. **Hide name** removes your public identity from that post’s sender leaderboard where Telegram permits it. Telegram also updates the default visibility for future paid reactions. Sent Stars and transaction records cannot be deleted here.

## Search coverage

- Searches your own messages in accessible groups and comments in channel discussions. It can also check channels and supergroups you left when Telegram returns them through Takeout and permits history access.
- If an admin removed or banned you, a group may still be discoverable, but Telegram can deny access to its history. Private groups and discussions may remain unverified.
- Telegram's left-channel list covers channels and supergroups. Older basic groups may be missed. Deleted messages, anonymous posts and messages sent as a channel may not be identifiable as yours.
- An inaccessible chat or thread is **unverified**. A completed scan cannot guarantee that every old comment was found. Deletion is available only when Telegram allows it.

## Privacy and limits

Obliviate connects to Telegram through its API to sign in, search, edit and delete messages at your request. The application stores credentials, sessions and search results locally. Its source contains no service that uploads these data to the developer or a third-party analytics provider. Opening a message link launches your browser at that address. Windows uses user-scoped DPAPI. Software running as the same Windows user may access protected data. Keep the account and device secure. macOS uses AES-GCM with a key stored in Keychain. Searches rely on the history Telegram allows your account to access. Private discussions, deleted posts, and API restrictions can leave gaps.

## Run from source on Windows

Use Python 3.11 with Tk and SQLite. From the repository directory in PowerShell run

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

For a portable Windows build, install the pinned build dependencies with `.\.venv\Scripts\python.exe -m pip install -r requirements-windows-build.txt`, then run `Build-Portable.ps1`. Use Python 3.11. Builds are unsigned unless a code-signing certificate is configured. Verify release downloads against SHA256SUMS.txt. The macOS builder expects the wheels listed in macos/wheels.sha256 under .build/mac-wheels.

Enable the local pre-commit check with Enable-PrivacyGuard.ps1. Keep credentials, personal screenshots, and session files out of Git.

See the [build guide](docs/building.md) for pinned dependencies, signing limitations and local data protection.

## License

Obliviate is released under the [MIT License](LICENSE). Bundled libraries retain their own licenses. This independent project is not affiliated with Telegram.
