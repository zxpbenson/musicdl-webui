import json
import os
import time
from flask import Blueprint, Response, jsonify, request, stream_with_context
from backend.registry import REGISTRY
from backend.services.download import _get_dl, delete_download, start_download
from backend.services.favorite import _download_key
from backend.services.local import _entry_local_path, _local_lyric_path
from backend.services.lyric import _download_lyric_text
from backend.storage import DOWNLOADS_STORE, FAVORITES


bp = Blueprint('download', __name__)


@bp.route('/api/downloads')
def api_downloads():
    '''Finished downloads that are still on disk, newest first.'''
    items = []
    for rec in DOWNLOADS_STORE.all():
        path = rec.get('path')
        if not isinstance(path, str) or not os.path.isfile(path):
            continue
        key = _download_key(rec)
        items.append({
            'download_id': rec.get('download_id'),
            'name': rec.get('name', ''),
            'album': rec.get('album', ''),
            'has_cover': rec.get('has_cover'),
            'revision': rec.get('revision', ''),
            'song_name': rec.get('song_name', ''),
            'singers': rec.get('singers', ''),
            'total': rec.get('total', 0),
            'source': rec.get('source', ''),
            'key': key,
            'favorited': FAVORITES.contains(key),
            'lyric': bool(_local_lyric_path(rec)),
            'lyric_ready': bool(_download_lyric_text(rec)),
        })
    return jsonify({'items': items})


@bp.route('/api/tracks/local', methods=['POST'])
def api_tracks_local():
    '''Which of these search tokens already have a file on disk. The page asks
    again after every download / delete so its "downloaded" marks stay true.'''
    data = request.get_json(force=True, silent=True) or {}
    tokens = data.get('tokens') or []
    local, lyric, ids = {}, {}, {}
    for token in tokens if isinstance(tokens, list) else []:
        entry = REGISTRY.get(token)
        if not entry:
            continue
        path = _entry_local_path(entry)
        local[token] = bool(path)
        if path:
            ids[token] = (DOWNLOADS_STORE.get(path) or {}).get('download_id')
        lyric[token] = bool(_local_lyric_path(entry.get('meta') or {}))
    return jsonify({'local': local, 'lyric': lyric, 'ids': ids})


@bp.route('/api/downloads/<download_id>', methods=['DELETE'])
def api_download_delete(download_id):
    result, status = delete_download(download_id)
    return jsonify(result), status



@bp.route('/api/download', methods=['POST'])
def api_download():
    data = request.get_json(force=True, silent=True) or {}
    token = data.get('token')
    result, status = start_download(token)
    return jsonify(result), status


@bp.route('/api/download/<download_id>/progress')
def api_download_progress(download_id):
    @stream_with_context
    def generate():
        yield 'retry: 10000\n\n'
        while True:
            rec = _get_dl(download_id)
            if not rec:
                yield 'event: error\ndata: {"message":"unknown download"}\n\n'
                return
            yield f'event: progress\ndata: {json.dumps(rec, ensure_ascii=False)}\n\n'
            if rec.get('status') in ('done', 'error'):
                return
            time.sleep(0.3)

    return Response(generate(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})
