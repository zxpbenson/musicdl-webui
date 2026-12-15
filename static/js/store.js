import { request } from './api.js';

export const state = {
  results: new Map(),
  favorites: new Map(),
  favoriteRows: new Map(), // keep the page's order even when a star is toggled off
  lyricMarks: new Map(),
  removing: new Set(),
  downloads: new Map(),
  active: new Set(), // track keys, including the interval before a task ID arrives
  current: null,
};

const changes = new EventTarget();
export function subscribe(fn) {
  changes.addEventListener('change', fn);
}

let revision = 0;
export async function syncState() {
  const version = ++revision;
  const songs = [...state.results.values()];
  if (state.current?.token) songs.push(state.current);
  const tokens = [...new Set(songs.map(t => t.token))];
  const [favorites, downloads, marks] = await Promise.allSettled([
    request('/api/favorites'),
    request('/api/downloads'),
    tokens.length ? request('/api/tracks/local', 'POST', { tokens }) : null,
  ]);
  if (version !== revision) return;
  if (favorites.value) {
    state.favorites = new Map(favorites.value.items.map(f => [f.key, f]));
    const added = [];
    for (const [key, item] of state.favorites) {
      const row = state.favoriteRows.get(key);
      if (row) Object.assign(row, item);
      else added.push([key, item]);
    }
    state.favoriteRows = new Map([...added, ...state.favoriteRows]);
  }
  if (downloads.value) state.downloads = new Map(downloads.value.items.map(d => [d.download_id, d]));
  for (const song of songs) {
    if (marks.value?.local?.[song.token] === undefined) continue;
    song.local = marks.value.local[song.token];
    song.local_id = marks.value.ids?.[song.token];
    song.lyric = marks.value.lyric?.[song.token];
  }
  changes.dispatchEvent(new Event('change'));
}

export function fileFor(t) {
  if (!t) return;
  const id = t.download_id || t.local_id || state.favorites.get(t.key)?.local_id;
  return state.downloads.get(id) || [...state.downloads.values()].find(d => d.key === t.key);
}

export function hasLyric(t) {
  if (!t) return false;
  return state.lyricMarks.get(t.key) ?? fileFor(t)?.lyric ?? state.favorites.get(t.key)?.lyric ?? !!t.lyric;
}
