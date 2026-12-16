// Run from the repository root with Playwright and Chrome. No live API calls.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

async function newPage(browser, errors) {
  const page = await browser.newPage();
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/') return route.fulfill({ path: 'static/index.html' });
    if (/^\/static\/(js|css)\/[a-z]+\.(js|css)$/.test(path)) {
      return route.fulfill({ path: path.slice(1) });
    }
    return route.abort();
  });
  return page;
}

async function test(browser) {
  const errors = [];
  const page = await newPage(browser, errors);
  await page.addInitScript(() => {
    const track = key => ({ key, song_name: key, singers: 'artist', cover_url: 'demo' });
    window.favs = ['A', 'B', 'C'].map(track);
    window.files = ['L', 'M'].map(id => ({ ...track(id), download_id: id }));
    const saved = JSON.parse(sessionStorage.getItem('library') || 'null');
    if (saved) {
      window.files = saved.files;
      window.favs = saved.favs;
    }
    window.streams = [];
    window.requests = [];
    window.covers = [];
    window.Image = function () {
      const img = document.createElement('img');
      covers.push(img);
      return img;
    };
    window.EventSource = class extends EventTarget {
      constructor(url) { super(); this.url = url; streams.push(this); }
      close() { this.closed = true; }
      send(type, data) { this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data) })); }
    };
    window.fetch = async (url, options = {}) => {
      const body = JSON.parse(options.body || '{}');
      const id = url.split('/')[3];
      let result = { ok: true };
      if (url.endsWith('/sources')) result = [{ id: 'x', default: true }, { id: 'y', default: false }];
      else if (url.endsWith('/resolve')) {
        if (id === 'A' && window.delayA) await new Promise(resolve => window.release = resolve);
        result.token = id;
      } else if (url.endsWith('/favorites') && options.method === 'POST') {
        favs.push(track(body.key || body.download_id || body.token));
      } else if (url.endsWith('/favorites')) result.items = favs;
      else if (url.includes('/favorites/')) window.favs = favs.filter(t => t.key !== id);
      else if (url.endsWith('/downloads')) result.items = files;
      else if (url.endsWith('/download')) {
        requests.push(body.token);
        result.download_id = 'job' + body.token;
      } else if (url === '/api/tracks/lyric') {
        window.lyricAction = options.method;
        result.name = 'demo.lrc';
      } else if (url.endsWith('/lyric') || url.includes('/lyric/')) {
        if (id === 'X') await new Promise(resolve => window.releaseLyrics = resolve);
        result.lyric = id === 'L' ? '第一行\n第二行' : '[00:01]' + id;
      } else if (options.method === 'DELETE') window.files = files.filter(t => t.download_id !== id);
      return { ok: true, json: async () => result };
    };
    const proto = HTMLMediaElement.prototype;
    Object.defineProperty(proto, 'paused', { get() { return !this.active; } });
    proto.play = async function () { this.active = true; this.dispatchEvent(new Event('play')); };
    proto.pause = function () { this.active = false; this.dispatchEvent(new Event('pause')); };
  });
  await page.goto('http://localhost/');
  if (errors.length) throw Error(errors.join('\n'));
  const drawerOpen = () => page.locator('#dlDrawer').evaluate(el => el.classList.contains('open'));
  await page.click('.dl-fab');
  await page.click('[data-tab="favorites"]');
  assert.equal(await drawerOpen(), true);
  await page.click('#searchInput');
  assert.equal(await drawerOpen(), false);
  assert.equal(await page.evaluate(() => document.activeElement.id), 'searchInput');
  await page.click('.dl-fab');
  await page.click('[data-tab="downloads"]');
  await page.click('[data-id="L"] .act-play');
  assert.equal(await drawerOpen(), true);
  assert.equal(await page.isVisible('.ic-pause'), true);
  assert.equal(await page.isVisible('.ic-play'), false);
  await page.click('#playBtn');
  assert.equal(await page.isVisible('.ic-play'), true);
  assert.equal(await page.isVisible('.ic-pause'), false);
  assert.equal(await drawerOpen(), false);
  assert.equal(await page.locator('audio').evaluate(el => el.paused), true);
  await page.click('.dl-fab');
  await page.click('#dlClose');
  assert.equal(await drawerOpen(), false);
  await page.click('#lyricsToggle');
  await page.click('#searchInput');
  assert.equal(await page.getAttribute('#lyricsToggle', 'aria-expanded'), 'false');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'searchInput');
  await page.click('#lyricsToggle');
  await page.click('.dl-fab');
  assert.equal(await drawerOpen(), true);
  assert.equal(await page.getAttribute('#lyricsToggle', 'aria-expanded'), 'false');
  await page.click('.dl-fab');
  assert.equal(await drawerOpen(), false);
  for (const trigger of ['#lyricsToggle', '.dl-fab']) {
    await page.click(trigger);
    await page.keyboard.press('Escape');
    assert.equal(await page.getAttribute(trigger, 'aria-expanded'), 'false');
  }
  assert.equal(await drawerOpen(), false);
  await page.evaluate(async () => {
    const $ = s => document.querySelector(s);
    const tick = (ms = 0) => new Promise(resolve => setTimeout(resolve, ms));
    const click = s => $(s).click();
    const check = (condition, label) => { if (!condition) throw Error(label); };
    const title = () => $('#npTitle').textContent;
    const checkStar = selector => {
      const button = $(selector + ' .act-fav');
      check(button.getAttribute('aria-pressed') === 'true', selector + ' favorite selected');
      check(getComputedStyle(button.querySelector('path')).fill === 'none', selector + ' outlined star');
      check(getComputedStyle(button).backgroundColor === 'rgba(255, 107, 157, 0.16)', selector + ' pink background');
    };
    const search = (...keys) => {
      $('#searchInput').value = 'demo';
      click('#searchBtn');
      const es = streams.at(-1);
      keys.forEach(key => es.send('result', { token: key, key, song_name: key, cover_url: 'demo' }));
      es.send('done', {});
    };
    check(!$('#resultsHead').offsetHeight, '14 initial header');
    click('#lyricsToggle');
    click('.dl-fab');
    check(!$('#lyricsToggle').classList.contains('on'), '15 lyrics toggle');
    window.delayA = true;
    click('.fav-item .act-play');
    click('[data-key="B"] .act-play');
    await tick();
    release();
    await tick();
    check(title() === 'B', '03 stale resolution');
    window.delayA = false;
    click('.fav-item .act-play');
    await tick();
    click('#nextBtn');
    click('#nextBtn');
    await tick();
    check(title() === 'C', '02 favorite queue');
    click('#npActs .act-dl');
    await tick();
    check(requests[0] === 'C', '06 favorite download');
    const task = $('.dl-item');
    check(task.querySelector('.act-play').disabled && task.querySelector('.act-dl').disabled, '08 pending');
    task.dispatchEvent(new MouseEvent('dblclick'));
    check(title() === 'C', '08 double click');
    streams.at(-1).onerror({});
    await tick(650);
    check(streams.length === 2, '09 reconnect');
    files.unshift({ key: 'C', song_name: 'C', download_id: 'jobC' });
    streams.at(-1).send('progress', { status: 'done', total: 10 });
    await tick();
    check(!task.querySelector('.act-play').disabled, '08 finished');
    search('X', 'Y', 'A');
    check(!$('.row .act-del') && !$('#npActs .act-del'), 'no removal from results or player');
    check(!$('.act-del'), 'no separate deletion buttons');
    check(!$('#placeholder').offsetHeight, '13 placeholder');
    click('.row .act-play');
    const old = covers.at(-1);
    click('.row[data-key="Y"] .act-play');
    covers.at(-1).onload();
    old.onload();
    releaseLyrics();
    await tick();
    check($('#npCover img').src.endsWith('/Y'), '05 stale cover');
    check($('#lyricsScroll').textContent === 'Y', '04 stale lyrics');
    click('.row[data-key="A"] .act-play');
    await tick(200);
    checkStar('.row[data-key="A"]');
    checkStar('.fav-item[data-key="A"]');
    checkStar('#npActs');
    click('.row[data-key="A"] .act-fav');
    await tick();
    check(!$('#npActs .act-fav').classList.contains('on'), '12 favorite state');
    const favoriteRow = $('.fav-item[data-key="A"]');
    check(favoriteRow && !favoriteRow.querySelector('.act-fav.on'), 'retain unstarred favorite');
    click('[data-tab="favorites"]');
    await tick();
    check(favoriteRow.isConnected, 'sync keeps favorite row');
    favoriteRow.querySelector('.act-fav').click();
    await tick();
    check(favoriteRow.querySelector('.act-fav.on'), 'restore in place');
    search('Z');
    click('#npActs .act-dl');
    await tick();
    check(requests[1] === 'A', '07 retained song');
    click('.row .act-fav');
    await tick();
    click('#npActs .act-dl');
    check(requests.length === 2, '17 duplicate job');
    streams.at(-1).send('progress', { status: 'error' });
    check(!$('#npActs .act-dl').disabled, '09 retry');
    click('#npActs .act-dl');
    await tick();
    check(document.querySelectorAll('[data-id="jobA"]').length === 1, '17 reused task ID');
    streams.at(-1).onerror({ data: 'unknown download' });
    await tick();
    check(!$('#npActs .act-dl').disabled, '09 expired task');
    click('[data-id="L"] .act-play');
    await tick();
    check($('#lyricsScroll .plain-lyrics')?.textContent === '第一行\n第二行', '18 untimed local lyrics');
    click('[data-id="L"] .act-fav');
    await tick(200);
    checkStar('[data-id="L"]');
    check($('#npActs .act-fav').classList.contains('on'), '16 local favorite');
    check(!$('#npActs .act-del'), 'no player delete during local playback');
    click('#npActs .act-lyric');
    await tick();
    check(window.lyricAction === 'POST', 'save lyrics');
    click('[data-id="L"] .act-lyric');
    check(window.lyricAction === 'POST', 'lyric requires confirmation');
    click('[data-id="L"] .act-lyric');
    await tick();
    check(window.lyricAction === 'DELETE' && files.some(d => d.key === 'L'), 'delete only lyrics');
    click('[data-id="L"] .act-dl');
    $('#audio').dispatchEvent(new Event('ended'));
    check(title() === 'M', '11 local playback');
    check(!$('[data-id="L"] .act-dl').dataset.armed, '01 confirmation reset');
    click('#playBtn');
    click('[data-id="M"] .act-dl');
    click('[data-id="M"] .act-dl');
    await tick();
    const deletedRow = $('[data-id="M"]');
    check(deletedRow && !deletedRow.querySelector('.act-dl.on'), 'retain deleted download');
    check(!$('#audio').hasAttribute('src') && !files.some(d => d.key === 'M'), '10 paused delete');
    deletedRow.querySelector('.act-play').click();
    await tick();
    check($('#audio').src.endsWith('/stream/M'), 'online fallback');
    deletedRow.querySelector('.act-dl').click();
    await tick();
    check(requests.at(-1) === 'M' && deletedRow.dataset.id === 'jobM', 'reuse row when downloading again');
    files.unshift({ key: 'M', song_name: 'M', download_id: 'jobM' });
    streams.at(-1).send('progress', { status: 'done', total: 12 });
    await tick();
    check(deletedRow.querySelector('.act-dl.on'), 'restored file');
    click('#npActs .act-dl');
    await tick(3100);
    check(!$('#npActs .act-dl').dataset.armed && files.some(t => t.key === 'M'), 'confirmation expires');
    click('#npActs .act-dl');
    click('#npActs .act-dl');
    favoriteRow.querySelector('.act-fav').click();
    await tick();
    check(deletedRow.isConnected && favoriteRow.isConnected, 'rows survive other mutations');
    check(!files.some(t => t.key === 'M') && !favs.some(t => t.key === 'A'), 'persisted state');
    sessionStorage.setItem('library', JSON.stringify({ files, favs }));
  });
  await page.reload();
  await page.waitForSelector('.fav-item[data-key="B"]', { state: 'attached' });
  assert.equal(await page.locator('.fav-item[data-key="A"]').count(), 0);
  assert.equal(await page.locator('.dl-name', { hasText: /^M$/ }).count(), 0);
  assert.equal(await page.getAttribute('#orderBtn', 'data-mode'), 'sequence');
  await page.click('#sourceToggle');
  await page.click('.chip[data-id="x"]');
  assert.equal(await page.innerText('#sourceSummary'), 'x');
  await page.click('.chip[data-id="y"]');
  assert.equal(await page.innerText('#sourceSummary'), '2 个已选');
  await page.keyboard.press('Escape');
  assert.equal(await page.isVisible('#sourcePanel'), false);
  await page.click('#sourceToggle');
  await page.click('.chip[data-id="x"]');
  await page.click('#orderBtn');
  assert.equal(await page.isVisible('#sourcePanel'), false);
  await page.reload();
  assert.equal(await page.getAttribute('#orderBtn', 'data-mode'), 'shuffle');
  assert.deepEqual(await page.locator('.chip.on').evaluateAll(nodes => nodes.map(n => n.dataset.id)), ['y']);
  await page.evaluate(async () => {
    const click = selector => document.querySelector(selector).click();
    const title = () => document.querySelector('#npTitle').textContent;
    const audio = document.querySelector('audio');
    const tick = () => new Promise(resolve => setTimeout(resolve, 0));
    const check = (value, label) => { if (!value) throw Error(label); };
    for (const selector of ['.fav-item', '.dl-item']) {
      const rows = [...document.querySelectorAll(selector)];
      check(rows.length >= 2, 'queue fixture');
      rows.at(-1).querySelector('.act-play').click();
      await tick();
      const first = title();
      const visited = new Set([first]);
      for (let i = 1; i < rows.length; i++) {
        audio.dispatchEvent(new Event('ended'));
        await tick();
        check(!visited.has(title()), 'no repeat in shuffle');
        visited.add(title());
      }
      const last = title();
      click('#nextBtn');
      await tick();
      check(title() === last, 'shuffle ends after one pass');
      click('#playBtn');
      click('#playBtn');
      click('#prevBtn');
      await tick();
      check(title() === [...visited].at(-2), 'shuffle history after pause');
      click('#nextBtn');
      await tick();
      check(title() === last, 'forward history');
      const src = audio.src;
      click('#orderBtn');
      check(audio.src === src && !audio.paused, 'mode change keeps playback');
      audio.pause();
      audio.dispatchEvent(new Event('ended'));
      await tick();
      check(audio.src === src && !audio.paused, 'repeat current track');
      click('#orderBtn');
      click('#orderBtn');
    }
  });
  assert.deepEqual(errors, []);
  await page.evaluate(async () => {
    const audio = document.querySelector('audio');
    const order = document.querySelector('#orderBtn');
    document.querySelector('#searchInput').value = 'single';
    document.querySelector('#searchBtn').click();
    for (const key of ['P', 'Q']) streams.at(-1).send('result', { key, token: key, song_name: key });
    streams.at(-1).send('done', {});
    for (const mode of ['shuffle', 'repeat', 'sequence']) {
      if (order.dataset.mode !== mode) throw Error('unexpected mode');
      document.querySelector('.row .act-play').click();
      if (audio.paused) throw Error('search did not start');
      audio.pause();
      audio.dispatchEvent(new Event('ended'));
      await new Promise(resolve => setTimeout(resolve, 0));
      if (!audio.paused || !audio.src.endsWith('/P')) throw Error('search continued in ' + mode);
      order.click();
    }
  });
  assert.deepEqual(errors, []);
  console.log('UI and playback order checks passed');
}

// Let Chrome decode a two-second silent WAV and fire native media events.
async function playback(browser) {
  const errors = [];
  const page = await newPage(browser, errors);
  page.setDefaultTimeout(6000);
  const wav = Buffer.alloc(44 + 16000, 128);
  wav.write('RIFF');
  wav.writeUInt32LE(wav.length - 8, 4);
  wav.write('WAVEfmt ', 8);
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(8000, 24);
  wav.writeUInt32LE(8000, 28);
  wav.writeUInt16LE(1, 32);
  wav.writeUInt16LE(8, 34);
  wav.write('data', 36);
  wav.writeUInt32LE(wav.length - 44, 40);
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/search') {
      const results = ['Demo', 'Other'].map(key =>
        'event: result\ndata: ' + JSON.stringify({ key, token: key, song_name: key }) + '\n\n');
      return route.fulfill({ contentType: 'text/event-stream', body: results.join('') + 'event: done\ndata: {}\n\n' });
    }
    if (path.startsWith('/api/file/') || path.startsWith('/api/stream/')) return route.fulfill({ contentType: 'audio/wav', body: wav });
    if (path.endsWith('/lyric')) return route.fulfill({ json: { lyric: '[00:00]First\n[00:01]Second' } });
    const items = ['One', 'Two'].map(key => ({ key, song_name: key, download_id: key }));
    const json = path.endsWith('sources') ? [] : { items: path.endsWith('downloads') ? items : [] };
    return route.fulfill({ json });
  });
  await page.goto('http://localhost/');
  await page.click('.dl-fab');
  await page.click('[data-id="One"] .act-play');
  await page.waitForFunction(() => document.querySelector('audio').currentTime > 0);
  await page.click('#lyricsToggle');
  assert.equal(await page.getAttribute('.dl-fab', 'aria-expanded'), 'false');
  await page.click('.lr[data-i="1"]');
  assert.equal(await page.getAttribute('#lyricsToggle', 'aria-expanded'), 'true');
  await page.waitForFunction(() => document.querySelector('audio').currentTime >= 1);
  await page.waitForFunction(() => document.querySelector('#npTitle').textContent === 'Two');
  await page.waitForFunction(() => document.querySelector('audio').ended);
  assert.equal(await page.textContent('#npTitle'), 'Two');
  assert.equal(await page.getAttribute('#lyricsToggle', 'aria-expanded'), 'true');
  await page.click('#orderBtn');
  await page.click('#orderBtn');
  assert.equal(await page.getAttribute('#orderBtn', 'data-mode'), 'repeat');
  assert.equal(await page.getAttribute('#lyricsToggle', 'aria-expanded'), 'false');
  await page.fill('#searchInput', 'Demo');
  await page.click('#searchBtn');
  await page.click('.row .act-play');
  await page.waitForFunction(() => document.querySelector('audio').currentTime > 0);
  await page.waitForFunction(() => document.querySelector('audio').ended);
  assert.equal(await page.textContent('#npTitle'), 'Demo');
  assert.equal(await page.locator('audio').evaluate(el => el.paused && el.ended), true);
  assert.deepEqual(errors, []);
  console.log('Native WAV playback and lyric seek passed');
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try { await test(browser); await playback(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
