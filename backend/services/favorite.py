import re
import time
from backend.config import RESOLVE_TTL, SUPPORTED_SOURCES
from backend.registry import REGISTRY
from backend.services.local import _local_media_path
from backend.services.search import _gather_search
from backend.services.track import _track_meta
from backend.storage import FAVORITES


FAVORITE_FIELDS = ('key', 'source', 'source_id', 'source_label', 'song_name',
                   'singers', 'album', 'ext', 'duration', 'file_size', 'cover_url')


def _favorite_item(song_info, source):
    meta = _track_meta(song_info, source)
    item = {field: meta[field] for field in FAVORITE_FIELDS}
    item['identifier'] = str(getattr(song_info, 'identifier', '') or '')
    item['lyric'] = str(getattr(song_info, 'lyric', '') or '')
    item['added_at'] = int(time.time())
    return item


def _match_track(song_infos, favorite):
    '''The stored identifier wins; otherwise fall back to an exact name match.'''
    def norm(value):
        return re.sub(r'\s+', '', str(value or '')).lower()

    identifier = str(favorite.get('identifier') or '')
    if identifier and identifier != 'None':
        for song_info in song_infos:
            if str(getattr(song_info, 'identifier', '')) == identifier:
                return song_info
    name, singers = norm(favorite.get('song_name')), norm(favorite.get('singers'))
    for song_info in song_infos:
        if norm(getattr(song_info, 'song_name', '')) == name and \
                norm(getattr(song_info, 'singers', '')) == singers:
            return song_info
    return None


def resolve_favorite(key, online=False, metadata=None):
    '''A fresh play/download token for a favourite, or an explicit reason why not.'''
    favorite = metadata or FAVORITES.get(key) or REGISTRY.removed(key)
    if not favorite:
        return {'ok': False, 'reason': 'unknown_favorite'}

    token = REGISTRY.fresh_token(key, RESOLVE_TTL)
    if token and not online:
        live = REGISTRY.get(token) or {}
        if not live.get('local_path') or _local_media_path(favorite):
            return {'ok': True, 'token': token, 'local': bool(live.get('local_path'))}

    local_path = _local_media_path(favorite)
    if local_path and not online:
        token = REGISTRY.add(None, favorite.get('source_id'), local_path=local_path,
                             meta=favorite, key=key)
        return {'ok': True, 'token': token, 'local': True}

    source = favorite.get('source_id')
    if source not in SUPPORTED_SOURCES:
        return {'ok': False, 'reason': 'source_down'}
    keyword = f"{favorite.get('song_name') or ''} {favorite.get('singers') or ''}".strip()
    if not keyword:
        return {'ok': False, 'reason': 'not_found'}
    try:
        found = _match_track(_gather_search(source, keyword), favorite)
    except Exception:
        return {'ok': False, 'reason': 'source_down'}
    if found is None:
        return {'ok': False, 'reason': 'not_found'}
    token = REGISTRY.add(found, source, key=key)
    return {'ok': True, 'token': token, 'local': False}


def _norm_text(value):
    return re.sub(r'\s+', '', str(value or '')).lower()


def _download_favorite(rec):
    '''The favourite this downloaded file belongs to, if any.

    Records written by run_download carry the track key, which is exact.
    Backfilled and hand-copied files have none, so they fall back to an exact
    name + singers match (same rule _match_track uses when re-searching).'''
    key = rec.get('key') or 'local:' + rec['download_id']
    if rec.get('key') or FAVORITES.contains(key):
        return FAVORITES.get(key)
    name, singers = _norm_text(rec.get('song_name')), _norm_text(rec.get('singers'))
    if not name:
        return None
    for favorite in FAVORITES.all():
        if favorite.get('source') != rec.get('source') or favorite.get('local_filename'):
            continue
        if _norm_text(favorite.get('song_name')) == name and \
                _norm_text(favorite.get('singers')) == singers:
            return favorite
    return None


def _download_key(rec):
    if rec.get('key'):
        return rec['key']
    favorite = _download_favorite(rec)
    return favorite['key'] if favorite else 'local:' + rec['download_id']
