const state = { selected: null };

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

async function loadJobs() {
  const data = await api('/api/v1/jobs');
  const wrap = $('jobs');
  wrap.innerHTML = '';
  if (!data.items.length) {
    wrap.innerHTML = '<div class="meta">暂无任务</div>';
    return;
  }
  for (const job of data.items) {
    const el = document.createElement('div');
    el.className = 'job';
    el.innerHTML = `
      <div class="job-head">
        <strong>${job.id.slice(0, 8)}</strong>
        <span class="status ${job.status}">${job.status}</span>
      </div>
      <div class="progress"><i style="width:${job.progress || 0}%"></i></div>
      <div class="meta">${escapeHtml(job.stage || '')} · ${formatTime(job.created_at)}</div>
      <div class="report-list" data-job="${job.id}"></div>`;
    el.addEventListener('click', () => selectJob(job.id));
    wrap.appendChild(el);
  }
}

async function selectJob(jobId) {
  state.selected = jobId;
  await refreshSelected();
}

async function refreshSelected() {
  if (!state.selected) return;
  const job = await api(`/api/v1/jobs/${state.selected}`);
  const reports = await api(`/api/v1/jobs/${state.selected}/reports`).catch(() => ({ items: [] }));
  const el = document.querySelector(`.report-list[data-job="${state.selected}"]`);
  if (el) {
    el.innerHTML = reports.items.map((item) =>
      `<a href="/api/v1/jobs/${state.selected}/outputs/${encodeURIComponent(item.relative_path)}">${escapeHtml(item.name)}</a>`
    ).join('');
  }
}

function formatTime(value) {
  return value ? new Date(value).toLocaleString('zh-CN') : '-';
}

function escapeHtml(value) {
  return String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

$('createBtn').addEventListener('click', async () => {
  const files = $('files').files;
  const error = $('createError');
  error.textContent = '';
  if (!files.length) {
    error.textContent = '请先选择 Excel 文件';
    return;
  }
  const form = new FormData();
  for (const file of files) form.append('files', file);
  form.append('run_llm', $('runLlm').checked ? 'true' : 'false');
  form.append('bu_name', $('buName').value.trim());
  const btn = $('createBtn');
  btn.disabled = true;
  try {
    await api('/api/v1/jobs', { method: 'POST', body: form });
    $('files').value = '';
    $('buName').value = '';
    await loadJobs();
  } catch (err) {
    error.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
});

$('refreshBtn').addEventListener('click', loadJobs);
loadJobs();
setInterval(async () => {
  await loadJobs();
  if (state.selected) await refreshSelected();
}, 2500);
