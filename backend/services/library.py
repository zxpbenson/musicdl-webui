"""Server-side metadata for actions on rows retained until the next page load."""
import os
import time

from backend.config import DOWNLOAD_DIR, SUPPORTED_SOURCES
from backend.registry import REGISTRY
from backend.services.favorite import FAVORITE_FIELDS, _download_key, resolve_favorite
from backend.services.lyric import _download_lyric_text, _read_local_lyric, _write_lrc
from backend.services.local import _track_stem
from backend.services.track import _lyric_text
from backend.storage import FAVORITES


def download_metadata(rec):
    source = next((sid for sid, info in SUPPORTED_SOURCES.items()
                   if info['short'] == rec.get('source')), None)
    if not source:
        return None
    key = _download_key(rec)
    item = {field: rec.get(field, '') for field in FAVORITE_FIELDS}
    item.update(key=key, source_id=source, source_label=SUPPORTED_SOURCES[source]['label'],
                identifier=key.partition(':')[2] if rec.get('key') and not key.startswith('local:') else '',
                local_filename=os.path.basename(rec['path']),
                ext=os.path.splitext(rec['path'])[1].lstrip('.').lower(),
                lyric=_read_local_lyric(rec['path']) or _download_lyric_text(rec),
                added_at=int(time.time()))
    return item


def track_metadata(key, token=None):
    entry = REGISTRY.get(token or REGISTRY.token_for(key))
    if entry and entry['key'] == key:
        return dict(entry['meta'], lyric=entry['lyric'])
    return FAVORITES.get(key) or REGISTRY.removed(key)


def change_lyric(key, token, download, delete):
    """Resolve the file on the server. Never accept a path from the browser."""
    if download:
        if download.get('status') != 'done':
            return {'error': '下载尚未完成'}, 409
        item = download_metadata(download)
    else:
        item = REGISTRY.removed(key) or track_metadata(key, token)
    if not item or item.get('source_id') not in SUPPORTED_SOURCES:
        return {'error': '曲目已过期，请重新搜索'}, 404

    directory = os.path.join(DOWNLOAD_DIR, SUPPORTED_SOURCES[item['source_id']]['short'])
    filename = item.get('local_filename')
    stem = os.path.splitext(os.path.basename(filename))[0] if filename else _track_stem(item)
    path = os.path.join(directory, stem + '.lrc')
    if os.path.islink(path) or not os.path.realpath(path).startswith(os.path.realpath(DOWNLOAD_DIR) + os.sep):
        return {'error': '歌词路径无效'}, 400
    try:
        if delete:
            if os.path.isfile(path):
                with open(path, encoding='utf-8-sig', errors='replace') as f:
                    text = f.read()
                os.remove(path)
                REGISTRY.remember_lyric(key, text)
        elif not os.path.exists(path):
            text = REGISTRY.saved_lyric(key) or _lyric_text(item.get('lyric'))
            if not text:
                result = resolve_favorite(key, online=True, metadata=item)
                live = REGISTRY.get(result.get('token')) or {}
                text = live.get('lyric')
            if not text:
                return {'error': '无法获取歌词，请重新搜索'}, 404
            os.makedirs(directory, exist_ok=True)
            _write_lrc(path, text)
    except OSError as err:
        return {'error': err.strerror or '歌词操作失败'}, 500
    return {'ok': True, 'name': os.path.basename(path)}, 200
