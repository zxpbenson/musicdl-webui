'''
Function:
    A modern web-based music search / download / player powered by musicdl.

    The hard, slow part of musicdl is search: for every track it resolves the real
    audio URL (network round-trips), which is why a naive blocking call feels frozen.
    This server never blocks on that. It drives musicdl's per-result `_search` itself,
    watches the shared result list grow, and streams every track to the browser the
    instant it is resolved (Server-Sent Events). A per-source watchdog abandons any
    source that hangs, so one stuck platform can never freeze the whole UI.

Author:
    Built on top of CharlesPikachu/musicdl.
'''
import os
import re
import time
import uuid
import json
import queue
import hashlib
import threading
import requests
from flask import Flask, request, Response, jsonify, send_file, send_from_directory, stream_with_context

from musicdl import musicdl


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HERE, 'static')
DOWNLOAD_DIR = os.path.join(HERE, 'downloads')
# Favourites must outlive a container, so they live on their own mount.
DATA_DIR = os.environ.get('DATA_DIR') or os.path.join(HERE, 'data')
FAVORITES_PATH = os.path.join(DATA_DIR, 'favorites.json')
DOWNLOADS_PATH = os.path.join(DATA_DIR, 'downloads.json')
os.makedirs(DOWNLOAD_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

# All sources we expose. Only Migu is enabled by default (per requirement);
# the others are one toggle away in the UI.
SUPPORTED_SOURCES = {
    'MiguMusicClient':    {'label': '咪咕音乐', 'short': 'Migu',    'default': True},
    'NeteaseMusicClient': {'label': '网易云音乐', 'short': 'Netease', 'default': False},
    'KuwoMusicClient':    {'label': '酷我音乐', 'short': 'Kuwo',    'default': False},
    'QQMusicClient':      {'label': 'QQ音乐',   'short': 'QQ',      'default': False},
}
SOURCE_ORDER = ['MiguMusicClient', 'NeteaseMusicClient', 'KuwoMusicClient', 'QQMusicClient']

SEARCH_SIZE_PER_SOURCE = 8       # how many tracks to try to resolve per source
PER_SOURCE_TIMEOUT = 35          # seconds before a hanging source is abandoned
RESOLVE_TIMEOUT = 20             # a single favourite must resolve faster than a search
RESOLVE_TTL = 600                # reuse a live token this long before re-resolving
RESULT_EXT_TO_MIME = {
    'mp3': 'audio/mpeg', 'flac': 'audio/flac', 'wav': 'audio/wav',
    'm4a': 'audio/mp4', 'aac': 'audio/aac', 'ape': 'audio/x-ape', 'ogg': 'audio/ogg',
}


# ---------------------------------------------------------------------------
# musicdl client manager (one MusicClient, lazily built, holds all sources)
# ---------------------------------------------------------------------------
class ClientManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._mc = None

    def _build(self):
        cfg = {s: {'search_size_per_source': SEARCH_SIZE_PER_SOURCE, 'disable_print': True}
               for s in SUPPORTED_SOURCES}
        return musicdl.MusicClient(music_sources=list(SUPPORTED_SOURCES.keys()),
                                   init_music_clients_cfg=cfg)

    def client(self, source):
        with self._lock:
            if self._mc is None:
                self._mc = self._build()
        return self._mc.music_clients[source]


MANAGER = ClientManager()


# ---------------------------------------------------------------------------
# in-memory registry: token -> resolved track (so play/download need no re-search)
# ---------------------------------------------------------------------------
class TrackRegistry:
    '''token -> resolved track (so play/download need no re-search).

    Entries are in memory only: a re-search is cheap and the upstream audio
    links expire anyway. `local_path` marks a track served straight off disk.
    `resolved_at` lets a favourite reuse a token that is still fresh.'''
    def __init__(self):
        self._lock = threading.Lock()
        self._tracks = {}
        self._by_key = {}

    def add(self, song_info, source, local_path=None, meta=None, key=None):
        token = uuid.uuid4().hex[:16]
        headers, cookies = {}, {}
        if song_info is not None:
            client = MANAGER.client(source)
            headers = dict(getattr(client, 'default_download_headers', {}) or {})
            cookies = dict(getattr(client, 'default_download_cookies', {}) or {})
            headers.update(dict(getattr(song_info, 'default_download_headers', {}) or {}))
            cookies.update(dict(getattr(song_info, 'default_download_cookies', {}) or {}))
            meta = _track_meta(song_info, source)
        key = key or (meta or {}).get('key', '')
        entry = {
            'song_info': song_info,
            'meta': meta or {},
            'source': source,
            'headers': headers,
            'cookies': cookies,
            'local_path': local_path,
            'lyric': _lyric_text(getattr(song_info, 'lyric', '') or (meta or {}).get('lyric', '')),
            'key': key,
            'resolved_at': time.time(),
        }
        with self._lock:
            self._tracks[token] = entry
            if key:
                self._by_key[key] = token
        return token

    def get(self, token):
        with self._lock:
            return self._tracks.get(token)

    def fresh_token(self, key, ttl):
        '''The most recent token for this key, if it was resolved inside `ttl`.'''
        with self._lock:
            token = self._by_key.get(key)
            entry = self._tracks.get(token) if token else None
            if not entry or time.time() - entry['resolved_at'] > ttl:
                return None
            return token

    def token_for(self, key):
        '''The last token seen for this key, however old. Only used to reach the
        lyric text already resolved for a downloaded track.'''
        with self._lock:
            return self._by_key.get(key)


REGISTRY = TrackRegistry()


class _NullProgress:
    '''A no-op stand-in for rich.Progress so we can call musicdl's `_search`
    without rendering anything to a terminal.'''
    def add_task(self, *a, **k): return 0
    def update(self, *a, **k): pass
    def advance(self, *a, **k): pass
    def __getattr__(self, _): return lambda *a, **k: None


def track_key(source, song_info):
    '''Stable identity of a track: the source plus musicdl's per-source id.'''
    return f'{source}:{getattr(song_info, "identifier", "")}'


def _lyric_text(raw):
    '''The lyric musicdl resolved for a track, or '' when the source had none.
    musicdl stores the literal 'NULL' for a missing lyric, so it must not count
    as text.'''
    text = '' if raw is None else str(raw).strip()
    return '' if text.lower() in {'', 'null', 'none'} else text


def _track_meta(song_info, source):
    '''Serialize a SongInfo into the metadata the frontend needs.'''
    def s(v):
        # musicdl writes the literal string 'NULL' (legalizestring's
        # replace_null_string) for fields the source did not provide.
        text = '' if v is None else str(v).strip()
        return '' if text.lower() in {'null', 'none'} else text
    ext = s(song_info.ext).lower().lstrip('.')
    return {
        'key': track_key(source, song_info),
        'source': SUPPORTED_SOURCES.get(source, {}).get('short', s(source)),
        'source_id': source,
        'source_label': SUPPORTED_SOURCES.get(source, {}).get('label', s(source)),
        'song_name': s(song_info.song_name) or '未知曲目',
        'singers': s(song_info.singers) or '未知艺人',
        'album': s(song_info.album),
        'ext': ext,
        'file_size': s(song_info.file_size),
        'duration': s(song_info.duration),
        'cover_url': s(song_info.cover_url),
        'has_lyric': bool(_lyric_text(getattr(song_info, 'lyric', ''))),
        'lossless': ext in {'flac', 'wav', 'ape', 'alac'},
    }


def _track_payload(song_info, token, source):
    payload = _track_meta(song_info, source)
    payload['token'] = token
    payload['favorited'] = FAVORITES.contains(payload['key'])
    payload['local'] = bool(_local_media_path(payload))
    payload['lyric'] = bool(_local_lyric_path(payload))
    return payload


# ---------------------------------------------------------------------------
# streaming search: drive musicdl per result, emit each track as it resolves
# ---------------------------------------------------------------------------
def search_stream(keyword, sources):
    '''Generator yielding SSE messages. Every source runs concurrently; each
    resolved track is pushed the moment musicdl appends it to its result list.'''
    out = queue.Queue()
    seen_identifiers = set()
    seen_lock = threading.Lock()
    active = {'n': 0}

    def emit(event, data):
        out.put(f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n')

    def run_source(source):
        try:
            client = MANAGER.client(source)
            progress = _NullProgress()
            try:
                search_urls = client._constructsearchurls(keyword=keyword, rule={}, request_overrides={})
            except Exception as err:
                emit('source_error', {'source': source, 'message': str(err)})
                return
            buckets = [[] for _ in search_urls]
            threads = []
            for i, url in enumerate(search_urls):
                t = threading.Thread(
                    target=_safe_search,
                    args=(client, keyword, url, buckets[i], progress),
                    daemon=True,
                )
                t.start()
                threads.append(t)

            deadline = time.time() + PER_SOURCE_TIMEOUT
            cursors = [0] * len(buckets)
            count = 0
            while True:
                drained = _drain(buckets, cursors, source, seen_identifiers, seen_lock, emit)
                count += drained
                alive = any(t.is_alive() for t in threads)
                if not alive or time.time() > deadline:
                    break
                time.sleep(0.12)
            # final flush of anything that landed at the very end
            count += _drain(buckets, cursors, source, seen_identifiers, seen_lock, emit)
            timed_out = any(t.is_alive() for t in threads)
            emit('source_done', {'source': source, 'count': count, 'timed_out': timed_out})
        except Exception as err:
            emit('source_error', {'source': source, 'message': str(err)})
        finally:
            with seen_lock:
                active['n'] -= 1
                if active['n'] == 0:
                    out.put(None)  # sentinel: all sources finished

    valid = [s for s in SOURCE_ORDER if s in sources]
    if not valid:
        yield 'event: done\ndata: {"count": 0}\n\n'
        return

    active['n'] = len(valid)
    for source in valid:
        emit('source_start', {'source': source,
                              'label': SUPPORTED_SOURCES[source]['label']})
        threading.Thread(target=run_source, args=(source,), daemon=True).start()

    total = 0
    while True:
        msg = out.get()
        if msg is None:
            break
        if msg.startswith('event: result'):
            total += 1
        yield msg
    yield f'event: done\ndata: {{"count": {total}}}\n\n'


def _safe_search(client, keyword, url, bucket, progress):
    try:
        client._search(keyword=keyword, search_url=url, request_overrides={},
                        song_infos=bucket, progress=progress)
    except Exception:
        pass


def _drain(buckets, cursors, source, seen, lock, emit):
    '''Emit every newly-appeared track across all page buckets; dedup by
    (source, identifier) -- ids are only unique inside one source.'''
    emitted = 0
    for i, bucket in enumerate(buckets):
        while cursors[i] < len(bucket):
            song_info = bucket[cursors[i]]
            cursors[i] += 1
            try:
                ident = (source, str(getattr(song_info, 'identifier', None)))
                with lock:
                    if ident in seen:
                        continue
                    seen.add(ident)
                token = REGISTRY.add(song_info, source)
                emit('result', _track_payload(song_info, token, source))
                emitted += 1
            except Exception:
                continue
    return emitted


# ---------------------------------------------------------------------------
# favourites: metadata on disk, audio link resolved on demand
#
# The direct audio link musicdl hands back is short-lived (QQ signs it with a
# vkey), so it is never stored. A favourite keeps only what identifies the
# track, and resolve_favorite() rebuilds a playable token by, in order:
#   1. serving a file this app already downloaded,
#   2. reusing a token resolved in the last RESOLVE_TTL seconds,
#   3. re-searching "name + singers" and matching the identifier.
# ---------------------------------------------------------------------------
FAVORITE_FIELDS = ('key', 'source', 'source_id', 'source_label', 'song_name',
                   'singers', 'album', 'ext', 'duration', 'file_size', 'cover_url')


class JsonStore:
    '''Records in a JSON file, rewritten atomically under a lock.'''
    def __init__(self, path, key_field='key'):
        self._path = path
        self._key_field = key_field
        self._lock = threading.Lock()
        self._items = {}
        self._load()

    def _load(self):
        try:
            with open(self._path, encoding='utf-8') as fp:
                raw = json.load(fp)
        except FileNotFoundError:
            return
        except Exception as err:
            print(f'  ⚠  {os.path.basename(self._path)} unreadable, starting empty: {err}')
            return
        for item in raw.get('items', []) if isinstance(raw, dict) else []:
            if isinstance(item, dict) and item.get(self._key_field):
                self._items[item[self._key_field]] = item

    def _flush(self):
        '''Caller holds the lock. A failed write must not kill the request.'''
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            tmp = self._path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as fp:
                json.dump({'version': 1, 'items': list(self._items.values())},
                          fp, ensure_ascii=False, indent=1)
            os.replace(tmp, self._path)
        except Exception as err:
            print(f'  ⚠  {os.path.basename(self._path)} save failed: {err}')

    def add(self, item):
        '''Insert unless the key is already there.'''
        with self._lock:
            added = item[self._key_field] not in self._items
            if added:
                self._items[item[self._key_field]] = item
                self._flush()
            return added

    def put(self, item):
        '''Insert or replace.'''
        with self._lock:
            self._items[item[self._key_field]] = item
            self._flush()

    def remove(self, key):
        with self._lock:
            removed = self._items.pop(key, None) is not None
            if removed:
                self._flush()
            return removed

    def get(self, key):
        with self._lock:
            return self._items.get(key)

    def contains(self, key):
        with self._lock:
            return key in self._items

    def all(self):
        with self._lock:
            items = list(self._items.values())
        return sorted(items, key=lambda item: item.get('added_at', 0), reverse=True)


FAVORITES = JsonStore(FAVORITES_PATH)


def _favorite_item(song_info, source):
    meta = _track_meta(song_info, source)
    item = {field: meta[field] for field in FAVORITE_FIELDS}
    item['identifier'] = str(getattr(song_info, 'identifier', '') or '')
    item['lyric'] = str(getattr(song_info, 'lyric', '') or '')
    item['added_at'] = int(time.time())
    return item


def _local_media_path(favorite):
    '''A file already downloaded by run_download -- same naming rule, so the
    same track is found whether it was downloaded before or after favouriting.'''
    source = favorite.get('source_id')
    if source not in SUPPORTED_SOURCES:
        return None
    directory = os.path.join(DOWNLOAD_DIR, SUPPORTED_SOURCES[source]['short'])
    stem = f"{_safe_name(favorite.get('song_name'))} - {_safe_name(favorite.get('singers'))}"
    stored = (favorite.get('ext') or 'mp3').lstrip('.')
    candidates = [stored] + [e for e in ('mp3', 'flac', 'm4a', 'wav', 'aac', 'ogg', 'ape') if e != stored]
    for ext in candidates:
        path = os.path.join(directory, f'{stem}.{ext}')
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    return None


def _short_source(source):
    '''A track carries either musicdl's client name or the short label.'''
    return SUPPORTED_SOURCES.get(source, {}).get('short', source)


def _track_stem(record):
    '''The base name an audio file and its lyric share.'''
    return f"{_safe_name(record.get('song_name'))} - {_safe_name(record.get('singers'))}"


def _sibling_lyric(media_path):
    '''The .lrc saved beside an audio file under the same base name.'''
    if not isinstance(media_path, str) or not media_path:
        return None
    lrc = os.path.splitext(media_path)[0] + '.lrc'
    return lrc if os.path.isfile(lrc) and os.path.getsize(lrc) > 0 else None


def _local_lyric_path(record):
    '''The lyric already saved for this track, if any.

    A download record knows its own file, so the lyric is its exact sibling.
    Favourites and search entries carry no path, so the name is rebuilt the
    same way run_download builds it -- the pair always lines up.'''
    if record.get('path'):
        return _sibling_lyric(record['path'])
    source = _short_source(record.get('source_id') or record.get('source') or '')
    if not source or not record.get('song_name'):
        return None
    lrc = os.path.join(DOWNLOAD_DIR, source, _track_stem(record) + '.lrc')
    return lrc if os.path.isfile(lrc) and os.path.getsize(lrc) > 0 else None


def _write_lrc(path, lyric):
    '''Write a resolved lyric as UTF-8 with one trailing newline.'''
    with open(path, 'w', encoding='utf-8') as fp:
        fp.write(lyric if lyric.endswith('\n') else lyric + '\n')


def _gather_search(source, keyword, timeout=RESOLVE_TIMEOUT):
    '''Run one keyword search on one source and return whatever resolved in time.'''
    client = MANAGER.client(source)
    search_urls = client._constructsearchurls(keyword=keyword, rule={}, request_overrides={})
    buckets = [[] for _ in search_urls]
    progress = _NullProgress()
    threads = [threading.Thread(target=_safe_search, args=(client, keyword, url, bucket, progress),
                                daemon=True)
               for url, bucket in zip(search_urls, buckets)]
    for thread in threads:
        thread.start()
    deadline = time.time() + timeout
    while time.time() < deadline and any(thread.is_alive() for thread in threads):
        time.sleep(0.1)
    return [song_info for bucket in buckets for song_info in bucket]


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


def resolve_favorite(key):
    '''A fresh play/download token for a favourite, or an explicit reason why not.'''
    favorite = FAVORITES.get(key)
    if not favorite:
        return {'ok': False, 'reason': 'unknown_favorite'}

    token = REGISTRY.fresh_token(key, RESOLVE_TTL)
    if token:
        live = REGISTRY.get(token) or {}
        return {'ok': True, 'token': token, 'local': bool(live.get('local_path'))}

    local_path = _local_media_path(favorite)
    if local_path:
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


# ---------------------------------------------------------------------------
# downloads: chunked, with live progress, using the musicdl-resolved URL
# ---------------------------------------------------------------------------
DOWNLOADS = {}
DL_LOCK = threading.Lock()
# track key -> download_id, so a double click reuses the running download
# instead of writing the same file twice
_INFLIGHT_DOWNLOADS = {}
_INFLIGHT_LOCK = threading.Lock()
# Finished downloads are kept so the drawer survives a refresh.
DOWNLOADS_STORE = JsonStore(DOWNLOADS_PATH, key_field='path')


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


_backfill_downloads()


def _safe_name(name):
    name = re.sub(r'[\\/:*?"<>|]', '_', name or 'track').strip()
    return name[:120] or 'track'


def run_download(download_id, token):
    '''Run a download, and release its in-flight slot however it ends.'''
    key = (REGISTRY.get(token) or {}).get('key') or ''
    try:
        _run_download(download_id, token)
    finally:
        if key:
            with _INFLIGHT_LOCK:
                _INFLIGHT_DOWNLOADS.pop(key, None)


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
    path = os.path.join(sub, fname)

    try:
        with requests.get(url, headers=entry['headers'], cookies=entry['cookies'],
                          stream=True, timeout=(10, 30), verify=False) as resp:
            resp.raise_for_status()
            total = int(float(resp.headers.get('Content-Length', 0) or 0))
            if total <= 0:
                total = int(getattr(song, 'file_size_bytes', 0) or 0)
            _set_dl(download_id, status='downloading', total=total, downloaded=0,
                    name=fname, path=path)
            done = 0
            last = time.time()
            last_bytes = 0
            tmp = path + '.part'
            with open(tmp, 'wb') as fp:
                for chunk in resp.iter_content(chunk_size=256 * 1024):
                    if not chunk:
                        continue
                    fp.write(chunk)
                    done += len(chunk)
                    now = time.time()
                    if now - last >= 0.25:
                        speed = (done - last_bytes) / (now - last)
                        _set_dl(download_id, downloaded=done, total=total, speed=speed)
                        last, last_bytes = now, done
            os.replace(tmp, path)
            _set_dl(download_id, status='done', downloaded=done,
                    total=total or done, speed=0, name=fname, path=path)
            meta = entry.get('meta') or {}
            DOWNLOADS_STORE.put({
                'path': path, 'download_id': download_id, 'name': fname,
                'key': meta.get('key', ''),
                'song_name': meta.get('song_name') or str(getattr(song, 'song_name', '')),
                'singers': meta.get('singers') or str(getattr(song, 'singers', '')),
                'total': total or done, 'source': short, 'status': 'done',
                'added_at': int(time.time()),
            })
    except Exception as err:
        _set_dl(download_id, status='error', message=str(err))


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


# ---------------------------------------------------------------------------
# Flask app + routes
# ---------------------------------------------------------------------------
app = Flask(__name__, static_folder=None)
requests.packages.urllib3.disable_warnings()


@app.route('/')
def index():
    return send_from_directory(STATIC_DIR, 'index.html')


@app.route('/static/<path:fname>')
def static_files(fname):
    return send_from_directory(STATIC_DIR, fname)


@app.route('/api/sources')
def api_sources():
    return jsonify([
        {'id': sid, 'label': SUPPORTED_SOURCES[sid]['label'],
         'short': SUPPORTED_SOURCES[sid]['short'], 'default': SUPPORTED_SOURCES[sid]['default']}
        for sid in SOURCE_ORDER
    ])


@app.route('/api/search')
def api_search():
    keyword = (request.args.get('q') or '').strip()
    raw_sources = (request.args.get('sources') or '').strip()
    sources = [s for s in raw_sources.split(',') if s in SUPPORTED_SOURCES]
    if not sources:
        sources = [s for s in SOURCE_ORDER if SUPPORTED_SOURCES[s]['default']]
    if not keyword:
        return jsonify({'error': '请输入搜索关键词'}), 400

    @stream_with_context
    def generate():
        yield 'retry: 10000\n\n'
        for msg in search_stream(keyword, sources):
            yield msg

    return Response(generate(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.route('/api/stream/<token>')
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


@app.route('/api/cover/<token>')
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


@app.route('/api/lyric/<token>')
def api_lyric(token):
    entry = REGISTRY.get(token)
    if not entry:
        return jsonify({'lyric': ''})
    return jsonify({'lyric': entry.get('lyric') or ''})


@app.route('/api/lyric/<token>/save', methods=['POST'])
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
    path = os.path.join(directory, _track_stem(record) + '.lrc')
    try:
        _write_lrc(path, lyric)
    except OSError as err:
        return jsonify({'error': f'保存失败：{err.strerror or err}'}), 500
    return jsonify({'ok': True, 'name': os.path.basename(path)})


@app.route('/api/downloads/<download_id>/lyric', methods=['POST'])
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


@app.route('/api/favorites', methods=['GET'])
def api_favorites():
    '''Metadata only, plus whether the track is already on disk. Never resolves.'''
    items = []
    for favorite in FAVORITES.all():
        item = dict(favorite)
        item['has_lyric'] = bool(_lyric_text(item.pop('lyric', '')))
        item['local'] = bool(_local_media_path(favorite))
        item['lyric'] = bool(_local_lyric_path(favorite))
        items.append(item)
    return jsonify({'items': items})


@app.route('/api/favorites', methods=['POST'])
def api_favorite_add():
    data = request.get_json(force=True, silent=True) or {}
    entry = REGISTRY.get(data.get('token') or '')
    if not entry or entry.get('song_info') is None:
        return jsonify({'ok': False, 'error': '曲目已过期，请重新搜索'}), 404
    item = _favorite_item(entry['song_info'], entry['source'])
    return jsonify({'ok': True, 'key': item['key'], 'added': FAVORITES.add(item)})


@app.route('/api/favorites/<path:key>', methods=['DELETE'])
def api_favorite_remove(key):
    return jsonify({'ok': FAVORITES.remove(key)})


@app.route('/api/favorites/<path:key>/resolve', methods=['POST'])
def api_favorite_resolve(key):
    result = resolve_favorite(key)
    return jsonify(result), (404 if result.get('reason') == 'unknown_favorite' else 200)


def _norm_text(value):
    return re.sub(r'\s+', '', str(value or '')).lower()


def _entry_local_path(entry):
    '''The file a registry entry should play from, or None. Both sources are
    re-checked: a stored path may have been deleted since it was resolved.'''
    path = entry.get('local_path')
    if path and os.path.isfile(path):
        return path
    return _local_media_path(entry.get('meta') or {})


def _download_favorite(rec):
    '''The favourite this downloaded file belongs to, if any.

    Records written by run_download carry the track key, which is exact.
    Backfilled and hand-copied files have none, so they fall back to an exact
    name + singers match (same rule _match_track uses when re-searching).'''
    key = rec.get('key')
    if key and FAVORITES.contains(key):
        return FAVORITES.get(key)
    name, singers = _norm_text(rec.get('song_name')), _norm_text(rec.get('singers'))
    if not name:
        return None
    for favorite in FAVORITES.all():
        if _norm_text(favorite.get('song_name')) == name and \
                _norm_text(favorite.get('singers')) == singers:
            return favorite
    return None


def _download_favorited(rec):
    return _download_favorite(rec) is not None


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


@app.route('/api/downloads')
def api_downloads():
    '''Finished downloads that are still on disk, newest first.'''
    items = []
    for rec in DOWNLOADS_STORE.all():
        path = rec.get('path')
        if not isinstance(path, str) or not os.path.isfile(path):
            continue
        items.append({
            'download_id': rec.get('download_id'),
            'name': rec.get('name', ''),
            'song_name': rec.get('song_name', ''),
            'singers': rec.get('singers', ''),
            'total': rec.get('total', 0),
            'source': rec.get('source', ''),
            'key': rec.get('key', ''),
            'favorited': _download_favorited(rec),
            'lyric': bool(_local_lyric_path(rec)),
            'lyric_ready': bool(_download_lyric_text(rec)),
        })
    return jsonify({'items': items})


@app.route('/api/tracks/local', methods=['POST'])
def api_tracks_local():
    '''Which of these search tokens already have a file on disk. The page asks
    again after every download / delete so its "downloaded" marks stay true.'''
    data = request.get_json(force=True, silent=True) or {}
    tokens = data.get('tokens') or []
    local, lyric = {}, {}
    for token in tokens if isinstance(tokens, list) else []:
        entry = REGISTRY.get(token)
        if not entry:
            continue
        local[token] = bool(_entry_local_path(entry))
        lyric[token] = bool(_local_lyric_path(entry.get('meta') or {}))
    return jsonify({'local': local, 'lyric': lyric})


@app.route('/api/downloads/<download_id>', methods=['DELETE'])
def api_download_delete(download_id):
    '''Remove a downloaded file from disk and forget it.

    A file being served right now cannot always be unlinked on every platform
    (a client mid-stream may hold it open). Rather than fail and leave a row
    that can never be removed, retry briefly and then report what happened.'''
    rec = _get_dl(download_id)
    if not rec:
        return jsonify({'error': '记录不存在'}), 404
    path = rec.get('path') or ''
    root = os.path.realpath(DOWNLOAD_DIR)
    real = os.path.realpath(path)
    if not real.startswith(root + os.sep):
        return jsonify({'error': '该文件不在下载目录内'}), 400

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
        return jsonify({'error': f'删除失败：{error.strerror or error}（文件可能正被占用）'}), 500

    # the lyric belongs to the audio, so it goes with it
    lrc = _sibling_lyric(real)
    if lrc:
        try:
            os.remove(lrc)
        except OSError as err:
            print(f'  ⚠  歌词删除失败 {lrc}: {err}')

    DOWNLOADS_STORE.remove(path)
    with DL_LOCK:
        DOWNLOADS.pop(download_id, None)
    key = rec.get('key') or ''
    if key:
        with _INFLIGHT_LOCK:
            _INFLIGHT_DOWNLOADS.pop(key, None)
    return jsonify({'ok': True})


@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.get_json(force=True, silent=True) or {}
    token = data.get('token')
    entry = REGISTRY.get(token)
    if not entry:
        return jsonify({'error': '曲目已过期，请重新搜索'}), 404
    if entry.get('song_info') is None or _entry_local_path(entry):
        return jsonify({'error': '该曲目已在本地'}), 409

    key = entry.get('key') or ''
    with _INFLIGHT_LOCK:
        running = _INFLIGHT_DOWNLOADS.get(key) if key else None
        if running:
            return jsonify({'download_id': running, 'reused': True})
        download_id = uuid.uuid4().hex[:16]
        if key:
            _INFLIGHT_DOWNLOADS[key] = download_id
    _set_dl(download_id, status='starting', downloaded=0, total=0,
            name=str(entry['song_info'].song_name))
    threading.Thread(target=run_download, args=(download_id, token), daemon=True).start()
    return jsonify({'download_id': download_id})


@app.route('/api/download/<download_id>/progress')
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


@app.route('/api/file/<download_id>')
def api_file(download_id):
    rec = _get_dl(download_id)
    if not rec or rec.get('status') != 'done' or not rec.get('path'):
        return 'not ready', 404
    path = rec['path']
    # inline=1 lets <audio> play it; the default stays a download.
    inline = request.args.get('inline') == '1'
    return send_from_directory(os.path.dirname(path), os.path.basename(path),
                               as_attachment=not inline)


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print(f'\n  🎵  Music player running at  http://127.0.0.1:{port}\n')
    app.run(host='127.0.0.1', port=port, threaded=True, debug=False)
