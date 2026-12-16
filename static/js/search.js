import { $, activeSources, esc, toast, readPreference, savePreference } from './utils.js';
import { events, request } from './api.js';
import { state } from './store.js';
import { actButtons, paintAll, wireActs } from './actions.js';
import { choose } from './player.js';
import { toggleFavorite } from './favorites.js';
import { toggleDownload } from './downloads.js';
import { toggleLyric } from './lyrics.js';

let searchES = null;
export async function loadSources() {
  const sources = await request('/api/sources');
  let saved;
  try { saved = JSON.parse(readPreference('sources')); } catch { /* invalid preference */ }
  const selected = Array.isArray(saved) ? sources.filter(src => saved.includes(src.id)) : [];
  if (!selected.length) selected.push(...sources.filter(src => src.default));
  if (!selected.length && sources.length) selected.push(sources[0]);
  const wrap = $('#chips');
  function summarize() {
    const labels = [...wrap.querySelectorAll('.on')].map(el => el.textContent);
    $('#sourceSummary').textContent = labels.length > 1 ? labels.length + ' 个已选' : labels[0] || '';
    $('#sourceToggle').title = labels.join('、');
  }
  wrap.innerHTML = '';
  sources.forEach(src => {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'chip' + (selected.includes(src) ? ' on' : '');
    chip.setAttribute('aria-pressed', String(selected.includes(src)));
    chip.dataset.id = src.id;
    chip.textContent = src.label || src.id;
    chip.onclick = () => {
      chip.classList.toggle('on');
      if (!activeSources().length) chip.classList.add('on');
      chip.setAttribute('aria-pressed', String(chip.classList.contains('on')));
      summarize();
      savePreference('sources', JSON.stringify(activeSources()));
    };
    wrap.appendChild(chip);
  });
  summarize();
}

/* ------------------------------------------------------------------ */
/* search (real-time SSE stream)                                       */
/* ------------------------------------------------------------------ */
$('#searchForm').addEventListener('submit', (e) => { e.preventDefault(); runSearch(); });

function runSearch() {
  const q = $('#searchInput').value.trim();
  if (!q) return;
  if (searchES) { searchES.close(); searchES = null; }

  state.results = new Map();
  $('#results').innerHTML = '';
  $('#placeholder').hidden = true;
  $('#resultsHead').hidden = false;
  $('#searchBtn').disabled = true;

  const srcs = activeSources();
  let count = 0;
  let finished = false;
  setStatus(true, '搜索中…');

  const url = `/api/search?q=${encodeURIComponent(q)}&sources=${srcs.join(',')}`;
  const es = events(url);
  searchES = es;

  es.addEventListener('result', (ev) => {
    const t = JSON.parse(ev.data);
    state.results.set(t.token, t);
    addRow(t);
    count++;
    setStatus(true, `已找到 ${count} 首…`);
  });
  es.addEventListener('done', () => {
    finished = true;
    es.close(); searchES = null;
    $('#searchBtn').disabled = false;
    if (count === 0) {
      $('#resultsHead').hidden = true;
      $('#placeholder').hidden = false;
      $('#placeholder').querySelector('h2').textContent = '没有找到结果';
      $('#placeholder').querySelector('p').textContent = '换个关键词，或在上方启用更多音乐源。';
      setStatus(false, '');
    } else {
      setStatus(false, `共 ${count} 首`);
    }
  });
  es.onerror = () => {
    if (finished) return;
    es.close(); searchES = null;
    $('#searchBtn').disabled = false;
    setStatus(false, count ? `共 ${count} 首` : '');
    if (count === 0) toast('搜索连接中断，请重试');
  };
}

function setStatus(busy, text) {
  const el = $('#searchStatus');
  el.innerHTML = (busy ? '<span class="spin"></span>' : '') + (text || '');
}

function addRow(t) {
  const li = document.createElement('li');
  li.className = 'row';
  li.dataset.token = t.token;
  li.dataset.key = t.key;
  const cover = t.cover_url
    ? `<img src="/api/cover/${t.token}" loading="lazy" onerror="this.style.display='none';this.nextElementSibling.style.display='grid'"><span class="ph" style="display:none">♪</span>`
    : `<span class="ph">♪</span>`;
  li.innerHTML = `
    <div class="r-cover">
      ${cover}
      <span class="eq"><i></i><i></i><i></i></span>
    </div>
    <div class="r-title">
      <div class="name">${esc(t.song_name)}</div>
      <div class="artist">${esc(t.singers)}</div>
    </div>
    <div class="r-album">${esc(t.album) || '—'}</div>
    <div class="r-dur">${esc(t.duration) || '—'}</div>
    <div class="r-size ${t.lossless ? 'lossless' : ''}">${esc(t.file_size) || '—'}</div>
    <div class="r-src"><span class="tag">${esc(t.source)}</span></div>
    <div class="r-act acts">${actButtons()}</div>`;
  wireActs(li, {
    play: () => choose('search', t),
    fav: btn => toggleFavorite(t, btn),
    download: btn => toggleDownload(t, btn),
    lyric: btn => toggleLyric(t, btn),
  });
  $('#results').appendChild(li);
  paintAll();
}
