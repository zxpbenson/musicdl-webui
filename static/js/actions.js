import { $, audio } from './utils.js';
import { state, fileFor, hasLyric } from './store.js';

const ICON_PLAY = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>`;
const ICON_PAUSE = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M7 5h4v14H7zM13 5h4v14h-4z" fill="currentColor"/></svg>`;
const ICON_DL = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M12 3v10m0 0l-4-4m4 4l4-4M5 19h14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const ICON_STAR = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M12 3.6l2.7 5.7 6.2.9-4.5 4.3 1.1 6.1-5.5-3-5.5 3 1.1-6.1L3.1 10.2l6.2-.9z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>`;
function actButtons({ withPlay = true } = {}) {
  return `
    ${withPlay ? `<button class="act act-play" title="播放">${ICON_PLAY}</button>` : ''}
    <button class="act act-fav" title="收藏">${ICON_STAR}</button>
    <button class="act act-dl" title="下载">${ICON_DL}</button>
    <button class="act act-lyric" title="保存歌词">词</button>`;
}


function onAir(x) {
  const t = state.current;
  return !!t && !audio.paused && (x.key ? x.key === t.key : x.downloadId === t.download_id);
}

function busy(btn, on) { if (btn) btn.classList.toggle('busy', on); }

function paintActs(el, track) {
  const key = track?.key;
  const file = fileFor(track);
  const pending = state.active.has(key) || track?.downloading;
  const playing = !!key && onAir({ key });
  el.classList.toggle('playing', playing);
  const play = el.querySelector('.act-play');
  if (play) {
    play.classList.toggle('on', playing);
    play.innerHTML = playing ? ICON_PAUSE : ICON_PLAY;
    play.title = playing ? '暂停' : '播放';
    play.disabled = !!track?.downloading;
  }
  function toggle(role, selected, title, disabled = false) {
    const button = el.querySelector('.act-' + role);
    if (button.dataset.armed && !selected) disarm(button);
    button.classList.toggle('on', selected);
    button.setAttribute('aria-pressed', String(selected));
    button.title = title;
    button.disabled = !key || !!disabled;
  }
  const starred = state.favorites.has(key);
  toggle('fav', starred, starred ? '取消收藏' : '收藏', track?.downloading);
  toggle('dl', !!file || !!pending, pending ? '下载中…' : file ? '删除本地音频' : '下载歌曲',
    pending || state.removing.has(key));
  const lyric = hasLyric(track);
  toggle('lyric', lyric, lyric ? '删除本地歌词' : '保存歌词', track?.downloading);
}

/* handlers differ per list, the button wiring does not */
function wireActs(el, ctx) {
  const q = (r) => el.querySelector('.act-' + r);
  const on = (role, fn) => {
    const btn = q(role);
    if (btn && fn) btn.onclick = (e) => { e.stopPropagation(); if (!btn.disabled) fn(btn); };
    return btn;
  };
  on('play', ctx.play);
  on('fav', ctx.fav);
  on('dl', ctx.download);
  on('lyric', ctx.lyric);
  el.ondblclick = (e) => { if (!e.target.closest('.acts') && ctx.play && !q('play')?.disabled) ctx.play(q('play')); };
}

function paintAll() {
  for (const row of document.querySelectorAll('.row[data-token]')) {
    paintActs(row, state.results.get(row.dataset.token));
  }
  for (const row of document.querySelectorAll('.fav-item[data-key]')) {
    paintActs(row, state.favoriteRows.get(row.dataset.key));
  }
  for (const row of document.querySelectorAll('.dl-item[data-id]')) {
    paintActs(row, row._dl);
  }
  paintActs($('#player'), state.current);
}

function resetDeleteConfirmation() {
  document.querySelectorAll('.act[data-armed]').forEach(disarm);
}

// The confirmation belongs to one button and one exact resource.
function arm(btn, target, run) {
  if (btn.dataset.armed === target) {
    disarm(btn);
    run();
    return;
  }
  resetDeleteConfirmation();
  btn.dataset.armed = target;
  btn.classList.add('armed');
  btn.textContent = '确认';
  btn._armTimer = setTimeout(() => disarm(btn), 3000);
}

function disarm(btn) {
  clearTimeout(btn._armTimer);
  delete btn.dataset.armed;
  btn.classList.remove('armed');
  btn.innerHTML = btn.classList.contains('act-dl') ? ICON_DL : '词';
}

export { ICON_DL, actButtons, busy, wireActs, paintAll, resetDeleteConfirmation, arm };
