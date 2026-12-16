"""Run against a temporary copy, never against the user's library."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[2]
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        work = Path(tmp.name)
        shutil.copy(root / 'app.py', work)
        for folder in ('static', 'backend'):
            shutil.copytree(root / folder, work / folder)
        cls.folder = work / 'downloads' / 'QQ'
        cls.folder.mkdir(parents=True)
        (cls.folder / 'Demo.MP3').write_bytes(b'abcdef')
        (cls.folder / 'Demo.lrc').write_text('[00:01]Demo', encoding='utf8')
        isolated = patch.dict(sys.modules, musicdl=types.SimpleNamespace(musicdl=None))
        isolated.start()
        cls.addClassCleanup(isolated.stop)
        for name in list(sys.modules):
            if name in ('app', 'backend') or name.startswith('backend.'):
                del sys.modules[name]
        with patch.dict(os.environ, DATA_DIR=str(work / 'data')), patch.object(
                sys, 'path', [str(work)] + sys.path):
            import app
            cls.client = app.app.test_client()

    def test_streetvoice(self):
        from backend.services import streetvoice
        from backend.registry import REGISTRY, MANAGER
        url = 'https://hls.streetvoice.cn/demo.mp3.m3u8'
        song = types.SimpleNamespace(song_name='DemoHLS', singers='Band', identifier='sv1',
                                     ext='mp3', album='', duration='00:03', file_size='HLS',
                                     download_url=url, cover_url='', lyric='[00:01]Verse')
        with patch.object(MANAGER, 'client', return_value=None):
            token = REGISTRY.add(song, 'StreetVoiceMusicClient')
        c = self.client
        audio = (bytes.fromhex('fffb9064') + bytes(413)) * 40
        with patch.object(streetvoice, '_fetch', return_value=b'#EXTM3U\n#EXTINF:3,\n1.ts\n#EXT-X-ENDLIST'), \
                patch.object(streetvoice, '_segment', return_value=audio) as segment:
            self.addCleanup(streetvoice.assemble.cache_clear)
            r = c.get('/api/stream/' + token, headers={'Range': 'bytes=100-199'})
            self.assertEqual((r.status_code, r.data), (206, audio[100:200]))
            i = c.post('/api/download', json={'token': token}).json['download_id']
            self.assertIn(b'"status": "done"', c.get(f'/api/download/{i}/progress').data)
            with c.get(f'/api/file/{i}') as response:
                self.assertIn(audio, response.data)
            self.assertTrue(c.delete(f'/api/downloads/{i}').json['ok'])
            segment.assert_called_once_with('https://hls.streetvoice.cn/1.ts', {})
        with self.assertRaises(ValueError):
            streetvoice.assemble('https://example.invalid/stream.m3u8', ())

    def test_local(self):
        c = self.client
        d = c.get('/api/downloads').json['items'][0]
        i = d['download_id']
        self.assertEqual(c.get(f'/api/downloads/{i}/lyric').json['lyric'], '[00:01]Demo')
        for added in (True, False):
            res = c.post('/api/favorites', json={'download_id': i})
            self.assertEqual(res.json['added'], added)
        key = d['key']
        self.assertTrue(c.get('/api/favorites').json['items'][0]['local'])
        token = c.post(f'/api/favorites/{key}/resolve').json['token']
        for url in (f'/api/stream/{token}', f'/api/file/{i}?inline=1'):
            with c.get(url, headers={'Range': 'bytes=1-3'}) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.data, b'bcd')
        self.assertTrue(c.delete(f'/api/favorites/{key}').json['ok'])

    def test_routes(self):
        with self.client.get('/') as page:
            self.assertIn(b'searchForm', page.data)
        sources = self.client.get('/api/sources').json
        self.assertEqual([s['id'] for s in sources], [name + 'MusicClient' for name in
                         ('Migu', 'Netease', 'Kuwo', 'QQ', 'Kugou', 'Qianqian', 'FiveSing', 'StreetVoice')])
        self.assertEqual([s['id'] for s in sources if s['default']], ['MiguMusicClient'])
        self.assertEqual(self.client.post('/api/download', json={}).status_code, 404)
        self.assertIn(b'event: error', self.client.get('/api/download/missing/progress').data)

    def test_search_download_and_retry(self):
        import json
        import threading
        from backend.registry import MANAGER
        from backend.services import download

        song = types.SimpleNamespace(
            song_name='Song', singers='Someone', identifier='42', album='', ext='mp3',
            duration='03:00', cover_url='', file_size='3', download_url='https://example.invalid',
            lyric='[00:01]Song')
        client = types.SimpleNamespace(
            _constructsearchurls=lambda **kw: ['one', 'two'],
            _search=lambda keyword, search_url, request_overrides, song_infos, progress:
                song_infos.append(song))
        with patch.object(MANAGER, 'client', return_value=client):
            body = self.client.get('/api/search?q=Song').get_data(as_text=True)
        self.assertEqual(body.count('event: result'), 1)
        self.assertIn('event: done', body)
        track = json.loads(body.split('event: result\ndata: ')[1].splitlines()[0])
        data = {'token': track['token']}
        waiting, resume = threading.Event(), threading.Event()

        audio = (bytes.fromhex('fffb9064') + bytes(413)) * 40

        class AudioResponse:
            headers = {'Content-Length': str(len(audio))}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def raise_for_status(self):
                pass

            def iter_content(self, chunk_size):
                waiting.set()
                resume.wait(3)
                yield audio

        c = self.client
        with patch.object(download.requests, 'get', return_value=AudioResponse()):
            i = c.post('/api/download', json=data).json['download_id']
            try:
                self.assertTrue(waiting.wait(2))
                self.assertEqual(c.post('/api/download', json=data).json,
                                 {'download_id': i, 'reused': True})
                self.assertEqual(c.delete(f'/api/downloads/{i}').status_code, 409)
                self.assertEqual(c.get(f'/api/file/{i}').status_code, 404)
            finally:
                resume.set()
            progress = c.get(f'/api/download/{i}/progress').data
            self.assertIn(b'"status": "done"', progress)
        from backend.services.tags import read_tags
        fields, _ = read_tags(self.folder.parent / 'Migu' / 'Song - Someone.mp3')
        self.assertEqual(fields['song_name'], 'Song')
        self.assertEqual(fields['singers'], 'Someone')
        self.assertTrue(c.post(f'/api/downloads/{i}/lyric').json['ok'])
        self.assertEqual(c.get(f'/api/downloads/{i}/lyric').json['lyric'].strip(), song.lyric)
        self.assertTrue(c.delete(f'/api/downloads/{i}').json['ok'])
        self.assertEqual(c.get(f'/api/file/{i}').status_code, 404)
        self.assertTrue((self.folder.parent / 'Migu' / 'Song - Someone.lrc').exists())
        result = c.post('/api/favorites/' + track['key'] + '/resolve').json
        self.assertTrue(result['ok'] and not result['local'])
        with patch.object(download.requests, 'get', return_value=AudioResponse()):
            retry = c.post('/api/download', json={'token': result['token']}).json['download_id']
            self.assertNotEqual(retry, i)
            self.assertIn(b'"status": "done"', c.get(f'/api/download/{retry}/progress').data)
        self.assertTrue(c.delete('/api/tracks/lyric', json=dict(data, key=track['key'])).json['ok'])
        self.assertTrue((self.folder.parent / 'Migu' / 'Song - Someone.mp3').exists())
        self.assertTrue(c.delete(f'/api/downloads/{retry}').json['ok'])

    def test_independent_toggles(self):
        from backend.services.download import _backfill_downloads
        from backend.storage import DOWNLOADS_STORE, FAVORITES, JsonStore
        c = self.client
        audio = self.folder / 'Local.mp3'
        lyrics = audio.with_suffix('.lrc')
        audio.write_bytes(b'content')
        lyrics.write_text('[00:01]Local', encoding='utf8')
        _backfill_downloads()
        file = next(d for d in c.get('/api/downloads').json['items'] if d['name'] == audio.name)
        key, i = file['key'], file['download_id']
        data = {'key': key, 'download_id': i}
        self.assertTrue(c.post('/api/favorites', json=data).json['ok'])
        self.assertTrue(c.delete('/api/tracks/lyric', json=data).json['ok'])
        self.assertTrue(audio.exists() and not lyrics.exists() and FAVORITES.contains(key))
        self.assertTrue(c.post('/api/tracks/lyric', json=data).json['ok'])
        self.assertTrue(lyrics.exists())
        self.assertTrue(c.delete('/api/downloads/' + i).json['ok'])
        self.assertFalse(audio.exists())
        self.assertTrue(lyrics.exists() and FAVORITES.contains(key))
        self.assertFalse(JsonStore(DOWNLOADS_STORE._path, key_field='path').contains(str(audio)))
        self.assertTrue(c.get('/api/favorites').json['items'][0]['lyric'])
        self.assertTrue(c.delete('/api/favorites/' + key).json['ok'])
        self.assertFalse(JsonStore(FAVORITES._path).contains(key))
        self.assertTrue(c.delete('/api/tracks/lyric', json={'key': key}).json['ok'])
        self.assertFalse(lyrics.exists())
        self.assertTrue(c.post('/api/tracks/lyric', json={'key': key}).json['ok'])
        self.assertTrue(lyrics.exists())
        self.assertTrue(c.post('/api/favorites', json={'key': key}).json['added'])
        self.assertTrue(c.delete('/api/favorites/' + key).json['ok'])

    def test_edit_song(self):
        import io
        import base64
        from backend.services.download import _backfill_downloads
        from backend.storage import DOWNLOADS_STORE, FAVORITES
        from backend.services.tags import read_tags, tag_download
        from backend.services.local import _local_media_path
        from backend.registry import REGISTRY
        from backend.services import tags

        c = self.client
        path = self.folder / 'Test.mp3'
        path.write_bytes((bytes.fromhex('fffb9064') + bytes(413)) * 40)
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        fields = dict(song_name='原曲', singers='原唱', album='原专辑')
        with patch.object(tags, 'fetch_cover', return_value=png):
            self.assertTrue(tag_download(path, dict(fields, ext='mp3', cover_url='https://example.invalid'), {}))
        self.assertEqual(read_tags(path), (fields, png))
        path.with_suffix('.lrc').write_text('lyrics')
        _backfill_downloads()
        record = DOWNLOADS_STORE.get(str(path))
        i = record['download_id']
        key = c.post('/api/favorites', json={'download_id': i}).json['key']
        token = c.post(f'/api/favorites/{key}/resolve').json['token']
        url = f'/api/downloads/{i}/metadata'
        original = path.read_bytes()
        info = c.get(url).json
        self.assertEqual(info['song_name'], '原曲')
        self.assertEqual(c.get(f'/api/downloads/{i}/cover').data, png)
        data = dict(revision=info['revision'], song_name='新歌', singers='新歌手', album='新专辑', rename='true')
        target = self.folder / '新歌 - 新歌手.mp3'
        target.write_bytes(b'other')
        self.assertEqual(c.post(url, data=data).status_code, 400)
        self.assertEqual(target.read_bytes(), b'other')
        target.unlink()
        self.assertEqual(c.post(url, data=dict(data, cover=(io.BytesIO(b'bad'), 'bad.png'))).status_code, 400)
        with patch.object(FAVORITES, 'replace', side_effect=OSError('test rollback')):
            with self.assertLogs(level='ERROR'):
                self.assertEqual(c.post(url, data=data).status_code, 500)
        self.assertFalse(target.exists())
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(path.with_suffix('.lrc').exists())
        self.assertTrue(DOWNLOADS_STORE.contains(str(path)))
        saved = c.post(url, data=dict(data, cover=(io.BytesIO(png), 'art.png')))
        self.assertEqual(saved.status_code, 200, saved.json)
        self.assertFalse(path.exists())
        self.assertFalse(path.with_suffix('.lrc').exists())
        self.assertEqual(target.with_suffix('.lrc').read_text(), 'lyrics')
        self.assertEqual(read_tags(target)[0]['album'], '新专辑')
        self.assertEqual(FAVORITES.get(key)['song_name'], '新歌')
        self.assertEqual(_local_media_path(dict(key=key)), str(target))
        self.assertEqual(c.get(f'/api/lyric/{token}').json['lyric'], 'lyrics')
        self.assertEqual(c.post(url, data=data).status_code, 400)
        self.assertEqual(DOWNLOADS_STORE.get(str(target))['download_id'], i)
        self.assertFalse(DOWNLOADS_STORE.contains(str(path)))
        self.assertTrue(c.delete('/api/favorites/' + key).json['ok'])
        self.assertTrue(c.delete('/api/downloads/' + i).json['ok'])
