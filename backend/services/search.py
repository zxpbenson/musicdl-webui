import json
import queue
import threading
import time
from backend.config import (
    PER_SOURCE_TIMEOUT,
    RESOLVE_TIMEOUT,
    SOURCE_ORDER,
    SUPPORTED_SOURCES,
)
from backend.registry import MANAGER, REGISTRY
from backend.services.local import _local_lyric_path, _local_media_path
from backend.services.track import _track_meta
from backend.storage import FAVORITES


class _NullProgress:
    '''A no-op stand-in for rich.Progress so we can call musicdl's `_search`
    without rendering anything to a terminal.'''
    def add_task(self, *a, **k): return 0
    def update(self, *a, **k): pass
    def advance(self, *a, **k): pass
    def __getattr__(self, _): return lambda *a, **k: None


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
        # Kugou probes several providers serially. Limit each request within the source budget.
        overrides = {'timeout': 3} if getattr(client, 'source', '') == 'KugouMusicClient' else {}
        client._search(keyword=keyword, search_url=url, request_overrides=overrides,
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
