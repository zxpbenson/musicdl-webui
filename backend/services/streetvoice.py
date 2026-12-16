"""Assemble StreetVoice's public, unencrypted MP3-in-TS playlists for byte seeking."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlsplit

import requests


def _fetch(url, headers, limit):
    target = urlsplit(url)
    if target.scheme != 'https' or target.hostname != 'hls.streetvoice.cn':
        raise ValueError('街声音频地址不受支持')
    with requests.get(url, headers=headers, timeout=(5, 12), stream=True,
                      allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError(f'街声分段请求失败 ({response.status_code})')
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError('街声音频分段过大')
        return bytes(data)


def _segment(url, headers):
    import av
    raw = _fetch(url, headers, 4 * 1024 * 1024)
    with av.open(BytesIO(raw), format='mpegts') as container:
        audio = container.streams.audio[0]
        if audio.codec_context.name not in ('mp3', 'mp3float'):
            raise ValueError('街声音频编码不受支持')
        frames = b''.join(bytes(p) for p in container.demux(audio) if p.size)
        if not frames:
            raise ValueError('街声音频分段为空')
        return frames


@lru_cache(maxsize=2)
def assemble(url, header_items):
    import m3u8
    headers = dict(header_items)
    playlist = m3u8.loads(_fetch(url, headers, 512 * 1024).decode('utf8'), uri=url)
    if (not playlist.is_endlist or not 0 < len(playlist.segments) <= 240
            or any(key and key.method != 'NONE' for key in playlist.keys)):
        raise ValueError('不支持此街声播放列表')
    output = BytesIO()
    with ThreadPoolExecutor(max_workers=5) as pool:
        for start in range(0, len(playlist.segments), 10):
            batch = playlist.segments[start:start + 10]
            for frames in pool.map(lambda part: _segment(part.absolute_uri, headers), batch):
                output.write(frames)
                if output.tell() > 48 * 1024 * 1024:
                    raise ValueError('街声音频过大')
    return output.getvalue()


def is_playlist(entry):
    return (entry['source'] == 'StreetVoiceMusicClient' and
            urlsplit(entry['song_info'].download_url).path.lower().endswith('.m3u8'))
