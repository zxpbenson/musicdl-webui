import os
import re
from backend.storage import DOWNLOADS_STORE
from backend.config import DOWNLOAD_DIR, SUPPORTED_SOURCES


def _safe_name(name):
    name = re.sub(r'[\\/:*?"<>|]', '_', name or 'track').strip()
    return name[:120] or 'track'


def _indexed_path(track):
    key = track.get('key')
    if key:
        for rec in DOWNLOADS_STORE.all():
            if rec.get('key') == key and os.path.isfile(rec['path']):
                return rec['path']


def _local_media_path(favorite):
    '''A file already downloaded by run_download -- same naming rule, so the
    same track is found whether it was downloaded before or after favouriting.'''
    indexed = _indexed_path(favorite)
    if indexed:
        return indexed
    source = favorite.get('source_id')
    if source not in SUPPORTED_SOURCES:
        return None
    directory = os.path.join(DOWNLOAD_DIR, SUPPORTED_SOURCES[source]['short'])
    filename = favorite.get('local_filename')
    if filename and os.path.basename(filename) == filename:
        path = os.path.join(directory, filename)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    stem = (os.path.splitext(os.path.basename(filename))[0] if filename
            else _track_stem(favorite))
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
    indexed = _indexed_path(record)
    if indexed:
        return _sibling_lyric(indexed)
    if record.get('local_filename'):
        source = record.get('source_id')
        if source not in SUPPORTED_SOURCES:
            return None
        return _sibling_lyric(os.path.join(DOWNLOAD_DIR, _short_source(source),
                                           os.path.basename(record['local_filename'])))
    source = _short_source(record.get('source_id') or record.get('source') or '')
    if not source or not record.get('song_name'):
        return None
    lrc = os.path.join(DOWNLOAD_DIR, source, _track_stem(record) + '.lrc')
    return lrc if os.path.isfile(lrc) and os.path.getsize(lrc) > 0 else None


def _entry_local_path(entry):
    '''The file a registry entry should play from, or None. Both sources are
    re-checked: a stored path may have been deleted since it was resolved.'''
    path = _indexed_path(entry.get('meta') or {}) or entry.get('local_path')
    if path and os.path.isfile(path):
        return path
    return _local_media_path(entry.get('meta') or {})
