import { $, toast, readPreference, savePreference } from './utils.js';
import { state, syncState, subscribe } from './store.js';
import { actButtons, paintAll, wireActs } from './actions.js';
import { loadSources } from './search.js';
import { renderFavorites, toggleFavorite } from './favorites.js';
import { toggleDownload, renderDownloads } from './downloads.js';
import { toggleLyric } from './lyrics.js';
import { step } from './player.js';
import { setMode } from './queue.js';
import { initDrawers } from './drawer.js';

initDrawers(syncState);
const order = $('#orderBtn');
const modes = ['sequence', 'shuffle', 'repeat'];
const labels = { sequence: '顺序', shuffle: '随机', repeat: '重复' };
const saved = readPreference('playMode');
const legacy = readPreference('shuffle') === 'true' ? 'shuffle' : 'sequence';

function showOrder(mode) {
  setMode(mode);
  order.dataset.mode = mode;
  order.querySelector('span').textContent = labels[mode];
  const current = mode === 'repeat' ? '单曲重复' : labels[mode] + '播放';
  const next = modes[(modes.indexOf(mode) + 1) % modes.length];
  order.title = `收藏和下载：${current}，点击切换到${labels[next]}`;
  order.setAttribute('aria-label', order.title);
}
showOrder(modes.includes(saved) ? saved : legacy);
order.onclick = () => {
  const next = modes[(modes.indexOf(order.dataset.mode) + 1) % modes.length];
  showOrder(next);
  savePreference('playMode', next);
};

$('#npActs').innerHTML = actButtons({ withPlay: false });
wireActs($('#player'), {
  fav: btn => toggleFavorite(state.current, btn),
  download: btn => toggleDownload(state.current, btn),
  lyric: btn => toggleLyric(state.current, btn),
});

document.addEventListener('keydown', (e) => {
  if ($('#editor').open || e.target.tagName === 'INPUT' || e.target === order || e.target.closest('.source-picker')) return;
  if (e.code === 'Space') { e.preventDefault(); $('#playBtn').click(); }
  if (e.code === 'ArrowRight' && e.altKey) step(1);
  if (e.code === 'ArrowLeft' && e.altKey) step(-1);
});

subscribe(() => {
  renderFavorites(toggleDownload);
  renderDownloads();
  paintAll();
});
paintAll();
loadSources().catch(() => toast('音源加载失败，请刷新页面'));
syncState();
