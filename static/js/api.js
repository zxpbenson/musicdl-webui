export async function request(url, method = 'GET', data) {
  const options = { method };
  if (data !== undefined) {
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(url, options);
  const result = await response.json();
  if (response.ok === false || result.error) throw new Error(result.error || '请求失败');
  return result;
}

export function events(url) {
  return new EventSource(url);
}

export async function resolveFavorite(track) {
  const url = '/api/favorites/' + encodeURIComponent(track.key) + '/resolve';
  const result = await request(url, 'POST');
  if (result.ok) return result;
  throw new Error(result.reason === 'source_down' ? '音源暂时不可用' : '该曲目暂时无法解析');
}
