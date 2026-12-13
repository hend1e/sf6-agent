export const apiRoot = '/api/v1';

function message(data) {
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail)) return data.detail.map((x) => x.msg).join(' · ');
  return '请求失败，请稍后重试';
}

export async function request(path, method = 'GET', body) {
  const result = await fetch(apiRoot + path, {
    method,
    cache: 'no-store',
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await result.json().catch(() => ({}));
  if (result.status === 401 && path !== '/auth/login')
    window.dispatchEvent(new Event('roundlab-expired'));
  if (result.status === 429) throw new Error('操作过于频繁，请稍后重试。');
  if (!result.ok) throw new Error(message(data));
  return data;
}

export function upload(data, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', apiRoot + '/videos/upload');
    xhr.responseType = 'json';
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onerror = () => reject(new Error('连接中断，请重新上传'));
    xhr.onload = () => {
      if (xhr.status === 401) window.dispatchEvent(new Event('roundlab-expired'));
      if (xhr.status === 413) reject(new Error('录像不能超过 5 GiB'));
      else if (xhr.status >= 400) reject(new Error(message(xhr.response || {})));
      else resolve(xhr.response);
    };
    xhr.send(data);
  });
}

export function time(seconds = 0, precise = false) {
  const whole = Math.max(0, Math.floor(seconds));
  const parts = [Math.floor(whole / 60), whole % 60].map((x) => String(x).padStart(2, '0'));
  return (
    parts.join(':') + (precise ? '.' + String(Math.floor(seconds * 100) % 100).padStart(2, '0') : '')
  );
}

export function date(value) {
  return new Date(value).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Shanghai',
  });
}

export const labels = {
  good: '合理',
  mistake: '可改进',
  unknown: '待确认',
  success: '有利',
  failure: '不利',
};
export const statuses = { done: '已完成', queued: '排队中', processing: '解析中', failed: '解析失败' };
export const score = (value) => (value == null ? '—' : value + '%');
