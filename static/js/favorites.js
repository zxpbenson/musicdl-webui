import { $, esc, toast } from './utils.js';
import { request } from './api.js';
import { state, syncState, fileFor } from './store.js';
import { actButtons, wireActs, busy, paintAll } from './actions.js';
import { choose } from './player.js';
import { toggleLyric } from './lyrics.js';

const changing = new Set();

export async function toggleFavorite(track, btn) {
  if (!track?.key || changing.has(track.key)) return;
  const { key, token } = track;
  const download_id = fileFor(track)?.download_id;
  changing.add(key);
  busy(btn, true);
  try {
    if (state.favorites.has(key)) {
      await request('/api/favorites/' + encodeURIComponent(key), 'DELETE');
      state.favorites.delete(key);
      paintAll();
      toast('已取消收藏');
    } else {
      const result = await request('/api/favorites', 'POST', { key, download_id, token });
      if (!result.ok) throw new Error('收藏失败');
      toast('已收藏');
    }
    await syncState();
  } catch (err) {
    toast(err.message);
  } finally {
    changing.delete(key);
    busy(btn, false);
  }
}

export function renderFavorites(toggleDownload) {
  const favItems = [...state.favoriteRows.values()];
  const list = $('#favList');
  if (!favItems.length) {
    list.innerHTML = '<li class="dl-empty">还没有收藏</li>';
    return;
  }
  list.querySelector('.dl-empty')?.remove();
  favItems.forEach((f, i) => {
    const existing = list.querySelector(`.fav-item[data-key="${CSS.escape(f.key)}"]`);
    if (existing) {
      existing.querySelector('.fav-name').textContent = f.song_name;
      existing.querySelector('.fav-artist').textContent = f.singers + ' · ' + (f.source_label || f.source);
      return;
    }
    const li = document.createElement('li');
    li.className = 'fav-item';
    li.dataset.key = f.key;
    li.innerHTML = `
      <div class="fav-text">
        <div class="fav-name">${esc(f.song_name)}</div>
        <div class="fav-artist">${esc(f.singers)} · ${esc(f.source_label || f.source)}</div>
      </div>
      <div class="fav-acts acts">${actButtons()}</div>`;
    wireActs(li, {
      play: () => choose('favorites', f),
      fav: btn => toggleFavorite(f, btn),
      download: btn => toggleDownload(f, btn),
      lyric: btn => toggleLyric(f, btn),
    });
    list.insertBefore(li, list.children[i] || null);
  });
}
