/* JeeSite 开发面板核心：接口封装与通用交互 */
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const state = {
  env: null,
  projects: [],
  suites: [],
  currentId: null,
  status: null,
  busy: false,
};

let toastTimer = null;
function toast(msg, type) {
  const el = $('#toast');
  if (!el) return;
  el.textContent = msg;
  el.className = 'show' + (type ? ' ' + type : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = ''; }, 2800);
}

async function api(path, opts) {
  const res = await fetch(path, opts);
  let json = null;
  try { json = await res.json(); } catch { /* 非 JSON */ }
  if (!res.ok || (json && json.success === false)) {
    throw new Error((json && (json.message || json.error)) || (res.status + ' ' + res.statusText));
  }
  return json ? json.data : null;
}

function term(line, cls) {
  const el = $('#terminal');
  if (!el) return;
  if (el.dataset.placeholder === '1' || el.textContent === '等待操作…') { el.textContent = ''; el.dataset.placeholder = '0'; }
  const span = document.createElement('span');
  if (cls) span.className = cls;
  span.textContent = line + '\n';
  el.appendChild(span);
  el.scrollTop = el.scrollHeight;
}

function termReset(text) {
  const el = $('#terminal');
  if (!el) return;
  el.textContent = text;
  el.dataset.placeholder = '1';
}

function currentProject() {
  return state.projects.find(p => p.id === state.currentId) || null;
}

function setBusy(busy) {
  state.busy = busy;
  document.querySelectorAll('main button').forEach(b => {
    if (!b.dataset.action && !b.dataset.gen) return;
    b.disabled = busy;
  });
}
