from io import BytesIO
import os
import requests
from flask import (
    Blueprint,
    Response,
    jsonify,
    request,
    send_file,
    send_from_directory,
    stream_with_context,
)
from backend.config import DOWNLOAD_DIR, RESULT_EXT_TO_MIME, STATIC_DIR
from backend.registry import REGISTRY
from backend.services.streetvoice import assemble, is_playlist
from backend.services.download import _get_dl
from backend.services.library import change_lyric
from backend.services.local import (
    _entry_local_path,
    _short_source,
    _sibling_lyric,
    _track_stem,
)
from backend.services.lyric import _download_lyric_text, _read_local_lyric, _write_lrc
from backend.services.track import _lyric_text


bp = Blueprint('media', __name__)


@bp.route('/')
def index():
    return send_from_directory(STATIC_DIR, 'index.html')


@bp.route('/static/<path:fname>')
def static_files(fname):
    return send_from_directory(STATIC_DIR, fname)


@bp.route('/api/stream/<token>')
def api_stream(token):
    '''Proxy the upstream audio with Range support so <audio> can seek.'''
    entry = REGISTRY.get(token)
    if not entry:
        return 'expired', 404

    local_path = _entry_local_path(entry)
    if local_path:
        ext = (str(entry.get('meta', {}).get('ext')) or 'mp3').lstrip('.').lower()
        return send_file(local_path, conditional=True,
                         mimetype=RESULT_EXT_TO_MIME.get(ext, 'application/octet-stream'))

    song = entry.get('song_info')
    if song is None:
        return 'expired', 404
    url = getattr(song, 'download_url', None)
    if not isinstance(url, str) or not url.startswith('http'):
        return 'no audio url', 404

    if is_playlist(entry):
        try:
            data = assemble(url, tuple(entry['headers'].items()))
        except Exception:
            return '街声音频加载失败', 502
        return send_file(BytesIO(data), mimetype='audio/mpeg', conditional=True)

    upstream_headers = dict(entry['headers'])
    range_header = request.headers.get('Range')
    if range_header:
        upstream_headers['Range'] = range_header

    try:
        up = requests.get(url, headers=upstream_headers, cookies=entry['cookies'],
                          stream=True, timeout=(10, 30), verify=False)
    except Exception as err:
        return f'upstream error: {err}', 502

    ext = (str(song.ext) or 'mp3').lstrip('.').lower()
    resp_headers = {
        'Content-Type': RESULT_EXT_TO_MIME.get(ext, 'application/octet-stream'),
        'Accept-Ranges': 'bytes',
        'Cache-Control': 'no-cache',
    }
    for h in ('Content-Length', 'Content-Range'):
        if h in up.headers:
            resp_headers[h] = up.headers[h]

    def generate():
        try:
            for chunk in up.iter_content(chunk_size=64 * 1024):
                if chunk:
                    yield chunk
        finally:
            up.close()

    return Response(stream_with_context(generate()), status=up.status_code,
                    headers=resp_headers)


@bp.route('/api/cover/<token>')
def api_cover(token):
    '''Proxy cover art (some hosts block hotlinking / need referer).'''
    entry = REGISTRY.get(token)
    if not entry:
        return '', 404
    url = (entry.get('meta') or {}).get('cover_url')
    if not isinstance(url, str) or not url.startswith('http'):
        return '', 404
    try:
        up = requests.get(url, headers={'User-Agent': (entry.get('headers') or {}).get('User-Agent', 'Mozilla/5.0')},
                          timeout=(10, 20), verify=False)
        return Response(up.content, status=up.status_code,
                        headers={'Content-Type': up.headers.get('Content-Type', 'image/jpeg'),
                                 'Cache-Control': 'public, max-age=86400'})
    except Exception:
        return '', 502


@bp.route('/api/lyric/<token>')
def api_lyric(token):
    entry = REGISTRY.get(token)
    if not entry:
        return jsonify({'lyric': ''})
    return jsonify({'lyric': _read_local_lyric(_entry_local_path(entry)) or entry.get('lyric') or ''})


@bp.route('/api/lyric/<token>/save', methods=['POST'])
def api_lyric_save(token):
    '''Write the resolved LRC next to where the audio goes, so a downloaded
    track and its lyric share one base name and players pick it up.'''
    entry = REGISTRY.get(token)
    if not entry:
        return jsonify({'error': '曲目已过期，请重新搜索'}), 404
    lyric = _lyric_text(entry.get('lyric'))
    if not lyric:
        return jsonify({'error': '该曲目没有歌词'}), 404
    meta = entry.get('meta') or {}
    song = entry.get('song_info')
    record = {
        'song_name': meta.get('song_name') or getattr(song, 'song_name', ''),
        'singers': meta.get('singers') or getattr(song, 'singers', ''),
    }
    directory = os.path.join(DOWNLOAD_DIR, _short_source(entry.get('source') or ''))
    os.makedirs(directory, exist_ok=True)
    audio = _entry_local_path(entry)
    stem = os.path.splitext(audio)[0] if audio else os.path.join(directory, _track_stem(record))
    path = stem + '.lrc'
    try:
        _write_lrc(path, lyric)
    except OSError as err:
        return jsonify({'error': f'保存失败：{err.strerror or err}'}), 500
    return jsonify({'ok': True, 'name': os.path.basename(path)})


@bp.route('/api/downloads/<download_id>/lyric')
def api_local_lyric(download_id):
    rec = _get_dl(download_id)
    if rec.get('status') != 'done':
        return jsonify({'lyric': ''}), 404
    return jsonify({'lyric': _read_local_lyric(rec.get('path')) or _download_lyric_text(rec)})


@bp.route('/api/downloads/<download_id>/lyric', methods=['POST'])
def api_download_lyric(download_id):
    '''Save the lyric for a downloaded track. The text is still in memory from
    the search that produced it; after a restart there is none left, so say so
    instead of writing an empty file.'''
    rec = _get_dl(download_id)
    if not rec:
        return jsonify({'error': '记录不存在'}), 404
    path = rec.get('path') or ''
    root = os.path.realpath(DOWNLOAD_DIR)
    real = os.path.realpath(path)
    if not path or not real.startswith(root + os.sep):
        return jsonify({'error': '该文件不在下载目录内'}), 400

    existing = _sibling_lyric(real)
    if existing:
        return jsonify({'ok': True, 'name': os.path.basename(existing)})

    lyric = _download_lyric_text(rec)
    if not lyric:
        return jsonify({'error': '找不到歌词，请重新搜索该曲目'}), 404
    lrc = os.path.splitext(real)[0] + '.lrc'
    try:
        _write_lrc(lrc, lyric)
    except OSError as err:
        return jsonify({'error': f'保存失败：{err.strerror or err}'}), 500
    return jsonify({'ok': True, 'name': os.path.basename(lrc)})


@bp.route('/api/file/<download_id>')
def api_file(download_id):
    rec = _get_dl(download_id)
    if not rec or rec.get('status') != 'done' or not rec.get('path'):
        return 'not ready', 404
    path = rec['path']
    # inline=1 lets <audio> play it; the default stays a download.
    inline = request.args.get('inline') == '1'
    return send_from_directory(os.path.dirname(path), os.path.basename(path),
                               as_attachment=not inline)


@bp.route('/api/tracks/lyric', methods=['POST', 'DELETE'])
def api_change_lyric():
    data = request.get_json(silent=True) or {}
    key = data.get('key')
    if not isinstance(key, str) or not key:
        return jsonify({'error': '无效曲目'}), 400
    rec = _get_dl(data['download_id']) if data.get('download_id') else None
    if data.get('download_id') and not rec:
        return jsonify({'error': '下载记录已过期'}), 404
    result, status = change_lyric(key, data.get('token'), rec, request.method == 'DELETE')
    return jsonify(result), status
