import { $ } from './utils.js';
import { ICON_DL } from './actions.js';

const launcher = document.createElement('button');
launcher.className = 'dl-fab';
launcher.title = '下载与收藏';
launcher.innerHTML = `${ICON_DL}<span class="badge">0</span>`;

export function setDownloadCount(count) {
  launcher.classList.toggle('has', count > 0);
  launcher.querySelector('.badge').textContent = count;
}

export function initDrawers(onFavorites) {
  document.body.appendChild(launcher);
  const drawers = [
    { panel: $('#sourcePanel'), trigger: $('#sourceToggle') },
    { panel: $('#dlDrawer'), trigger: launcher, close: $('#dlClose') },
    { panel: $('#lyricsPanel'), trigger: $('#lyricsToggle'), close: $('#lyricsClose') },
  ];
  let active = null;

  function show(next) {
    active = next;
    for (const drawer of drawers) {
      const open = drawer === next;
      drawer.panel.classList.toggle('open', open);
      drawer.panel.inert = !open;
      drawer.trigger.classList.toggle('on', open);
      drawer.trigger.setAttribute('aria-expanded', String(open));
    }
  }

  for (const drawer of drawers) {
    drawer.trigger.setAttribute('aria-controls', drawer.panel.id);
    drawer.trigger.onclick = () => show(active === drawer ? null : drawer);
    if (drawer.close) drawer.close.onclick = () => show(null);
  }
  show(null);

  // Capture clicks before list actions stop propagation. Let the clicked control act normally.
  document.addEventListener('click', ({ target }) => {
    if ($('#editor').open || !active || active.panel.contains(target) || drawers.some(d => d.trigger.contains(target))) return;
    show(null);
  }, true);
  document.addEventListener('keydown', event => {
    if ($('#editor').open || event.key !== 'Escape' || !active) return;
    const { trigger } = active;
    show(null);
    trigger.focus({ preventScroll: true });
  });

  const tabs = document.querySelectorAll('#dlDrawer .dl-tab');
  for (const tab of tabs) {
    tab.onclick = () => {
      const favorites = tab.dataset.tab === 'favorites';
      for (const other of tabs) other.classList.toggle('on', other === tab);
      $('#dlList').hidden = favorites;
      $('#favList').hidden = !favorites;
      if (favorites) onFavorites();
    };
  }
}
