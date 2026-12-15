"""Read and edit embedded tags without touching unrelated frames or audio data."""
import base64
import os
import shutil
import tempfile
from pathlib import Path

import requests
from mutagen import File, MutagenError
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, TALB, TIT2, TPE1
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

MAX_COVER = 8 * 1024 * 1024
FIELDS = ('song_name', 'singers', 'album')
ID3_FIELDS = (TIT2, TPE1, TALB)
MP4_FIELDS = ('\xa9nam', '\xa9ART', '\xa9alb')
VORBIS_FIELDS = ('title', 'artist', 'album')


def image_type(data):
    if len(data) > MAX_COVER:
        raise ValueError('封面不能超过 8 MB')
    if data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16] == b'IHDR' and b'IEND' in data[-16:]:
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff') and data.rstrip().endswith(b'\xff\xd9'):
        return 'image/jpeg'
    raise ValueError('请选择有效的 JPG 或 PNG 图片')


def open_audio(path):
    try:
        audio = File(path)
    except (MutagenError, ValueError) as exc:
        raise ValueError('音频文件损坏或格式无法识别') from exc
    if not isinstance(audio, (MP3, WAVE, MP4, FLAC, OggVorbis, OggOpus)):
        raise ValueError('目前支持 MP3、FLAC、M4A、WAV 和 Ogg Vorbis/Opus')
    return audio


def pictures(audio):
    tags = audio.tags or {}
    if isinstance(audio, (MP3, WAVE)):
        return audio.tags.getall('APIC') if audio.tags else []
    if isinstance(audio, FLAC):
        return audio.pictures
    if isinstance(audio, MP4):
        return []
    result = []
    for value in tags.get('metadata_block_picture', []):
        try:
            result.append(Picture(base64.b64decode(value)))
        except (ValueError, MutagenError):
            continue
    return result


def read_tags(path):
    audio = open_audio(path)
    tags = audio.tags or {}
    if isinstance(audio, (MP3, WAVE)):
        values = [getattr(tags.get(cls.__name__), 'text', []) for cls in ID3_FIELDS]
    else:
        keys = MP4_FIELDS if isinstance(audio, MP4) else VORBIS_FIELDS
        values = [tags.get(k, []) for k in keys]
    fields = {key: ' / '.join(parts) for key, parts in zip(FIELDS, values)}
    if isinstance(audio, MP4):
        cover = bytes((tags.get('covr') or [b''])[0])
    else:
        pics = pictures(audio)
        front = next((p for p in pics if p.type == 3), pics[0] if pics else None)
        cover = front.data if front else b''
    return fields, cover


def write_tags(path, fields, cover=None):
    audio = open_audio(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    mime = image_type(cover) if cover is not None else None
    if isinstance(audio, (MP3, WAVE)):
        for field, cls in zip(FIELDS, ID3_FIELDS):
            if field in fields:
                value = fields[field]
                tags.setall(cls.__name__, [cls(encoding=3, text=[value])] if value else [])
        if cover:
            other = [pic for pic in pictures(audio) if pic.type != 3]
            desc = 'Cover'
            while any(pic.desc == desc for pic in other):
                desc += ' '
            tags.setall('APIC', other + [APIC(encoding=3, mime=mime, type=3, desc=desc, data=cover)])
    else:
        keys = MP4_FIELDS if isinstance(audio, MP4) else VORBIS_FIELDS
        for field, key in zip(FIELDS, keys):
            if field in fields:
                if fields[field]:
                    tags[key] = [fields[field]]
                elif key in tags:
                    del tags[key]
        if cover and isinstance(audio, MP4):
            fmt = MP4Cover.FORMAT_PNG if mime == 'image/png' else MP4Cover.FORMAT_JPEG
            tags['covr'] = [MP4Cover(cover, imageformat=fmt)]
        elif cover:
            front = Picture()
            front.type, front.mime, front.data = 3, mime, cover
            pics = [front] + [p for p in pictures(audio) if p.type != 3]
            if isinstance(audio, FLAC):
                audio.clear_pictures()
                for pic in pics:
                    audio.add_picture(pic)
            else:
                tags['metadata_block_picture'] = [base64.b64encode(p.write()).decode() for p in pics]
    audio.save()
    saved, image = read_tags(path)
    if any(saved[k] != v for k, v in fields.items()) or (cover and image != cover):
        raise ValueError('标签回读校验失败，已保留原文件')


def fetch_cover(url, headers=None):
    if not url.startswith(('http://', 'https://')):
        raise ValueError('没有可用封面')
    with requests.get(url, headers={'User-Agent': (headers or {}).get('User-Agent', 'Mozilla/5.0')},
                      stream=True, timeout=(4, 8)) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > MAX_COVER:
                raise ValueError('封面不能超过 8 MB')
    return bytes(data)


def tag_download(path, meta, headers):
    """Best effort on a private copy. A failed edit must never lose a download."""
    original, existing_cover = read_tags(path)
    fields = {k: meta[k] for k in FIELDS if not original[k] and meta.get(k)}
    cover = None
    if not existing_cover and meta.get('cover_url'):
        try:
            candidate = fetch_cover(meta['cover_url'], headers)
            image_type(candidate)
            cover = candidate
        except (ValueError, requests.RequestException):
            pass
    if not fields and not cover:
        return bool(existing_cover)
    with tempfile.TemporaryDirectory(dir=Path(path).parent) as directory:
        copy = Path(directory) / ('track.' + meta['ext'])
        shutil.copy2(path, copy)
        write_tags(copy, fields, cover)
        os.replace(copy, path)
    return bool(cover or existing_cover)
