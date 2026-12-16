import { $, audio, toast } from './utils.js';
import { request } from './api.js';
import { state, syncState, fileFor, hasLyric } from './store.js';

import { arm, paintAll } from './actions.js';

let lyricLines = [];   // {t, text}
let lyricActive = -1;

let lyricRequest = 0;
async function loadLyrics(url) {
  const version = ++lyricRequest;
  lyricLines = []; lyricActive = -1;
  const scroll = $('#lyricsScroll');
  scroll.innerHTML = '<div class="empty">加载歌词…</div>';
  try {
    const { lyric } = await request(url);
    if (version !== lyricRequest) return;
    lyricLines = parseLRC(lyric);
    if (!lyricLines.length) {
      const text = document.createElement('div');
      text.className = lyric?.trim() ? 'plain-lyrics' : 'empty';
      text.textContent = lyric?.trim() || '暂无歌词';
      scroll.replaceChildren(text);
      scroll.scrollTop = 0;
      return;
    }
    scroll.innerHTML = '';
    lyricLines.forEach((l, i) => {
      const d = document.createElement('div');
      d.className = 'lr'; d.dataset.i = i; d.textContent = l.text;
      d.onclick = () => { if (audio.duration) audio.currentTime = l.t; };
      scroll.appendChild(d);
    });
  } catch { if (version === lyricRequest) scroll.innerHTML = '<div class="empty">暂无歌词</div>'; }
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
export function clearLyrics() {
  lyricRequest++;
  lyricLines = [];
  lyricActive = -1;
  $('#lyricsScroll').innerHTML = '';
}

const changing = new Set();

export function toggleLyric(track, btn) {
  if (!track || changing.has(track.key)) return;
  const id = fileFor(track)?.download_id;
  const remove = hasLyric(track);
  async function apply() {
    changing.add(track.key);
    btn.classList.add('busy');
    try {
      const result = await request('/api/tracks/lyric', remove ? 'DELETE' : 'POST',
        { key: track.key, token: track.token, download_id: id });
      state.lyricMarks.set(track.key, !remove);
      paintAll();
      toast((remove ? '歌词已删除：' : '歌词已保存：') + result.name);
      if (!remove && id && id === state.current?.download_id) loadLyrics(`/api/downloads/${id}/lyric`);
      await syncState();
    } catch (err) {
      toast(err.message);
    } finally {
      changing.delete(track.key);
      btn.classList.remove('busy');
    }
  }
  if (remove) arm(btn, 'lyric:' + track.key, apply);
  else apply();
}

export { loadLyrics, syncLyric };
