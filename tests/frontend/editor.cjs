// Chrome test with generated album art and an isolated in-memory library.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

async function test(browser) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 940 } });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.setDefaultTimeout(5000);
  let saved = 0;
  let song = { key: 'K', download_id: 'demo', song_name: '夏天的风', singers: '南岸乐队',
    album: '海风来信', revision: '1', name: '夏天的风 - 南岸乐队.mp3', has_cover: true };
  const names = ['夏天的风', '夏天的风 (Live)', '夏天的风', '夏天的风'];
  const albums = ['夏日来信', '海边现场', '风和日丽', '午后电台'];
  const sources = ['咪咕音乐', '网易云音乐', '酷我音乐', 'QQ音乐'];
  await page.route('**/*', route => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    if (path === '/') return route.fulfill({ path: 'static/index.html' });
    if (/^\/static\/(js|css)\/[a-z]+\.(js|css)$/.test(path)) return route.fulfill({ path: path.slice(1) });
    if (path.endsWith('/sources')) return route.fulfill({ json: sources.map((label,i) => ({ id: 's'+i, label, default:true })) });
    if (path.endsWith('/metadata')) {
      if (req.method() === 'POST') {
        const data = req.postDataBuffer().toString('latin1');
        assert.match(data, /name="cover"/);
        assert.match(data, /name="rename"\r\n\r\ntrue/);
        saved++;
        song = { ...song, song_name: '改好的歌名', revision: '2' };
      }
      return route.fulfill({ json: song });
    }
    if (path === '/api/search') {
      assert.equal(url.searchParams.get('sources'), 's0,s1,s2,s3');
      const body = [0, 1, 2, 3, 0].map(i => 'event: result\ndata: ' + JSON.stringify({
        song_name: names[i], album: albums[i], singers: '南岸乐队', source_label: sources[i],
        key: 'K'+i, token: String(i), cover_url: 'art',
      }) + '\n\n').join('') + 'event: done\ndata: {}\n\n';
      return route.fulfill({ contentType: 'text/event-stream', body });
    }
    if (path.includes('/cover')) {
      const i = path.endsWith('/cover') ? 4 : +path.split('/').pop();
      return route.fulfill({ contentType:'image/png', body: Buffer.from(images[i], 'base64') });
    }
    if (path.startsWith('/api/')) return route.fulfill({ json: { items: path.endsWith('/downloads') ? [song] : [] } });
    return route.abort();
  });
  const images = await page.evaluate(() => ['#cf7154','#6266a3','#188585','#d8a242','#9e598a'].map((color,i) => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 600;
    const ctx = canvas.getContext('2d');
    const g = ctx.createLinearGradient(0,0,250,600);
    g.addColorStop(0,color); g.addColorStop(1,'#251c43');
    ctx.fillStyle=g; ctx.fillRect(0,0,600,600);
    ctx.fillStyle='#ffd09c'; ctx.beginPath(); ctx.arc(160+i*65,245,100,0,Math.PI*2); ctx.fill();
    for(let j=0;j<14;j++) {
      ctx.fillStyle='rgba(20,18,55,.45)';
      ctx.beginPath();ctx.moveTo(0,335+j*18);
      ctx.quadraticCurveTo(230,180+j*35,600,355+j*13); ctx.lineTo(600,600); ctx.lineTo(0,600);ctx.fill();
    }
    return canvas.toDataURL().split(',')[1];
  }));
  await page.goto('http://localhost/');
  await page.click('.dl-fab');
  await page.click('.act-edit');
  await page.waitForFunction(() => !document.querySelector('#editSave').disabled);
  assert.equal(await page.inputValue('#editQuery'), '南岸乐队 夏天的风');
  await page.fill('#editTitle', '手动歌名');
  await page.click('#editSearch');
  await page.waitForFunction(() => document.querySelector('#matchStatus').textContent.includes('4 张'));
  assert.equal(await page.locator('.candidate').count(), 4);
  const match = page.locator('.candidate').filter({ hasText: '海边现场' });
  await match.click();
  assert.equal(await page.inputValue('#editTitle'), '手动歌名');
  const art = await page.getAttribute('#editImage','src');
  await page.check('[value="info"]');
  await page.locator('.candidate').filter({ hasText: '午后电台' }).click();
  assert.equal(await page.getAttribute('#editImage','src'), art);
  assert.equal(await page.inputValue('#editAlbum'), '午后电台');
  await page.check('[value="all"]');
  await match.click();
  assert.equal(await page.inputValue('#editTitle'), '夏天的风 (Live)');
  await page.click('.edit-head');
  if (process.env.EDITOR_PREVIEW) await page.screenshot({path:process.env.EDITOR_PREVIEW});
  await page.click('#editRestore');
  assert.match(await page.getAttribute('#editImage','src'), /cover\?v=1/);
  await page.setInputFiles('#editFile',{name:'cover.png',mimeType:'image/png',buffer:Buffer.from(images[0],'base64')});
  await page.waitForFunction(() => document.querySelector('#editImage').src.startsWith('blob:'));
  await page.fill('#editTitle','改好的歌名');
  await page.check('#editRename');
  await page.mouse.click(8,8);
  assert.equal(await page.isVisible('#editor'),true);
  assert.equal(saved,0);
  await page.click('#editSave');
  await page.waitForSelector('#editor',{state:'hidden'});
  assert.equal(saved,1);
  await page.waitForFunction(() => document.querySelector('.dl-name').textContent === '改好的歌名');
  assert.equal(await page.getAttribute('.dl-fab','aria-expanded'),'true');
  await page.click('.act-edit');
  await page.waitForSelector('#editTitle:enabled');
  await page.keyboard.press('Escape');
  assert.equal(await page.isVisible('#editor'),false);
  assert.deepEqual(errors,[]);
  console.log('Editor checks passed');
}
(async () => {
  const browser = await chromium.launch({channel:'chrome'});
  try { await test(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode=1; });
