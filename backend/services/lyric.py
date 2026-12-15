import os
from backend.config import DOWNLOAD_DIR
from backend.registry import REGISTRY
from backend.services.favorite import _download_favorite
from backend.services.local import _sibling_lyric
from backend.services.track import _lyric_text


def _write_lrc(path, lyric):
    '''Write a resolved lyric as UTF-8 with one trailing newline.'''
    with open(path, 'w', encoding='utf-8') as fp:
        fp.write(lyric if lyric.endswith('\n') else lyric + '\n')


def _read_local_lyric(media_path):
    path = _sibling_lyric(media_path)
    if not path or not os.path.realpath(path).startswith(os.path.realpath(DOWNLOAD_DIR) + os.sep):
        return ''
    try:
        with open(path, encoding='utf-8-sig', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def _download_lyric_text(rec):
    '''Lyric text still reachable for a downloaded track: the search that
    produced it is cached in memory, otherwise the favourite keeps a copy.
    Only a fresh search can recover it after both are gone.'''
    key = rec.get('key') or ''
    entry = REGISTRY.get(REGISTRY.token_for(key)) if key else None
    text = _lyric_text((entry or {}).get('lyric'))
    if text:
        return text
    favorite = _download_favorite(rec)
    return _lyric_text((favorite or {}).get('lyric'))
