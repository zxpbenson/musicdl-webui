import threading
import time
import uuid
from musicdl import musicdl
from backend.config import SEARCH_SIZE_PER_SOURCE, SUPPORTED_SOURCES
from backend.services.track import _lyric_text, _track_meta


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
        self._removed = {}
        self._lyrics = {}

    def remember_lyric(self, key, text):
        with self._lock:
            self._lyrics[key] = text

    def saved_lyric(self, key):
        with self._lock:
            return self._lyrics.get(key)

    def remember(self, item):
        if item:
            with self._lock:
                self._removed[item['key']] = dict(item)

    def removed(self, key):
        with self._lock:
            return self._removed.get(key)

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
        if key and meta and key != meta.get('key'):
            meta = dict(meta, key=key)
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
