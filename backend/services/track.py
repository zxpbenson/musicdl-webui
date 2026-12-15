from backend.config import SUPPORTED_SOURCES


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
