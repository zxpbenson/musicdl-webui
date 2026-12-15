import { state } from './store.js';

let source = 'search';
let cursor = null;
let mode = 'sequence';

export function origin() {
  return source;
}

export function isQueue() {
  return source !== 'search';
}

export function shouldRepeat() {
  return isQueue() && mode === 'repeat';
}
let history = [];
let position = -1;

function id(track) {
  return source === 'downloads' ? track?.download_id : track?.key;
}

function restartHistory() {
  history = cursor ? [id(cursor)] : [];
  position = history.length - 1;
}

export function setMode(value) {
  mode = value;
  restartHistory();
}

export function select(origin, track) {
  source = origin;
  cursor = track;
  restartHistory();
}

export function adjacent(direction) {
  if (!cursor || !isQueue()) return;
  const list = source === 'favorites'
    ? [...state.favoriteRows.values()].filter(t => state.favorites.has(t.key) || t.key === cursor.key)
    : [...state.downloads.values()];
  if (mode !== 'shuffle') {
    const index = list.findIndex(t => id(t) === id(cursor));
    if (index < 0) return;
    const next = list[index + direction];
    if (next) cursor = next;
    return next;
  }

  // Revisit actual history before choosing another song. Removed files are skipped.
  const available = new Map(list.map(t => [id(t), t]));
  for (let i = position + direction; i >= 0 && i < history.length; i += direction) {
    const next = available.get(history[i]);
    if (next) {
      position = i;
      cursor = next;
      return next;
    }
  }
  if (direction < 0) return;
  for (const played of history) available.delete(played);
  if (!available.size) return;
  const remaining = [...available.values()];
  cursor = remaining[Math.floor(Math.random() * remaining.length)];
  history.push(id(cursor));
  position = history.length - 1;
  return cursor;
}

export function resetCursor() {
  cursor = state.current;
  if (cursor && cursor.origin !== source) {
    select(cursor.origin, cursor);
    return;
  }
  const i = cursor ? history.indexOf(id(cursor)) : -1;
  if (i < 0) restartHistory();
  else position = i;
}
