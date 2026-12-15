"""Transactional editing of a finished download and its library records."""
import os
from pathlib import Path
import shutil
import tempfile

from backend.config import DOWNLOAD_DIR
from backend.registry import REGISTRY
from backend.services.download import DL_LOCK, DOWNLOADS, LIBRARY_LOCK, _get_dl
from backend.services.favorite import _download_key
from backend.services.local import _track_stem
from backend.services.tags import FIELDS, read_tags, write_tags
from backend.storage import DOWNLOADS_STORE, FAVORITES


def lookup(download_id):
    rec = _get_dl(download_id)
    if rec.get('status') != 'done':
        raise ValueError('只能编辑已下载的歌曲')
    path = Path(rec['path'])
    if (not path.is_file() or path.is_symlink() or
            Path(DOWNLOAD_DIR).resolve() not in path.resolve().parents):
        raise ValueError('文件不存在或不在下载目录中')
    return rec, path


def revision(path):
    stat = path.stat()
    return f'{stat.st_mtime_ns}-{stat.st_size}'


def describe(rec, path):
    tags, cover = read_tags(path)
    values = {name: tags[name] or rec.get(name, '') for name in FIELDS}
    return dict(values, name=path.name, revision=revision(path), has_cover=bool(cover))


def save_edit(download_id, form, cover):
    with LIBRARY_LOCK:
        rec, path = lookup(download_id)
        current = describe(rec, path)
        if form.get('revision') != current['revision']:
            raise ValueError('文件已发生变化，请重新打开编辑窗口')
        fields = {k: form.get(k, current[k]).strip() for k in FIELDS}
        if not fields['song_name'] or any(len(v) > 200 or '\x00' in v for v in fields.values()):
            raise ValueError('歌名不能为空，每项最多 200 个字')
        target = path
        if form.get('rename') == 'true':
            target = path.with_name(_track_stem(fields) + path.suffix)
            if len(target.name.encode()) > 250:
                raise ValueError('文件名过长，请缩短歌名或歌手名')
        old_lrc, new_lrc = path.with_suffix('.lrc'), target.with_suffix('.lrc')
        rename = target != path
        if rename and (os.path.lexists(target) or os.path.lexists(new_lrc) or old_lrc.is_symlink()):
            raise ValueError('目标音频或歌词已存在，或歌词是链接，无法改名')
        key = _download_key(rec)
        favorite = FAVORITES.get(key)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            copy = Path(tmp) / ('edited' + path.suffix)
            shutil.copy2(path, copy)
            changed = {k: v for k, v in fields.items() if v != current[k]}
            if changed or cover is not None:
                write_tags(copy, changed, cover)
            updated = dict(rec, **fields, key=key, path=str(target), name=target.name,
                           total=copy.stat().st_size, revision=revision(copy),
                           has_cover=cover is not None or current['has_cover'])
            if revision(path) != current['revision']:
                raise ValueError('文件已发生变化，请重新打开编辑窗口')
            backup = Path(tmp) / 'original'
            moved_lyric = indexed = False
            if rename:
                # Exclusive creation keeps an unrelated existing file safe.
                os.link(copy, target)
            else:
                os.link(path, backup)
                os.replace(copy, path)
            try:
                if rename and old_lrc.is_file():
                    os.link(old_lrc, new_lrc)
                    moved_lyric = True
                DOWNLOADS_STORE.replace(str(path), updated)
                indexed = True
                if favorite:
                    FAVORITES.replace(key, dict(favorite, **fields, local_filename=target.name))
                if moved_lyric:
                    old_lrc.unlink()
                if rename:
                    path.unlink()
            except Exception:
                if moved_lyric:
                    if not old_lrc.exists():
                        os.link(new_lrc, old_lrc)
                    new_lrc.unlink()
                if rename:
                    target.unlink()
                else:
                    os.replace(backup, path)
                if indexed:
                    DOWNLOADS_STORE.replace(str(target), rec)
                    if favorite and FAVORITES.get(key) != favorite:
                        FAVORITES.replace(key, favorite)
                raise
        with DL_LOCK:
            DOWNLOADS.pop(download_id, None)
        previous = REGISTRY.removed(key)
        if previous:
            REGISTRY.remember(dict(previous, **fields, local_filename=target.name))
        return dict(fields, key=key, name=target.name, revision=updated['revision'],
                    has_cover=updated['has_cover'])
