from contextlib import contextmanager
import hashlib
import logging
import os
import requests
import threading
import time
import uuid
from backend.config import DOWNLOAD_DIR, RESULT_EXT_TO_MIME, SUPPORTED_SOURCES
from backend.registry import REGISTRY
from backend.services.streetvoice import assemble, is_playlist
from backend.services.local import _short_source, _track_stem, _entry_local_path
from backend.services.library import download_metadata
from backend.services.track import _track_meta
from backend.storage import DOWNLOADS_STORE


DOWNLOADS = {}
DL_LOCK = threading.Lock()
LIBRARY_LOCK = threading.RLock()
# track key -> download_id, so a double click reuses the running download
# instead of writing the same file twice
_INFLIGHT_DOWNLOADS = {}
_INFLIGHT_LOCK = threading.Lock()


def _backfill_downloads():
    '''Record files that were never downloaded through this app -- everything
    already sitting in the music folder, or added by hand. Idempotent, so it
    runs at startup and the drawer lists the folder as it actually is.'''
    known = {rec.get('path') for rec in DOWNLOADS_STORE.all()}
    for source, info in SUPPORTED_SOURCES.items():
        directory = os.path.join(DOWNLOAD_DIR, info['short'])
        if not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            path = os.path.join(directory, name)
            ext = os.path.splitext(name)[1].lower().lstrip('.')
            if ext not in RESULT_EXT_TO_MIME or path in known:
                continue
            try:
                size, mtime = os.path.getsize(path), os.path.getmtime(path)
            except OSError:
                continue
            if size <= 0:
                continue
            title, _, singers = os.path.splitext(name)[0].partition(' - ')
            DOWNLOADS_STORE.put({
                'path': path,
                'download_id': 'local-' + hashlib.md5(path.encode('utf-8')).hexdigest()[:16],
                'name': name, 'song_name': title, 'singers': singers,
                'total': size, 'source': info['short'], 'status': 'done',
                'added_at': int(mtime),
            })


def run_download(download_id, token):
    '''Run a download, and release its in-flight slot however it ends.'''
    key = (REGISTRY.get(token) or {}).get('key') or ''
    try:
        _run_download(download_id, token)
    except Exception as err:
        _set_dl(download_id, status='error', message=str(err))
    finally:
        if key:
            with _INFLIGHT_LOCK:
                _INFLIGHT_DOWNLOADS.pop(key, None)


@contextmanager
def _audio_chunks(entry, url, song):
    if is_playlist(entry):
        audio = assemble(url, tuple(entry['headers'].items()))
        yield len(audio), (audio,)
        return
    with requests.get(url, headers=entry['headers'], cookies=entry['cookies'],
                      stream=True, timeout=(10, 30), verify=False) as resp:
        resp.raise_for_status()
        total = int(float(resp.headers.get('Content-Length', 0) or 0))
        if total <= 0:
            total = int(getattr(song, 'file_size_bytes', 0) or 0)
        yield total, resp.iter_content(chunk_size=256 * 1024)


def _run_download(download_id, token):
    entry = REGISTRY.get(token)
    if not entry:
        _set_dl(download_id, status='error', message='曲目已过期，请重新搜索')
        return
    song = entry['song_info']
    url = getattr(song, 'download_url', None)
    if not isinstance(url, str) or not url.startswith('http'):
        _set_dl(download_id, status='error', message='该曲目没有可用的下载地址')
        return

    source = entry['source']
    short = _short_source(source)
    sub = os.path.join(DOWNLOAD_DIR, short)
    os.makedirs(sub, exist_ok=True)
    # the same names _track_meta reports, so a later lyric save, a favourite
    # and this file all agree on one base name
    meta = entry.get('meta') or _track_meta(song, source)
    ext = (meta.get('ext') or 'mp3').lstrip('.')
    fname = f"{_track_stem(meta)}.{ext}"
    previous = REGISTRY.removed(entry['key'])
    if previous and previous.get('local_filename') and previous.get('source_id') == source:
        stem = os.path.splitext(os.path.basename(previous['local_filename']))[0]
        fname = f'{stem}.{ext}'
    path = os.path.join(sub, fname)

    with _audio_chunks(entry, url, song) as (total, chunks):
        _set_dl(download_id, status='downloading', total=total, downloaded=0,
                name=fname, path=path)
        done = 0
        last = time.time()
        last_bytes = 0
        tmp = path + '.' + download_id + '.part'
        with open(tmp, 'wb') as fp:
            for chunk in chunks:
                if not chunk:
                    continue
                fp.write(chunk)
                done += len(chunk)
                now = time.time()
                if now - last >= 0.25:
                    speed = (done - last_bytes) / (now - last)
                    _set_dl(download_id, downloaded=done, total=total, speed=speed)
                    last, last_bytes = now, done
        has_cover = False
        try:
            from backend.services.tags import tag_download
            has_cover = tag_download(tmp, meta, entry['headers'])
        except Exception as error:
            logging.info('Keeping original audio without automatic tag changes: %s', error)
        done = os.path.getsize(tmp)
        with LIBRARY_LOCK:
            if os.path.lexists(path):
                os.remove(tmp)
                raise FileExistsError('同名文件已存在，未覆盖')
            os.replace(tmp, path)
        record = {
            'path': path, 'download_id': download_id, 'name': fname,
            'key': meta.get('key', ''),
            'song_name': meta.get('song_name') or str(getattr(song, 'song_name', '')),
            'singers': meta.get('singers') or str(getattr(song, 'singers', '')),
            'album': meta.get('album', ''), 'has_cover': has_cover,
            'total': done, 'source': short, 'status': 'done',
            'added_at': int(time.time()),
        }
        DOWNLOADS_STORE.put(record)
        _set_dl(downloaded=done, speed=0, **record)


def _set_dl(download_id, **fields):
    with DL_LOCK:
        rec = DOWNLOADS.setdefault(download_id, {})
        rec.update(fields)
        rec['updated'] = time.time()


def _get_dl(download_id):
    with DL_LOCK:
        rec = DOWNLOADS.get(download_id)
        if rec:
            return dict(rec)
    # a download from before the last restart lives only in the store
    for stored in DOWNLOADS_STORE.all():
        if stored.get('download_id') == download_id:
            return dict(stored)
    return {}


def delete_download(download_id):
    with LIBRARY_LOCK:
        return _delete_download(download_id)


def _delete_download(download_id):
    '''Remove a downloaded file from disk and forget it.

    A file being served right now cannot always be unlinked on every platform
    (a client mid-stream may hold it open). Rather than fail and leave a row
    that can never be removed, retry briefly and then report what happened.'''
    rec = _get_dl(download_id)
    if not rec:
        return {'error': '记录不存在'}, 404
    if rec.get('status') != 'done':
        return {'error': '下载尚未完成'}, 409
    path = rec.get('path') or ''
    root = os.path.realpath(DOWNLOAD_DIR)
    if os.path.islink(path):
        return {'error': '无法删除符号链接'}, 400
    real = os.path.realpath(path)
    if not real.startswith(root + os.sep):
        return {'error': '该文件不在下载目录内'}, 400

    metadata = download_metadata(rec)
    error = None
    for attempt in range(4):
        try:
            if os.path.isfile(real):
                os.remove(real)
            error = None
            break
        except OSError as err:
            error = err
            if attempt < 3:
                time.sleep(0.25)

    if error is not None:
        print(f'  ⚠  删除失败 {real}: {error}')
        return {'error': f'删除失败：{error.strerror or error}（文件可能正被占用）'}, 500

    REGISTRY.remember(metadata)
    DOWNLOADS_STORE.remove(path)
    with DL_LOCK:
        DOWNLOADS.pop(download_id, None)
    return {'ok': True}, 200


def start_download(token):
    entry = REGISTRY.get(token)
    if not entry:
        return {'error': '曲目已过期，请重新搜索'}, 404
    if entry.get('song_info') is None or _entry_local_path(entry):
        return {'error': '该曲目已在本地'}, 409

    key = entry.get('key') or ''
    with _INFLIGHT_LOCK:
        running = _INFLIGHT_DOWNLOADS.get(key) if key else None
        if running:
            return {'download_id': running, 'reused': True}, 200
        download_id = uuid.uuid4().hex[:16]
        if key:
            _INFLIGHT_DOWNLOADS[key] = download_id
        _set_dl(download_id, status='starting', downloaded=0, total=0,
                name=str(entry['song_info'].song_name))
    threading.Thread(target=run_download, args=(download_id, token), daemon=True).start()
    return {'download_id': download_id}, 200
