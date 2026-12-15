import { $, esc, toast } from './utils.js';
import { events, request, resolveFavorite } from './api.js';
import { state, syncState, fileFor } from './store.js';
import { actButtons, paintAll, wireActs, arm, busy } from './actions.js';
import { choose, stopPlayback } from './player.js';
import { toggleFavorite } from './favorites.js';
import { setDownloadCount } from './drawer.js';
import { toggleLyric } from './lyrics.js';

import { openEditor } from './editor.js';

const rows = new Map();

function addDlItem(rec) {
  const list = $('#dlList');
  const empty = list.querySelector('.dl-empty'); if (empty) empty.remove();
  const li = document.createElement('li');
  li.className = 'dl-item' + (rec.failed ? ' error' : '');
  li.dataset.id = rec.download_id || '';
  li._dl = rec;
  li.innerHTML = `
    <div class="dl-row">
      <div class="dl-text">
        <div class="dl-name">${esc(rec.song_name)}</div>
        <div class="dl-artist">${esc(rec.singers) || '—'}</div>
      </div>
      <div class="dl-meta"><span class="prog">准备中…</span><span class="s"></span></div>
      <div class="dl-acts acts">${actButtons()}
        <button class="act act-edit" title="编辑歌曲信息" aria-label="编辑歌曲信息" hidden>
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="m4 16 12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1zM14 6l4 4"/></svg>
        </button>
      </div>
    </div>
    <div class="dl-bar"><i></i></div>`;
  li.querySelector('.act-edit').onclick = () => openEditor(li._dl);
  wireActs(li, {
    play: () => choose('downloads', li._dl),
    download: btn => toggleDownload(li._dl, btn),
    fav: btn => toggleFavorite(li._dl, btn),
    lyric: btn => toggleLyric(li._dl, btn),
  });
  list.prepend(li);
  rows.set(rec.download_id, li);
  updateBadge();
  return li;
}

function mb(b) { return (b / 1048576).toFixed(1) + 'MB'; }

function updateBadge() {
  const count = [...rows.values()].filter(row => !row._dl.removed && !row._dl.failed).length;
  setDownloadCount(count);
  if (!rows.size) $('#dlList').innerHTML = '<li class="dl-empty">还没有下载</li>';
}

function retainRow(item) {
  item.classList.add('removed');
  item.querySelector('.act-edit').hidden = true;
  item._dl = { ...item._dl, download_id: undefined, removed: true, local: false };
  item.querySelector('.prog').textContent = '';
  item.querySelector('.s').textContent = '已删除';
}

function rowFor(record) {
  const id = record.download_id;
  if (rows.has(id)) return rows.get(id);
  for (const [oldId, item] of rows) {
    if (item._dl.key === record.key && (item._dl.removed || item._dl.failed)) {
      rows.delete(oldId);
      rows.set(id, item);
      item.dataset.id = id;
      return item;
    }
  }
  return addDlItem(record);
}

function finish(item, record) {
  item._dl = record;
  item.classList.remove('error', 'removed');
  item.classList.add('done');
  item.querySelector('.act-edit').hidden = false;
  item.querySelector('.dl-name').textContent = record.song_name;
  item.querySelector('.dl-artist').textContent = record.singers || '—';
  item.querySelector('.prog').textContent = record.total ? mb(record.total) : '';
  item.querySelector('.s').textContent = '已下载';
}

export function renderDownloads() {
  for (const [id, item] of rows) {
    if (item.classList.contains('done') && !state.downloads.has(id)) retainRow(item);
  }
  for (const record of [...state.downloads.values()].reverse()) {
    const item = rowFor(record);
    finish(item, record);
  }
  // Follow the visible order after a deleted file is downloaded again.
  const ordered = [...$('#dlList').children]
    .map(row => row._dl)
    .filter(d => d?.download_id && state.downloads.has(d.download_id));
  state.downloads = new Map(ordered.map(d => [d.download_id, d]));
  updateBadge();
}

export function toggleDownload(track, btn) {
  if (!track || state.active.has(track.key) || state.removing.has(track.key)) return;
  const file = fileFor(track);
  if (file) removeFile(file.download_id, btn);
  else startDownload(track);
}

async function startDownload(track) {
  state.active.add(track.key);
  paintAll();
  try {
    const token = track.token || (await resolveFavorite(track)).token;
    const { download_id: id } = await request('/api/download', 'POST', { token });
    if (!id) throw new Error('下载启动失败');
    const existing = rows.get(id);
    if (existing?.classList.contains('done')) {
      state.active.delete(track.key);
      await syncState();
      return;
    }
    const record = { key: track.key, token, song_name: track.song_name, singers: track.singers,
      download_id: id, downloading: true };
    const item = rowFor(record);
    item._dl = record;
    item.classList.remove('error', 'done', 'removed');
    item.querySelector('.s').textContent = '';
    item.querySelector('.prog').textContent = '准备中…';
    updateBadge();
    paintAll();
    trackDownload(id, item, track);
  } catch (err) {
    state.active.delete(track.key);
    toast(err.message);
    paintAll();
  }
}

function trackDownload(id, item, track) {
  const status = item.querySelector('.s');
  const progress = item.querySelector('.prog');
  let retries = 0;

  function fail(message) {
    state.active.delete(track.key);
    if (!state.downloads.has(id)) {
      item.classList.add('error');
      item._dl = { ...item._dl, download_id: undefined, downloading: false, failed: true };
      updateBadge();
      progress.textContent = '失败';
      status.textContent = message;
    }
    paintAll();
  }

  function connect() {
    const stream = events(`/api/download/${id}/progress`);
    stream.addEventListener('progress', event => {
      const data = JSON.parse(event.data);
      retries = 0;
      if (data.status === 'error') {
        stream.close();
        fail(data.message || '下载失败');
        return;
      }
      if (data.status === 'done') {
        stream.close();
        state.active.delete(track.key);
        track.local = true;
        if (state.current?.key === track.key) state.current.local = true;
        const record = { ...item._dl, total: data.total || data.downloaded, downloading: false };
        state.downloads = new Map([[id, record], ...state.downloads]);
        finish(item, record);
        paintAll();
        toast('下载完成：' + (data.name || track.song_name));
        syncState();
        return;
      }
      const { total, downloaded = 0, speed } = data;
      const pct = total ? Math.min(100, downloaded / total * 100) : 8;
      item.querySelector('.dl-bar i').style.width = pct + '%';
      progress.textContent = mb(downloaded) + (total ? ' / ' + mb(total) : '');
      status.textContent = speed ? mb(speed) + '/s' : '';
    });
    stream.onerror = event => {
      stream.close();
      if (event.data || ++retries > 3) {
        fail(event.data ? '任务已失效' : '连接中断，请重试');
        syncState();
        return;
      }
      status.textContent = '正在重连…';
      setTimeout(connect, 500 * 2 ** (retries - 1));
    };
  }
  connect();
}

function removeFile(id, btn) {
  if (!state.downloads.has(id) || btn.classList.contains('busy')) return;
  const record = state.downloads.get(id);
  arm(btn, 'audio:' + id, async () => {
    state.removing.add(record.key);
    paintAll();
    busy(btn, true);
    try {
      if (fileFor(state.current)?.download_id === id) {
        stopPlayback();
      }
      await request('/api/downloads/' + id, 'DELETE');
      if (state.current?.download_id === id) stopPlayback();
      state.downloads.delete(id);
      const row = rows.get(id);
      if (row) retainRow(row);
      updateBadge();
      paintAll();
      toast('本地音频已删除');
      await syncState();
    } catch (err) {
      toast(err.message);
    } finally {
      state.removing.delete(record.key);
      busy(btn, false);
      paintAll();
    }
  });
}
