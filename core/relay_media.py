"""Validate explicit model attachments within one room's workspace."""
import json
import re
import stat
import subprocess
from pathlib import Path
from urllib.parse import unquote
from store import mask_match, redact_json

_LINK = re.compile(r'(?m)^[ \t]*MEDIA:[ \t]*(\S+)[ \t]*$|!?\[[^\]\n]*\]\(sandbox:([^\n)]+)\)')
_TEXT = {'.txt', '.md', '.csv', '.tsv', '.json'}
_MEDIA = {'.ogg': ('audio/ogg', b''), '.mp3': ('audio/mpeg', b''),
          '.wav': ('audio/x-wav', b''), '.m4a': ('audio/x-m4a', b''),
          '.mp4': ('video/mp4', b''),
          '.png': ('image/png', b'IEND\xaeB`\x82'),
           '.jpg': ('image/jpeg', b'\xff\xd9'),
           '.jpeg': ('image/jpeg', b'\xff\xd9'),
           '.webp': ('image/webp', b'')}


def mask_text(raw, suffix, secret):
    text = raw.decode('utf-8')
    if suffix != ".json" and not secret.search(text):
        return raw
    if suffix == '.json':
        obj = json.loads(text)
        safe = redact_json(obj, secret)
        if safe == obj:
            return raw
        masked = json.dumps(safe, ensure_ascii=False)
    else:
        masked = secret.sub(mask_match, text)
    data = masked.encode()
    if len(data) > 10_000_000:
        raise PermissionError('unsafe attachment')
    return data


def _check(path, root, secret, *, snapshot=False):
    if any(c in path.name for c in ('\r','\n','"','\\')):
        raise PermissionError('unsafe attachment')
    if not path.is_absolute():
        path = root / path
    if (not path.is_relative_to(root) or '..' in path.parts
            or any(part.startswith('.') for part in path.relative_to(root).parts)
            or path.resolve(strict=True) != path):
        raise PermissionError('unsafe attachment')
    info = path.stat()
    suffix = path.suffix.lower()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or not 0 < info.st_size <= 10_000_000
            or suffix not in _TEXT | _MEDIA.keys() or path.name.lower() == 'routes.json'):
        raise PermissionError('unsafe attachment')
    raw = path.read_bytes()
    if suffix in _MEDIA:
        mime, tail = _MEDIA[suffix]
        actual = subprocess.run(['/usr/bin/file', '-b', '--mime-type', '-'], input=raw,
                                capture_output=True, check=True, timeout=4).stdout.strip()
        if (actual != mime.encode() or not raw.endswith(tail)
                or (suffix == '.webp' and int.from_bytes(raw[4:8], 'little') + 8 != len(raw))):
            raise PermissionError('unsafe attachment')
        content = raw.decode('utf-8', 'replace')
    else:
        content = raw.decode('utf-8')
        if '\0' in content:
            raise PermissionError('unsafe attachment')
        if snapshot:
            raw = mask_text(raw, suffix, secret)
    if (suffix in _MEDIA and secret.search(content)) or secret.search(path.name):
        raise PermissionError('sensitive attachment')
    return raw if snapshot else str(path)


def prepare(text, root, secret):
    paths = []

    def replace(match):
        name = match[1] or unquote(match[2])
        try:
            path = _check(Path(name), Path(root), secret)
        except PermissionError as exc:
            if str(exc) == 'sensitive attachment':
                raise
            raise PermissionError('unsafe attachment') from None
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            raise PermissionError('unsafe attachment') from None
        if path not in paths:
            paths.append(path)
        if len(paths) > 5:
            raise PermissionError('unsafe attachment')
        return ''

    clean = _LINK.sub(replace, text).strip()
    if re.search(r'(?m)^\s*MEDIA:|\]\(sandbox:', clean):
        raise PermissionError('unsafe attachment')
    return clean, paths


def delivery_paths(explicit, artifacts):
    """Apply one per-reply limit, giving requested files priority."""
    return list(dict.fromkeys(str(path) for path in [*explicit, *artifacts]))[:5]
