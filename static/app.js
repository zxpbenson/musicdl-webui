'use strict';

/* ------------------------------------------------------------------ */
/* state + refs                                                        */
/* ------------------------------------------------------------------ */
const $ = (s) => document.querySelector(s);
const audio = $('#audio');
const tracks = new Map();          // token -> payload
let queue = [];                    // ordered tokens (play order)
let currentToken = null;
let currentKey = null;             // key of the track on air, for star/list sync
let currentDownloadId = null;      // set when the player runs a local file
let searchES = null;
let sources = [];
let favItems = [];                 // favourites in list order
let favKeys = new Set();           // key -> favourited
let favByKey = new Map();          // key -> favourite record (local / lyric marks)
let dlById = new Map();            // download_id -> download record
let favMode = false;               // player walks favItems instead of queue
let favIndex = -1;

/* ------------------------------------------------------------------ */
/* sources / chips                                                     */
/* ------------------------------------------------------------------ */
async function loadSources() {
  sources = await fetch('/api/sources').then(r => r.json());
  const wrap = $('#chips');
  wrap.innerHTML = '';
  sources.forEach(src => {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'chip' + (src.default ? ' on' : '');
    chip.dataset.id = src.id;
    chip.innerHTML = `<span class="dot"></span>${src.label}`;
    chip.onclick = () => {
      chip.classList.toggle('on');
      if (!document.querySelectorAll('.chip.on').length) chip.classList.add('on');
    };
    wrap.appendChild(chip);
  });
}
function activeSources() {
  return [...document.querySelectorAll('.chip.on')].map(c => c.dataset.id);
}

/* ------------------------------------------------------------------ */
/* search (real-time SSE stream)                                       */
/* ------------------------------------------------------------------ */
$('#searchForm').addEventListener('submit', (e) => { e.preventDefault(); runSearch(); });

function runSearch() {
  const q = $('#searchInput').value.trim();
  if (!q) return;
  if (searchES) { searchES.close(); searchES = null; }

  tracks.clear(); queue = [];
  $('#results').innerHTML = '';
  $('#placeholder').hidden = true;
  $('#resultsHead').hidden = false;
  $('#searchBtn').disabled = true;

  const srcs = activeSources();
  const pending = new Set(srcs);
  let count = 0;
  let finished = false;
  setStatus(true, '搜索中…');

  const url = `/api/search?q=${encodeURIComponent(q)}&sources=${srcs.join(',')}`;
  const es = new EventSource(url);
  searchES = es;

  es.addEventListener('result', (ev) => {
    const t = JSON.parse(ev.data);
    tracks.set(t.token, t);
    queue.push(t.token);
    if (t.favorited) favKeys.add(t.key);
    addRow(t);
    count++;
    setStatus(true, `已找到 ${count} 首…`);
  });
  es.addEventListener('source_start', () => {});
  es.addEventListener('source_done', (ev) => {
    const d = JSON.parse(ev.data);
    pending.delete(d.source);
  });
  es.addEventListener('source_error', (ev) => {
    const d = JSON.parse(ev.data);
    pending.delete(d.source);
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

/* ------------------------------------------------------------------ */
/* one button set, four places                                         */
/* Each row of the search list, the download drawer, the favourites    */
/* drawer and the player bar renders the same five buttons and reads   */
/* their state from one painter, so a mark can never drift between     */
/* lists.                                                              */
/* ------------------------------------------------------------------ */
const ICON_PLAY = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>`;
const ICON_PAUSE = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M7 5h4v14H7zM13 5h4v14h-4z" fill="currentColor"/></svg>`;
const ICON_DL = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M12 3v10m0 0l-4-4m4 4l4-4M5 19h14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const ICON_STAR = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M12 3.6l2.7 5.7 6.2.9-4.5 4.3 1.1 6.1-5.5-3-5.5 3 1.1-6.1L3.1 10.2l6.2-.9z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>`;
const ICON_LINES = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M4 7h16M4 12h16M4 17h10" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>`;
const esc = (s) => (s || '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

/* play · favourite · download · lyric · delete (the bar has no play: it
   already has the transport button) */
function actButtons(withPlay = true) {
  return `
    ${withPlay ? `<button class="act act-play" title="播放">${ICON_PLAY}</button>` : ''}
    <button class="act act-fav" title="收藏">${ICON_STAR}</button>
    <button class="act act-dl" title="下载">${ICON_DL}</button>
    <button class="act act-lyric" title="保存歌词">词</button>
    <button class="act act-del" title="删除">✕</button>`;
}

/* the same song is "on air" whether it came from a row, a favourite or a file */
function onAir(x) {
  if (audio.paused || (!currentToken && !currentDownloadId)) return false;
  if (x.key && currentKey) return x.key === currentKey;
  if (x.downloadId) return x.downloadId === currentDownloadId;
  if (x.token) return x.token === currentToken;
  return false;
}

/* a second click while a request is in flight is ignored, not queued */
function busy(btn, on) { if (btn) btn.classList.toggle('busy', on); }

function paintActs(el, s) {
  const q = (r) => el.querySelector('.act-' + r);
  const playing = onAir(s.identity || {});
  el.classList.toggle('playing', playing);

  const play = q('play');
  if (play) {
    play.classList.toggle('on', playing);
    play.innerHTML = playing ? ICON_PAUSE : ICON_PLAY;
    play.title = playing ? '停止播放' : '播放';
    play.disabled = s.canPlay === false;
  }
  const fav = q('fav');
  if (fav) {
    fav.classList.toggle('on', !!s.favorited);
    fav.title = s.favorited ? '取消收藏' : (s.canFav ? '收藏' : '在搜索结果中收藏');
    fav.disabled = !s.favorited && !s.canFav;
  }
  const dl = q('dl');
  if (dl) {
    dl.classList.toggle('on', !!(s.local || s.downloading));
    dl.disabled = !!(s.local || s.downloading) || s.canDl === false;
    dl.title = s.local ? '已下载到本地' : s.downloading ? '下载中…' : '下载';
  }
  const lyric = q('lyric');
  if (lyric) {
    lyric.classList.toggle('on', !!s.lyric);
    lyric.disabled = !!s.lyric || s.canLyric === false;
    const hint = s.lyricHint || '没有可保存的歌词';
    lyric.title = s.lyric ? '歌词已保存' : s.canLyric === false ? hint : '保存歌词';
  }
  const del = q('del');
  if (del) {
    del.title = s.delTitle || '删除';
    del.disabled = !!s.delDisabled;
  }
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
  on('del', ctx.remove);
  el.ondblclick = (e) => { if (!e.target.closest('.acts') && ctx.play) ctx.play(q('play')); };
}

function togglePlay(identity, start) {
  if (onAir(identity)) { audio.pause(); return; }
  start();
}

/* repaint every mark from the stores, which are the only source of truth */
function paintAll() {
  document.querySelectorAll('.row[data-token]').forEach(el => {
    const t = tracks.get(el.dataset.token);
    if (!t) return;
    const fav = favKeys.has(t.key);
    paintActs(el, {
      identity: { token: t.token, key: t.key },
      favorited: fav, local: !!t.local, lyric: !!t.lyric, downloading: !!t.downloading,
      canFav: true, canLyric: t.has_lyric !== false,
      delTitle: fav ? '取消收藏' : '未收藏', delDisabled: !fav,
    });
  });

  document.querySelectorAll('.fav-item[data-key]').forEach(el => {
    const f = favByKey.get(el.dataset.key);
    if (!f) return;
    paintActs(el, {
      identity: { key: f.key },
      favorited: true, local: !!f.local, lyric: !!f.lyric,
      canFav: true, canLyric: f.has_lyric !== false,
      delTitle: '取消收藏',
    });
  });

  document.querySelectorAll('.dl-item[data-id]').forEach(el => {
    const d = dlById.get(el.dataset.id) || el._dl;
    if (!d) return;
    paintActs(el, {
      identity: { downloadId: d.download_id, key: d.key },
      favorited: !!d.favorited, local: !d.failed, lyric: !!d.lyric,
      downloading: !!d.downloading,
      canPlay: !d.failed, canFav: !!d.key, canDl: false,
      canLyric: !!(d.lyric || d.lyric_ready), lyricHint: '重新搜索后可保存歌词',
      delTitle: d.failed ? '从列表移除' : '删除本地文件',
    });
  });

  paintBar();
}

function paintBar() {
  const acts = $('#npActs');
  if (!acts) return;
  const dl = currentDownloadId ? dlById.get(currentDownloadId) : null;
  const fav = currentKey ? favByKey.get(currentKey) : null;
  const t = currentToken ? tracks.get(currentToken) : null;
  const live = !!(currentToken || currentDownloadId);
  paintActs($('#player'), {
    identity: { token: currentToken, key: currentKey, downloadId: currentDownloadId },
    favorited: fav ? true : (t ? !!t.favorited : false),
    local: dl ? !dl.failed : !!fav?.local || !!t?.local,
    lyric: dl ? !!dl.lyric : !!fav?.lyric || !!t?.lyric,
    downloading: dl ? !!dl.downloading : !!t?.downloading,
    canPlay: live,
    canFav: !!(currentToken || currentKey),
    canDl: !!currentToken && !currentDownloadId,
    canLyric: live && (dl ? !!dl.key : !!currentToken),
    delTitle: currentDownloadId ? '删除本地文件' : '取消收藏',
    delDisabled: !live || (!currentDownloadId && !(currentKey && favKeys.has(currentKey))),
  });
}

/* ------------------------------------------------------------------ */
/* result rows                                                         */
/* ------------------------------------------------------------------ */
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
    play: () => { favMode = false; togglePlay({ token: t.token, key: t.key }, () => play(t.token)); },
    fav: (btn) => toggleFavorite({ key: t.key, token: t.token }, btn),
    download: (btn) => startDownload(t.token, btn, t),
    lyric: (btn) => saveLyric(t.token, btn),
    // a search row owns nothing but its bookmark, so deleting means unstarring
    remove: (btn) => unfavorite(t.key, btn),
  });
  $('#results').appendChild(li);
  paintAll();
}

/* ------------------------------------------------------------------ */
/* playback + Web Audio visualizer                                     */
/* ------------------------------------------------------------------ */
let audioCtx = null, analyser = null, srcNode = null, vizData = null, vizRAF = null;

function ensureAudioGraph() {
  if (audioCtx) return;
  const AC = window.AudioContext || window.webkitAudioContext;
  audioCtx = new AC();
  srcNode = audioCtx.createMediaElementSource(audio);
  analyser = audioCtx.createAnalyser();
  analyser.fftSize = 128;
  analyser.smoothingTimeConstant = 0.8;
  srcNode.connect(analyser);
  analyser.connect(audioCtx.destination);
  vizData = new Uint8Array(analyser.frequencyBinCount);
  drawViz();
}

function play(token, meta) {
  const t = meta || tracks.get(token);
  if (!t) return;
  // the same track paused: resume it where it stopped instead of reloading
  if (token === currentToken && audio.getAttribute('src')) {
    if (audio.paused) {
      if (audioCtx?.state === 'suspended') audioCtx.resume();
      audio.play().catch(() => toast('无法播放该曲目'));
    }
    return;
  }
  currentToken = token;
  currentKey = t.key || null;
  currentDownloadId = null;
  ensureAudioGraph();
  if (audioCtx.state === 'suspended') audioCtx.resume();

  audio.src = `/api/stream/${token}`;
  audio.play().catch(() => toast('无法播放该曲目'));

  // now-playing meta
  $('#player').dataset.empty = 'false';
  $('#npTitle').textContent = t.song_name;
  $('#npArtist').textContent = t.singers;
  const cv = $('#npCover');
  cv.innerHTML = '<div class="np-cover-fallback">♪</div>';
  if (t.cover_url) {
    const img = new Image();
    img.onload = () => { cv.innerHTML = ''; cv.appendChild(img); };
    img.src = `/api/cover/${token}`;
  }

  document.querySelectorAll('.row.playing').forEach(r => r.classList.remove('playing'));
  document.querySelectorAll('.fav-item.playing').forEach(r => r.classList.remove('playing'));
  const row = document.querySelector(`.row[data-token="${token}"]`);
  if (row) row.classList.add('playing');
  if (currentKey) {
    const favRow = document.querySelector(`.fav-item[data-key="${CSS.escape(currentKey)}"]`);
    if (favRow) favRow.classList.add('playing');
  }

  loadLyrics(token);
}

/* the bar mirrors the same buttons for whatever is on air; play lives in the
   transport next to them */
$('#npActs').innerHTML = actButtons(false);
wireActs($('#player'), {
  fav: (btn) => toggleFavorite({ key: currentKey, token: currentToken }, btn),
  download: (btn) => startDownload(currentToken, btn),
  lyric: (btn) => {
    if (currentDownloadId) {
      saveDownloadLyric(dlById.get(currentDownloadId) || { download_id: currentDownloadId }, btn);
    } else {
      saveLyric(currentToken, btn);
    }
  },
  remove: (btn) => {
    if (currentDownloadId) {
      const li = document.querySelector(`.dl-item[data-id="${currentDownloadId}"]`);
      arm(btn, () => removeDownload(currentDownloadId, li, btn));
    } else if (currentKey) {
      unfavorite(currentKey, btn);
    }
  },
});

function step(dir) {
  if (favMode) {
    const next = favIndex + dir;
    if (next >= 0 && next < favItems.length) playFavorite(next);
    return;
  }
  if (!currentToken) return;
  const i = queue.indexOf(currentToken);
  const next = queue[i + dir];
  if (next) play(next);
}

$('#playBtn').onclick = () => {
  if (!currentToken && !currentDownloadId) { if (queue.length) play(queue[0]); return; }
  if (audio.paused) { if (audioCtx?.state === 'suspended') audioCtx.resume(); audio.play(); }
  else audio.pause();
};
$('#prevBtn').onclick = () => step(-1);
$('#nextBtn').onclick = () => step(1);
audio.addEventListener('ended', () => step(1));
audio.addEventListener('play', () => { syncPlayIcon(true); paintAll(); });
audio.addEventListener('pause', () => { syncPlayIcon(false); paintAll(); });

function syncPlayIcon(playing) {
  $('.ic-play').style.display = playing ? 'none' : 'block';
  $('.ic-pause').style.display = playing ? 'block' : 'none';
}

/* time + seek */
audio.addEventListener('loadedmetadata', () => { $('#durTime').textContent = fmt(audio.duration); });
audio.addEventListener('timeupdate', () => {
  const d = audio.duration || 0, c = audio.currentTime || 0;
  $('#curTime').textContent = fmt(c);
  const p = d ? (c / d) * 100 : 0;
  $('#seekFill').style.width = p + '%';
  $('#seekKnob').style.left = p + '%';
  syncLyric(c);
});
function fmt(s) { if (!isFinite(s)) return '0:00'; s = Math.floor(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }

dragControl($('#seekTrack'), (ratio) => { if (audio.duration) audio.currentTime = ratio * audio.duration; });
const volFill = $('#volFill');
audio.volume = 0.75;
dragControl($('#volTrack'), (ratio) => { audio.volume = ratio; volFill.style.width = (ratio * 100) + '%'; });

function dragControl(track, onSet) {
  const handle = (e) => {
    const rect = track.getBoundingClientRect();
    const x = (e.touches ? e.touches[0].clientX : e.clientX) - rect.left;
    onSet(Math.min(1, Math.max(0, x / rect.width)));
  };
  let dragging = false;
  const down = (e) => { dragging = true; handle(e); e.preventDefault(); };
  track.addEventListener('mousedown', down);
  track.addEventListener('touchstart', down, { passive: false });
  window.addEventListener('mousemove', (e) => dragging && handle(e));
  window.addEventListener('touchmove', (e) => dragging && handle(e), { passive: false });
  window.addEventListener('mouseup', () => dragging = false);
  window.addEventListener('touchend', () => dragging = false);
}

/* visualizer */
function drawViz() {
  const canvas = $('#viz'), ctx = canvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;
  // follow the layout width so the bars stay crisp after CSS resizes it
  const W = canvas.width = (canvas.clientWidth || 220) * dpr;
  const H = canvas.height = (canvas.clientHeight || 44) * dpr;
  const render = () => {
    vizRAF = requestAnimationFrame(render);
    ctx.clearRect(0, 0, W, H);
    const bars = 40;
    let data;
    if (analyser && !audio.paused) { analyser.getByteFrequencyData(vizData); data = vizData; }
    const grad = ctx.createLinearGradient(0, 0, W, 0);
    grad.addColorStop(0, '#FFB46B'); grad.addColorStop(1, '#FF6B9D');
    ctx.fillStyle = grad;
    const gap = 2 * dpr, bw = (W - gap * (bars - 1)) / bars;
    for (let i = 0; i < bars; i++) {
      let v;
      if (data) { v = (data[Math.floor(i * data.length / bars)] / 255); }
      else { v = 0.06 + 0.04 * Math.abs(Math.sin(Date.now() / 600 + i)); }
      const bh = Math.max(2 * dpr, v * H);
      const x = i * (bw + gap), y = (H - bh) / 2;
      const r = Math.min(bw / 2, 2 * dpr);
      roundRect(ctx, x, y, bw, bh, r); ctx.fill();
    }
  };
  render();
}
function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

/* ------------------------------------------------------------------ */
/* lyrics (synced LRC)                                                 */
/* ------------------------------------------------------------------ */
let lyricLines = [];   // {t, text}
let lyricActive = -1;

async function loadLyrics(token) {
  lyricLines = []; lyricActive = -1;
  const scroll = $('#lyricsScroll');
  scroll.innerHTML = '<div class="empty">加载歌词…</div>';
  try {
    const { lyric } = await fetch(`/api/lyric/${token}`).then(r => r.json());
    lyricLines = parseLRC(lyric);
    if (!lyricLines.length) { scroll.innerHTML = '<div class="empty">暂无歌词</div>'; return; }
    scroll.innerHTML = '';
    lyricLines.forEach((l, i) => {
      const d = document.createElement('div');
      d.className = 'lr'; d.dataset.i = i; d.textContent = l.text;
      d.onclick = () => { if (audio.duration) audio.currentTime = l.t; };
      scroll.appendChild(d);
    });
  } catch { scroll.innerHTML = '<div class="empty">暂无歌词</div>'; }
}
function parseLRC(text) {
  if (!text) return [];
  const out = [];
  for (const line of text.split('\n')) {
    const times = [...line.matchAll(/\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]/g)];
    const content = line.replace(/\[[^\]]*\]/g, '').trim();
    if (!content) continue;
    for (const m of times) {
      const t = (+m[1]) * 60 + (+m[2]) + (m[3] ? (+('0.' + m[3])) : 0);
      out.push({ t, text: content });
    }
  }
  return out.sort((a, b) => a.t - b.t);
}
function syncLyric(c) {
  if (!lyricLines.length) return;
  let idx = -1;
  for (let i = 0; i < lyricLines.length; i++) { if (lyricLines[i].t <= c + 0.2) idx = i; else break; }
  if (idx === lyricActive) return;
  lyricActive = idx;
  const scroll = $('#lyricsScroll');
  scroll.querySelectorAll('.lr.active').forEach(e => e.classList.remove('active'));
  const el = scroll.querySelector(`.lr[data-i="${idx}"]`);
  if (el) {
    el.classList.add('active');
    if ($('#lyricsPanel').classList.contains('open')) {
      const top = el.offsetTop - scroll.clientHeight / 2 + el.clientHeight / 2;
      scroll.scrollTo({ top, behavior: 'smooth' });
    }
  }
}
$('#lyricsToggle').onclick = () => {
  const p = $('#lyricsPanel');
  p.classList.toggle('open');
  $('#lyricsToggle').classList.toggle('on', p.classList.contains('open'));
  if (p.classList.contains('open')) $('#dlDrawer').classList.remove('open');
};
$('#lyricsClose').onclick = () => { $('#lyricsPanel').classList.remove('open'); $('#lyricsToggle').classList.remove('on'); };

/* ------------------------------------------------------------------ */
/* downloads                                                           */
/* ------------------------------------------------------------------ */
let dlCount = 0;
const fab = document.createElement('button');
fab.className = 'dl-fab'; fab.title = '下载列表';
fab.innerHTML = `${ICON_DL}<span class="badge">0</span>`;
fab.onclick = () => { $('#dlDrawer').classList.toggle('open'); $('#lyricsPanel').classList.remove('open'); };
document.body.appendChild(fab);
$('#dlClose').onclick = () => $('#dlDrawer').classList.remove('open');

document.querySelectorAll('.dl-tab').forEach(tab => {
  tab.onclick = () => {
    document.querySelectorAll('.dl-tab').forEach(t => t.classList.toggle('on', t === tab));
    $('#dlList').hidden = tab.dataset.tab !== 'downloads';
    $('#favList').hidden = tab.dataset.tab !== 'favorites';
    if (tab.dataset.tab === 'favorites') loadFavorites();
  };
});

/* ------------------------------------------------------------------ */
/* cross-list state                                                    */
/* The same song can be on screen three times (search row, favourites, */
/* downloads) and the player bar shows what is on air. Every mutation  */
/* calls syncState(), which re-reads both stores from the server, and  */
/* paintAll() repaints every button from that data -- one source of    */
/* truth, so no list can keep a stale mark.                            */
/* ------------------------------------------------------------------ */
async function syncState() {
  await Promise.all([loadFavorites(), syncDownloads(), syncLocalMarks()]);
  paintAll();
}

/* every finished download, with the favourite / lyric marks the server derives */
async function syncDownloads() {
  try {
    const data = await fetch('/api/downloads').then(r => r.json());
    dlById = new Map((data.items || []).map(d => [d.download_id, d]));
  } catch { /* 标记稍后会在下一次同步时修正 */ }
}

/* ↓ and 词 on search rows: is this track already on disk? */
async function syncLocalMarks() {
  const tokens = [...tracks.keys()];
  if (!tokens.length) return;
  try {
    const { local, lyric } = await fetch('/api/tracks/local', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tokens })
    }).then(r => r.json());
    Object.keys(local || {}).forEach(token => {
      const t = tracks.get(token);
      if (!t) return;
      t.local = !!local[token];
      t.lyric = !!lyric?.[token];
      if (!t.local) t.downloading = false;
    });
  } catch { /* 同上 */ }
}

/* ------------------------------------------------------------------ */
/* favourites                                                          */
/* ------------------------------------------------------------------ */
async function loadFavorites() {
  try {
    const data = await fetch('/api/favorites').then(r => r.json());
    favItems = data.items || [];
    favKeys = new Set(favItems.map(f => f.key));
    favByKey = new Map(favItems.map(f => [f.key, f]));
    renderFavorites();
  } catch { /* 列表拿不到不影响搜索与播放 */ }
}

function renderFavorites() {
  const list = $('#favList');
  list.innerHTML = favItems.length ? '' : '<li class="dl-empty">还没有收藏</li>';
  favItems.forEach((f, i) => {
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
      play: () => {
        if (onAir({ key: f.key })) { audio.pause(); return; }
        favMode = true; favIndex = i;
        playFavorite(i);
      },
      fav: (btn) => unfavorite(f.key, btn),   // everything here is favourited
      download: async (btn) => {
        busy(btn, true);
        const res = await resolveFavorite(f);
        busy(btn, false);
        if (res) startDownload(res.token, btn, f);
      },
      lyric: async (btn) => {
        busy(btn, true);
        const res = await resolveFavorite(f);
        busy(btn, false);
        if (res) saveLyric(res.token, btn);
      },
      remove: (btn) => unfavorite(f.key, btn),
    });
    list.appendChild(li);
  });
  paintAll();
}

async function toggleFavorite(ctx, btn) {
  if (!ctx?.key) return;
  if (btn?.classList.contains('busy')) return;
  if (favKeys.has(ctx.key)) { await unfavorite(ctx.key, btn); return; }
  if (!ctx.token) { toast('请先在搜索结果中收藏'); return; }
  busy(btn, true);
  try {
    const res = await fetch('/api/favorites', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: ctx.token })
    }).then(r => r.json());
    if (!res.ok) { toast(res.error || '收藏失败'); return; }
    toast('已收藏');
  } catch { toast('收藏失败'); return; }
  finally { busy(btn, false); }
  await syncState();
}

async function unfavorite(key, btn) {
  if (!key || btn?.classList.contains('busy')) return;
  busy(btn, true);
  try {
    await fetch(`/api/favorites/${encodeURIComponent(key)}`, { method: 'DELETE' });
    toast('已取消收藏');
  } catch { toast('操作失败'); return; }
  finally { busy(btn, false); }
  await syncState();
}

async function resolveFavorite(f) {
  try {
    const res = await fetch(`/api/favorites/${encodeURIComponent(f.key)}/resolve`, { method: 'POST' })
      .then(r => r.json());
    if (res.ok) return res;
    if (res.reason === 'not_found') toast(`「${f.song_name}」暂时无法解析，可能已下架`);
    else if (res.reason === 'source_down') toast('音源暂时不可用');
    else toast('无法播放该曲目');
    return null;
  } catch { toast('解析失败'); return null; }
}

async function playFavorite(i) {
  const f = favItems[i];
  if (!f) return;
  const li = document.querySelector(`.fav-item[data-key="${CSS.escape(f.key)}"]`);
  const btn = li?.querySelector('.act-play');
  if (li) { li.classList.add('busy'); li.classList.remove('unavailable'); }
  busy(btn, true);
  const res = await resolveFavorite(f);
  busy(btn, false);
  if (li) li.classList.remove('busy');
  if (!res) { if (li) li.classList.add('unavailable'); return; }
  play(res.token, f);
}

/* drop a failed download row -- it has no file behind it to delete */
function dropFailedRow(li) {
  li.remove();
  dlCount = Math.max(0, dlCount - 1);
  fab.querySelector('.badge').textContent = dlCount;
  if (!dlCount) fab.classList.remove('has');
  if (!$('#dlList').children.length) {
    $('#dlList').innerHTML = '<li class="dl-empty">还没有下载</li>';
  }
}

/* deleting files is irreversible, so it asks for a second tap */
function arm(btn, run) {
  if (btn?.dataset.armed) { disarm(btn); run(); return; }
  if (!btn) { run(); return; }
  btn.dataset.armed = '1';
  btn.classList.add('armed');
  btn.textContent = '确认';
  clearTimeout(btn._armTimer);
  btn._armTimer = setTimeout(() => disarm(btn), 3000);
}
function disarm(btn) {
  if (!btn) return;
  clearTimeout(btn._armTimer);
  delete btn.dataset.armed;
  btn.classList.remove('armed');
  btn.textContent = '✕';
}

async function saveLyric(token, btn) {
  if (!token || btn?.classList.contains('busy')) return;
  busy(btn, true);
  try {
    const res = await fetch(`/api/lyric/${token}/save`, { method: 'POST' }).then(r => r.json());
    toast(res.error || `歌词已保存：${res.name}`);
    if (!res.error) await syncState();
  } catch {
    toast('歌词保存失败');
  } finally {
    busy(btn, false);
  }
}

async function saveDownloadLyric(d, btn) {
  if (!d?.download_id || btn?.classList.contains('busy')) return;
  busy(btn, true);
  try {
    const res = await fetch(`/api/downloads/${d.download_id}/lyric`, { method: 'POST' })
      .then(r => r.json());
    toast(res.error || `歌词已保存：${res.name}`);
    if (!res.error) await syncState();
  } catch {
    toast('歌词保存失败');
  } finally {
    busy(btn, false);
  }
}

function startDownload(token, btn, meta) {
  // favourite tokens never enter `tracks`, so the caller passes the meta
  const t = meta || tracks.get(token);
  if (!t || !token) return;
  if (btn?.classList.contains('busy') || t.downloading || t.local) return;
  t.downloading = true;
  busy(btn, true);
  paintAll();
  fetch('/api/download', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token })
  }).then(r => r.json()).then(res => {
    if (res.error) { toast(res.error); t.downloading = false; return; }
    const item = addDlItem({
      download_id: res.download_id, key: t.key,
      song_name: t.song_name, singers: t.singers, downloading: true,
    });
    trackDownload(res.download_id, item, t);
  }).catch(() => {
    toast('下载启动失败'); t.downloading = false;
  }).finally(() => {
    busy(btn, false);
    paintAll();
  });
}

function addDlItem(rec) {
  const list = $('#dlList');
  const empty = list.querySelector('.dl-empty'); if (empty) empty.remove();
  const li = document.createElement('li');
  li.className = 'dl-item' + (rec.failed ? ' error' : '');
  li.dataset.id = rec.download_id || '';
  li._dl = {
    download_id: rec.download_id, key: rec.key || '',
    song_name: rec.song_name || '', singers: rec.singers || '',
    favorited: !!rec.favorited, lyric: !!rec.lyric,
    downloading: !!rec.downloading, failed: !!rec.failed,
  };
  li.innerHTML = `
    <div class="dl-row">
      <div class="dl-text">
        <div class="dl-name">${esc(rec.song_name)}</div>
        <div class="dl-artist">${esc(rec.singers) || '—'}</div>
      </div>
      <div class="dl-meta"><span class="prog">准备中…</span><span class="s"></span></div>
      <div class="dl-acts acts">${actButtons()}</div>
    </div>
    <div class="dl-bar"><i></i></div>`;
  wireActs(li, {
    play: () => {
      if (onAir({ downloadId: rec.download_id })) { audio.pause(); return; }
      playFile(li);
    },
    fav: (btn) => toggleFavorite({ key: li._dl.key }, btn),
    download: () => {},                       // the file is already here
    lyric: (btn) => saveDownloadLyric(li._dl, btn),
    remove: (btn) => li._dl.failed
      ? dropFailedRow(li)
      : arm(btn, () => removeDownload(li._dl.download_id, li, btn)),
  });
  list.prepend(li);
  dlCount++; fab.classList.add('has'); fab.querySelector('.badge').textContent = dlCount;
  return li;
}

function trackDownload(id, item, track) {
  const es = new EventSource(`/api/download/${id}/progress`);
  es.addEventListener('progress', (ev) => {
    const d = JSON.parse(ev.data);
    const bar = item.querySelector('.dl-bar i');
    const prog = item.querySelector('.prog');
    const s = item.querySelector('.s');
    if (d.status === 'error') {
      item.classList.add('error');
      item._dl.downloading = false;
      item._dl.failed = true;
      if (track) track.downloading = false;
      prog.textContent = '失败';
      s.textContent = (d.message || '').slice(0, 24);
      es.close(); paintAll(); return;
    }
    const total = d.total || 0, done = d.downloaded || 0;
    const pct = total ? Math.min(100, done / total * 100) : 0;
    bar.style.width = (total ? pct : 8) + '%';
    prog.textContent = mb(done) + (total ? ' / ' + mb(total) : '');
    if (d.status === 'downloading' && d.speed) s.textContent = mb(d.speed) + '/s';
    if (d.status === 'done') {
      item.classList.add('done');
      item._dl.downloading = false;
      if (track) { track.downloading = false; track.local = true; }
      bar.style.width = '100%';
      prog.textContent = mb(d.total || done);
      s.textContent = '已下载';
      es.close();
      toast('下载完成：' + (d.name || ''));
      syncState();   // 搜索行 ↓→亮、收藏「下载」亮、本条 ★/词 一起刷新
    }
  });
  es.onerror = () => { es.close(); };
}
function mb(b) { return (b / 1048576).toFixed(1) + 'MB'; }

/* a finished download is a real file, so it plays straight off disk */
function playFile(li) {
  const d = li._dl;
  if (!d?.download_id) return;
  currentToken = null; currentDownloadId = d.download_id; currentKey = d.key || null;
  favMode = false;
  ensureAudioGraph();
  if (audioCtx.state === 'suspended') audioCtx.resume();

  audio.src = `/api/file/${d.download_id}?inline=1`;
  audio.play().catch(() => toast('无法播放该文件'));

  $('#player').dataset.empty = 'false';
  $('#npTitle').textContent = d.song_name || '';
  $('#npArtist').textContent = d.singers || '';
  $('#npCover').innerHTML = '<div class="np-cover-fallback">♪</div>';
  $('#lyricsScroll').innerHTML = '<div class="empty">本地文件</div>';
  paintAll();
}

async function removeDownload(downloadId, li, btn) {
  // Deleting the track on air would leave the player pointing at a file that
  // no longer exists, so stop playback first and say so.
  const wasPlaying = onAir({ downloadId });
  if (wasPlaying) stopPlayback();

  busy(btn, true);
  try {
    const res = await fetch(`/api/downloads/${downloadId}`, { method: 'DELETE' })
      .then(r => r.json());
    if (res.error) { toast(res.error); return; }
  } catch { toast('删除失败'); return; }
  finally { busy(btn, false); }

  if (li) li.remove();
  dlCount = Math.max(0, dlCount - 1);
  fab.querySelector('.badge').textContent = dlCount;
  if (!dlCount) fab.classList.remove('has');
  if (!$('#dlList').children.length) {
    $('#dlList').innerHTML = '<li class="dl-empty">还没有下载</li>';
  }
  toast(wasPlaying ? '已停止播放，音频和歌词已删除' : '音频和歌词已删除');
  await syncState();
}

/* clear the player without touching the download list */
function stopPlayback() {
  audio.pause();
  audio.removeAttribute('src');
  audio.load();                 // drops the buffered stream / open request
  currentToken = null; currentKey = null; currentDownloadId = null;
  favMode = false; favIndex = -1;
  $('#player').dataset.empty = 'true';
  $('#npTitle').textContent = '未在播放';
  $('#npArtist').textContent = '选择一首歌开始';
  $('#npCover').innerHTML = '<div class="np-cover-fallback">♪</div>';
  $('#lyricsScroll').innerHTML = '';
  $('#curTime').textContent = '0:00';
  $('#seekFill').style.width = '0%';
  $('#seekKnob').style.left = '0%';
  paintAll();
}

/* finished downloads the server still has on disk */
async function loadDownloads() {
  try {
    const data = await fetch('/api/downloads').then(r => r.json());
    dlById = new Map((data.items || []).map(d => [d.download_id, d]));
    // the server sends newest first; prepend oldest first so newest lands on top
    (data.items || []).slice().reverse().forEach(d => {
      const li = addDlItem({ ...d, downloading: false });
      li.classList.add('done');
      li.querySelector('.prog').textContent = d.total ? mb(d.total) : '';
      li.querySelector('.s').textContent = '已下载';
    });
  } catch { /* 下载记录拿不到不影响使用 */ }
  paintAll();
}

/* ------------------------------------------------------------------ */
/* misc                                                                */
/* ------------------------------------------------------------------ */
let toastTimer = null;
function toast(msg) {
  const el = $('#toast'); el.textContent = msg; el.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
}
document.addEventListener('keydown', (e) => {
  if (e.target.tagName === 'INPUT') return;
  if (e.code === 'Space') { e.preventDefault(); $('#playBtn').click(); }
  if (e.code === 'ArrowRight' && e.altKey) step(1);
  if (e.code === 'ArrowLeft' && e.altKey) step(-1);
});

loadSources();
loadFavorites();
loadDownloads();
