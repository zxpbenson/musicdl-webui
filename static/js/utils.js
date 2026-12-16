const $ = (s) => document.querySelector(s);
const audio = $('#audio');
const esc = (s) => (s || '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
let toastTimer = null;
function toast(msg) {
  const el = $('#toast'); el.textContent = msg; el.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
}

export { $, audio, esc, toast };

// Browsers may deny storage access. Keep the controls usable in that case.
export function readPreference(name) {
  try { return localStorage.getItem('musicdl.' + name); }
  catch { return null; }
}

export function savePreference(name, value) {
  try { localStorage.setItem('musicdl.' + name, value); }
  catch { /* current tab only */ }
}

export function activeSources() {
  return [...document.querySelectorAll('#chips .chip.on')].map(c => c.dataset.id);
}
