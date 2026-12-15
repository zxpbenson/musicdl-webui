import { $, toast } from './utils.js';
import { events, request } from './api.js';
import { state, syncState } from './store.js';
import { refreshNowPlaying } from './player.js';

const modal = $('#editor');
const form = $('#editForm');
const save = $('#editSave');
const preview = $('#editImage');
const results = $('#editResults');
const status = $('#matchStatus');
const fields = ['song_name', 'singers', 'album'];
let session;
let search;

function error(message = '') {
  $('#editError').hidden = !message;
  $('#editError').textContent = message;
}

function stopSearch() {
  search?.stream.close();
  search?.controller.abort();
  search = null;
}

function release() {
  stopSearch();
  for (const url of session.urls) URL.revokeObjectURL(url);
  results.replaceChildren();
  preview.removeAttribute('src');
  session = null;
}

function dismiss() {
  if (session.saving) return;
  if (session.dirty && !confirm('放弃尚未保存的修改？')) return;
  modal.close();
}

modal.addEventListener('cancel', event => {
  event.preventDefault();
  dismiss();
});
modal.addEventListener('close', release);
$('#editCancel').onclick = $('#editClose').onclick = dismiss;

function setPreview(choice) {
  session.choice = choice;
  const url = choice?.url || session.original;
  preview.hidden = !url;
  if (url) preview.src = url;
  else preview.removeAttribute('src');
  $('#editRestore').disabled = !choice;
}

export async function openEditor(track) {
  if (modal.open || !track.download_id) return;
  const root = '/api/downloads/' + encodeURIComponent(track.download_id);
  const current = { root, track, urls: new Set() };
  session = current;
  form.reset();
  error();
  status.textContent = '使用顶部已选音乐源搜索。选择结果后，点击保存才会写入文件。';
  $('#editName').textContent = track.name || track.song_name;
  $('#editBody').disabled = save.disabled = true;
  $('#editRename').disabled = true;
  setPreview(null);
  modal.showModal();
  try {
    const info = await request(root + '/metadata');
    if (session !== current) return;
    current.info = info;
    current.original = info.has_cover ? root + '/cover?v=' + info.revision : '';
    $('#editName').textContent = info.name;
    for (const field of fields) form.elements[field].value = info[field] || '';
    $('#editQuery').value = [info.singers, info.song_name].filter(Boolean).join(' ');
    setPreview(null);
    $('#editBody').disabled = save.disabled = $('#editRename').disabled = false;
    $('#editTitle').focus();
  } catch (err) {
    if (session === current) error(err.message);
  }
}

form.oninput = event => {
  if (fields.includes(event.target.name) || event.target.id === 'editRename') session.dirty = true;
};

async function decode(blob) {
  if (blob.size > 8 * 1024 * 1024) throw Error('封面不能超过 8 MB');
  const image = await createImageBitmap(blob);
  try {
    const { width, height } = image;
    if (width * height > 24000000) throw Error('封面像素过大，请选择较小的图片');
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 16;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(image, 0, 0, 16, 16);
    const fingerprint = canvas.toDataURL();
    if (!['image/png', 'image/jpeg'].includes(blob.type)) {
      canvas.width = width;
      canvas.height = height;
      ctx.drawImage(image, 0, 0);
      blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
      if (!blob || blob.size > 8388608) throw Error('转换后的图片过大');
    }
    return { blob, width, height, fingerprint };
  } finally {
    image.close();
  }
}

function attachURL(image) {
  image.url = URL.createObjectURL(image.blob);
  session.urls.add(image.url);
  return image;
}

$('#editUpload').onclick = () => $('#editFile').click();
$('#editFile').onchange = async event => {
  const current = session;
  const file = event.target.files[0];
  if (!file) return;
  event.target.value = '';
  try {
    const image = await decode(file);
    if (session !== current || current.saving) return;
    error();
    setPreview(attachURL(image));
    session.dirty = true;
    results.querySelectorAll('button').forEach(btn => btn.setAttribute('aria-pressed', 'false'));
  } catch (err) {
    if (session === current) error(err.name === 'InvalidStateError' ? '无法读取这张图片' : err.message);
  }
};
$('#editRestore').onclick = () => {
  setPreview(null);
  results.querySelectorAll('button').forEach(btn => btn.setAttribute('aria-pressed', 'false'));
};

function addCandidate(track, image) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'candidate';
  button.setAttribute('aria-pressed', 'false');
  const img = new Image();
  img.src = attachURL(image).url;
  img.alt = track.album || track.song_name;
  button.append(img);
  for (const [tag, text] of [
    ['span', track.song_name],
    ['small', [track.singers, track.album].filter(Boolean).join(' · ')],
    ['small', (track.source_label || track.source) + ' · ' + image.width + '×' + image.height],
  ]) {
    const line = document.createElement(tag);
    line.textContent = line.title = text;
    button.append(line);
  }
  button.onclick = () => {
    const mode = form.elements.apply.value;
    if (mode !== 'info') setPreview(image);
    if (mode !== 'cover') {
      for (const field of fields) {
        if (track[field]) form.elements[field].value = track[field];
      }
    }
    session.dirty = true;
    results.querySelectorAll('button').forEach(btn => btn.setAttribute('aria-pressed', String(btn === button)));
    error();
  };
  results.append(button);
}

function match() {
  const keyword = $('#editQuery').value.trim();
  if (!keyword) return $('#editQuery').focus();
  stopSearch();
  for (const url of session.urls) {
    if (url !== session.choice?.url) {
      URL.revokeObjectURL(url);
      session.urls.delete(url);
    }
  }
  results.replaceChildren();
  const sources = [...document.querySelectorAll('.chip.on')].map(c => c.dataset.id);
  const stream = events('/api/search?' + new URLSearchParams({ q: keyword, sources: sources.join(',') }));
  const job = { stream, controller: new AbortController() };
  search = job;
  const seen = new Set();
  let pending = 0;
  let done = false;
  function update() {
    if (search !== job) return;
    status.textContent = !done || pending ? '正在查找封面…' :
      seen.size ? `找到 ${seen.size} 张封面，点击结果应用到上方预览` : '未找到可用封面，请换个关键词或上传图片';
  }
  update();
  stream.addEventListener('result', async event => {
    if (search !== job) return;
    const track = JSON.parse(event.data);
    if (!track.cover_url) return;
    pending++;
    try {
      const response = await fetch('/api/cover/' + track.token, { signal: job.controller.signal });
      if (!response.ok) return;
      const image = await decode(await response.blob());
      if (search !== job || seen.has(image.fingerprint)) return;
      seen.add(image.fingerprint);
      addCandidate(track, image);
    } catch { /* Ignore broken thumbnails and cancelled requests. */ }
    finally { pending--; update(); }
  });
  stream.addEventListener('done', () => { done = true; stream.close(); update(); });
  stream.onerror = () => {
    stream.close();
    if (search === job) status.textContent = '搜索连接中断，请重试';
  };
}

$('#editSearch').onclick = match;
$('#editQuery').onkeydown = event => {
  if (event.key === 'Enter') {
    event.preventDefault();
    if (!event.isComposing) match();
  }
};

form.onsubmit = async event => {
  event.preventDefault();
  if (save.disabled) return;
  const data = new FormData();
  for (const field of fields) data.set(field, form.elements[field].value.trim());
  data.set('revision', session.info.revision);
  data.set('rename', String($('#editRename').checked));
  if (session.choice) data.set('cover', session.choice.blob, 'cover');
  save.disabled = session.saving = $('#editBody').disabled = $('#editRename').disabled = true;
  save.textContent = '保存中…';
  try {
    const response = await fetch(session.root + '/metadata', { method: 'POST', body: data });
    const info = await response.json();
    if (!response.ok || info.error) throw Error(info.error || '保存失败');
    Object.assign(session.track, info);
    const favorite = state.favoriteRows.get(info.key);
    if (favorite) for (const field of fields) favorite[field] = info[field];
    refreshNowPlaying(session.track);
    modal.close();
    toast('歌曲信息已保存');
    syncState();
  } catch (err) {
    error(err.message);
  } finally {
    save.textContent = '保存修改';
    save.disabled = session.saving = $('#editBody').disabled = $('#editRename').disabled = false;
  }
};
