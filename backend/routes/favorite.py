import os
import time
from flask import Blueprint, jsonify, request
from backend.services.library import download_metadata
from backend.registry import REGISTRY
from backend.services.download import _get_dl
from backend.services.favorite import (
    _favorite_item,
    resolve_favorite,
)
from backend.services.local import _local_lyric_path, _local_media_path
from backend.services.track import _lyric_text
from backend.storage import FAVORITES, DOWNLOADS_STORE


bp = Blueprint('favorite', __name__)


@bp.route('/api/favorites', methods=['GET'])
def api_favorites():
    '''Metadata only, plus whether the track is already on disk. Never resolves.'''
    items = []
    for favorite in FAVORITES.all():
        item = dict(favorite)
        item['has_lyric'] = bool(_lyric_text(item.pop('lyric', '')))
        path = _local_media_path(favorite)
        item['local'] = bool(path)
        item['local_id'] = (DOWNLOADS_STORE.get(path) or {}).get('download_id')
        item['lyric'] = bool(_local_lyric_path(favorite))
        items.append(item)
    return jsonify({'items': items})


@bp.route('/api/favorites', methods=['POST'])
def api_favorite_add():
    data = request.get_json(force=True, silent=True) or {}
    previous = REGISTRY.removed(data.get('key'))
    if previous:
        item = dict(previous, added_at=int(time.time()))
        return jsonify({'ok': True, 'key': item['key'], 'added': FAVORITES.add(item)})
    if data.get('download_id'):
        rec = _get_dl(data['download_id'])
        if rec.get('status') != 'done' or not os.path.isfile(rec.get('path', '')):
            return jsonify({'ok': False, 'error': '本地文件不存在'}), 404
        item = download_metadata(rec)
        if not item:
            return jsonify({'ok': False, 'error': '未知音源'}), 400
        key = item['key']
        return jsonify({'ok': True, 'key': key, 'added': FAVORITES.add(item)})
    entry = REGISTRY.get(data.get('token') or '')
    if not entry or entry.get('song_info') is None:
        return jsonify({'ok': False, 'error': '曲目已过期，请重新搜索'}), 404
    item = _favorite_item(entry['song_info'], entry['source'])
    return jsonify({'ok': True, 'key': item['key'], 'added': FAVORITES.add(item)})


@bp.route('/api/favorites/<path:key>', methods=['DELETE'])
def api_favorite_remove(key):
    REGISTRY.remember(FAVORITES.get(key))
    return jsonify({'ok': FAVORITES.remove(key)})


@bp.route('/api/favorites/<path:key>/resolve', methods=['POST'])
def api_favorite_resolve(key):
    result = resolve_favorite(key)
    return jsonify(result), (404 if result.get('reason') == 'unknown_favorite' else 200)
