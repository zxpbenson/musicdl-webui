import { $, audio, toast } from './utils.js';
import { state, fileFor } from './store.js';
import { select, adjacent, resetCursor, isQueue, shouldRepeat, origin as queueOrigin } from './queue.js';
import { resolveFavorite } from './api.js';
import { ensureAudioGraph } from './visualizer.js';
import { loadLyrics, syncLyric, clearLyrics } from './lyrics.js';
import { paintAll, resetDeleteConfirmation } from './actions.js';

let version = 0;
let pending = false;

function resume() {
  ensureAudioGraph();
  audio.play().catch(err => {
    if (err.name !== 'AbortError') toast('无法播放该曲目');
  });
}

export function choose(origin, track) {
  select(origin, track);
  if (state.current?.origin === origin && track.key === state.current.key && track.download_id === state.current.download_id) {
    version++;
    pending = false;
    if (audio.paused) resume();
    else audio.pause();
    return;
  }
  play(track, origin);
}

async function play(track, origin) {
  const request = ++version;
  const id = track.download_id;
  let token = track.token;
  pending = !token && !id;
  if (pending) {
    const row = document.querySelector(`.fav-item[data-key="${CSS.escape(track.key)}"]`);
    row?.classList.remove('unavailable');
    row?.classList.add('busy');
    try {
      const resolved = await resolveFavorite(track);
      if (request !== version) return;
      token = resolved.token;
    } catch (err) {
      if (request === version) {
        row?.classList.add('unavailable');
        toast(err.message);
        resetCursor();
      }
      return;
    } finally {
      row?.classList.remove('busy');
      if (request === version) pending = false;
    }
  }

  resetDeleteConfirmation();
  const current = { ...track, token, origin };
  $('#prevBtn').disabled = $('#nextBtn').disabled = !isQueue();
  state.current = current;
  audio.src = id ? `/api/file/${id}?inline=1` : `/api/stream/${token}`;
  $('#player').dataset.empty = 'false';
  showTrack(current);
  loadLyrics(id ? `/api/downloads/${id}/lyric` : `/api/lyric/${token}`);
  resume();
  paintAll();
}

function showTrack(current) {
  const local = fileFor(current);
  const meta = local || current;
  $('#npTitle').textContent = meta.song_name;
  $('#npArtist').textContent = meta.singers;
  const cover = $('#npCover');
  cover.innerHTML = '<div class="np-cover-fallback">♪</div>';
  const src = local && local.has_cover !== false
    ? '/api/downloads/' + local.download_id + '/cover?v=' + (local.revision || '')
    : current.cover_url && current.token && '/api/cover/' + current.token;
  if (src) {
    const img = new Image();
    img.onload = () => {
      if (state.current === current && current.image === img) cover.replaceChildren(img);
    };
    current.image = img;
    img.src = src;
  }
}

export function refreshNowPlaying(track) {
  const current = state.current;
  if (current && (current.key === track.key || fileFor(current)?.download_id === track.download_id)) {
    showTrack(current);
  }
}

export function step(direction) {
  const next = adjacent(direction);
  if (next) play(next, queueOrigin());
}

$('#playBtn').onclick = () => {
  version++;
  pending = false;
  resetCursor();
  if (!state.current) {
    const first = state.results.values().next().value;
    if (first) choose('search', first);
  } else if (audio.paused) resume();
  else audio.pause();
};

export function stopPlayback() {
  version++;
  pending = false;
  resetDeleteConfirmation();
  clearLyrics();
  state.current = null;
  resetCursor();
  $('#durTime').textContent = '0:00';
  audio.pause();
  audio.removeAttribute('src');
  audio.load();                 // drops the buffered stream / open request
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

$('#prevBtn').onclick = () => step(-1);
$('#nextBtn').onclick = () => step(1);
audio.addEventListener('ended', () => {
  if (pending || !state.current) return;
  if (shouldRepeat()) {
    audio.currentTime = 0;
    resume();
  } else step(1);
});
audio.addEventListener('play', () => { syncPlayIcon(true); paintAll(); });
audio.addEventListener('pause', () => { syncPlayIcon(false); paintAll(); });

function syncPlayIcon(playing) {
  $('.ic-play').toggleAttribute('hidden', playing);
  $('.ic-pause').toggleAttribute('hidden', !playing);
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
