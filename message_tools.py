from i18n import tr
"""Local message classification and safe, bounded media previews."""
import io
import re
from datetime import date
from urllib.parse import urlparse
from telethon import types

KINDS = ('Текст', 'Фото', 'Видео', 'Аудио', 'Голосовое', 'Стикер', 'Файл', 'Ссылка', 'Неизвестно')


def message_kind(message):
    if getattr(message, 'photo', None): return 'Фото'
    if getattr(message, 'sticker', None): return 'Стикер'
    if getattr(message, 'voice', None): return 'Голосовое'
    if getattr(message, 'video', None) or getattr(message, 'video_note', None): return 'Видео'
    if getattr(message, 'audio', None): return 'Аудио'
    if getattr(message, 'document', None) or getattr(message, 'media', None): return 'Файл'
    if any(isinstance(e, (types.MessageEntityUrl, types.MessageEntityTextUrl))
           for e in (getattr(message, 'entities', None) or [])): return 'Ссылка'
    return 'Текст'


def legacy_kind(body):
    # Old checkpoints do not record media types, even when a caption exists.
    return 'Неизвестно'


def matches_filter(message_date, kind, start=None, end=None, selected=None):
    day = message_date.date() if hasattr(message_date, 'date') else message_date
    return ((not start or day >= start) and (not end or day <= end)
            and (not selected or kind in selected))


def parse_chat_reference(value):
    value = value.strip()
    if re.fullmatch(r'-?\d+', value): return int(value)
    if value.startswith('@'): value = value[1:]
    elif '://' in value or value.startswith('t.me/'):
        parsed = urlparse(value if '://' in value else 'https://' + value)
        if parsed.scheme not in ('https', 'http') or parsed.hostname not in ('t.me', 'www.t.me', 'telegram.me'):
            raise ValueError(tr('Используйте ссылку t.me, @username или ID.'))
        parts = [p for p in parsed.path.split('/') if p]
        if len(parts) >= 2 and parts[0] == 'c' and parts[1].isdigit():
            return int('-100' + parts[1])
        if parts and parts[0] == 's': parts = parts[1:]
        if not parts or parts[0].startswith('+') or parts[0] == 'joinchat':
            raise ValueError(tr('Ссылка-приглашение не поддерживается. Вступите в группу через Telegram при необходимости.'))
        value = parts[0]
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{3,31}', value):
        raise ValueError(tr('Используйте ссылку t.me, @username или ID.'))
    return value


def render_photo(data):
    from PIL import Image
    if not data or len(data) > 2 * 1024 * 1024:
        raise ValueError(tr('Размер изображения превышает допустимый предел.'))
    with Image.open(io.BytesIO(data)) as image:
        image.thumbnail((640, 440))
        return image.copy()


async def fetch_photo(client, peer, mid, account_id):
    message = await client.get_messages(peer, ids=mid)
    if not isinstance(message, types.Message) or message.sender_id != account_id:
        raise ValueError(tr('Сообщение недоступно.'))
    if not message.photo:
        raise ValueError(tr('В сообщении нет фотографии.'))
    # Request the smallest available thumbnail; the full image is never requested.
    data = await client.download_media(message, file=bytes, thumb=0)
    return render_photo(data)
