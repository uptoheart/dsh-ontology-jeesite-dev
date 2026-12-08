/* JeeSite 开发面板：环境 / 工程 / 动作编排 */

async function loadEnv() {
  const pill = $('#envPill');
  try {
    const env = await api('/api/jeesite/env');
    state.env = env;
    const py = env.python || {};
    if (py.ready) {
      pill.textContent = `Python ${py.version} 就绪`;
      pill.className = 'env-pill ok';
    } else if (!py.available) {
      pill.textContent = '未检测到 Python';
      pill.className = 'env-pill bad';
    } else {
      pill.textContent = `Python ${py.version} · ${py.missing?.length ? '缺依赖 ' + py.missing.join('/') : '未就绪'}`;
      pill.className = 'env-pill bad';
    }
    if (py.message) term(`[env] ${py.message}`, py.ready ? 'ok' : 'err');
    if (!env.odoBundle) term('[env] 内置 odo 引擎缺失，请重新安装插件', 'err');
  } catch (err) {
    pill.textContent = '环境检测失败';
    pill.className = 'env-pill bad';
    term(`[env] ${err.message}`, 'err');
  }
}

async function loadSuites() {
  try {
    state.suites = await api('/api/jeesite/suites') || [];
  } catch {
    state.suites = [];
  }
  const sel = $('#newSuite');
  if (sel) {
    sel.innerHTML = '<option value="">不绑定（仅初始化模板）</option>'
      + state.suites.map(s => `<option value="${esc(s.suiteId)}">${esc(s.project || s.domain)}（${esc(s.suiteId)}）</option>`).join('');
  }
}

async function loadProjects(selectId) {
  try {
    state.projects = await api('/api/jeesite/projects') || [];
  } catch (err) {
    toast('加载工程失败：' + err.message, 'err');
    return;
  }
  const sel = $('#projectSelect');
  if (sel) {
    sel.innerHTML = state.projects.length
      ? state.projects.map(p => `<option value="${esc(p.id)}">${esc(p.name)} · ${esc(p.path)}</option>`).join('')
      : '<option value="">（暂无工程）</option>';
    const target = selectId || state.currentId || state.projects[0]?.id || '';
    sel.value = target;
  }
  state.currentId = sel?.value || null;
  if (state.currentId) await loadStatus();
  else $('#statusCard').style.display = 'none';
}

function renderStatus() {
  const st = state.status;
  const card = $('#statusCard');
  if (!st) { card.style.display = 'none'; return }
  card.style.display = '';
  const p = st.project;
  $('#statusTitle').textContent = `工程状态 · ${p.name}`;

  const modelCount = Object.keys(st.modelFiles || {}).length;
  const modelOk = Object.values(st.modelFiles || {}).filter(Boolean).length;
  const gen = st.generated || {};
  $('#kpis').innerHTML = `
    <div class="kpi"><div class="k">工程目录</div><div class="v" style="font-size:12px;word-break:break-all">${esc(p.path)}</div>
      <div class="n">${st.configFound ? '配置已就绪' : '缺少 ontology.config.yaml'}</div></div>
    <div class="kpi"><div class="k">域</div><div class="v">${(st.domains || []).length}</div>
      <div class="n">${(st.domains || []).map(esc).join('、') || '尚未导入本体'}</div></div>
    <div class="kpi"><div class="k">七模型</div><div class="v">${modelOk}/${modelCount}</div>
      <div class="n">${modelOk === modelCount && modelCount > 0 ? '结构齐备' : '存在缺失模型'}</div></div>
    <div class="kpi"><div class="k">DDL</div><div class="v">${(gen.ddl || []).length}</div><div class="n">建表脚本</div></div>
    <div class="kpi"><div class="k">Entity</div><div class="v">${(gen.entity || []).length}</div><div class="n">Java 实体</div></div>
    <div class="kpi"><div class="k">关系图</div><div class="v">${(gen.graph || []).length}</div><div class="n">七模型可视化</div></div>`

  const stage = st.stage || {}
  const stageHtml = Object.keys(stage).length
    ? Object.entries(stage).map(([d, s]) => `<span class="tag ok">${esc(d)} · ${esc(s)}</span>`).join(' ')
    : '<span class="tag">尚无阶段审批记录</span>'
  $('#stageRow').innerHTML = `<span class="hint">阶段：</span>${stageHtml}`

  const domSel = $('#domainSelect')
  const opts = ['<option value="">全部域</option>', ...(st.domains || []).map(d => `<option value="${esc(d)}">${esc(d)}</option>`)].join('')
  if (domSel.innerHTML !== opts) domSel.innerHTML = opts

  const missing = Object.entries(st.modelFiles || {}).filter(([, ok]) => !ok).map(([f]) => f)
  if (missing.length) term(`[status] 缺失模型：${missing.join('、')}`, 'err')
}

async function loadStatus() {
  if (!state.currentId) return
  try {
    state.status = await api(`/api/jeesite/projects/${encodeURIComponent(state.currentId)}/status`);
    renderStatus();
  } catch (err) {
    toast('读取工程状态失败：' + err.message, 'err');
  }
}

async function createProject() {
  const name = $('#newName').value.trim();
  const path = $('#newPath').value.trim();
  if (!name || !path) { toast('工程名称与目录必填', 'err'); return }
  const modules = $('#newModules').value.split(/[,，\s]+/).filter(Boolean);
  setBusy(true);
  term(`[create] ${name} → ${path}`, 'cmd');
  try {
    const data = await api('/api/jeesite/projects', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name, path,
        suiteId: $('#newSuite').value || undefined,
        l1: $('#newL1').value.trim() || undefined,
        l2: $('#newL2').value.trim() || undefined,
        modules: modules.length ? modules : undefined,
      }),
    });
    if (data.init) printOdo(data.init);
    if (data.imported) term(`[import] 写入 ${data.imported.written.length} 个模型文件，前缀 ${data.imported.prefix}`, 'ok');
    term(`[create] 工程 ${data.project.name} 就绪`, 'ok');
    toast('工程创建完成', 'ok');
    $('#newForm').style.display = 'none';
    await loadProjects(data.project.id);
  } catch (err) {
    term(`[create] ${err.message}`, 'err');
    toast('创建失败：' + err.message, 'err');
  } finally {
    setBusy(false);
  }
}

function printOdo(r) {
  if (!r) return
  term(`$ ${r.command || ''}`, 'cmd');
  if (r.stdout) term(r.stdout);
  if (r.stderr) term(r.stderr, r.ok ? '' : 'err');
  term(`→ exit ${r.exitCode} · ${r.durationMs}ms ${r.ok ? '成功' : '失败'}`, r.ok ? 'ok' : 'err');
}

async function runAction(action) {
  if (!state.currentId) { toast('请先选择工程', 'err'); return }
  setBusy(true);
  const domain = $('#domainSelect').value || undefined;
  term(`\n[${action}] ${currentProject()?.name || ''} ${domain ? '· ' + domain : ''}`, 'cmd');
  try {
    const r = await api(`/api/jeesite/projects/${encodeURIComponent(state.currentId)}/action`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, domain }),
    });
    printOdo(r);
    toast(r.ok ? `${action} 完成` : `${action} 未通过`, r.ok ? 'ok' : 'err');
    await loadStatus();
  } catch (err) {
    term(`[${action}] ${err.message}`, 'err');
    toast(`${action} 失败：${err.message}`, 'err');
  } finally {
    setBusy(false);
  }
}

async function runGen(what) {
  if (!state.currentId) { toast('请先选择工程', 'err'); return }
  setBusy(true);
  const domain = $('#domainSelect').value || undefined;
  term(`\n[gen ${what}] ${currentProject()?.name || ''}`, 'cmd');
  try {
    const r = await api(`/api/jeesite/projects/${encodeURIComponent(state.currentId)}/action`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'gen', what, domain }),
    });
    printOdo(r);
    toast(`生成 ${what} ${r.ok ? '完成' : '失败'}`, r.ok ? 'ok' : 'err');
    await loadStatus();
  } catch (err) {
    term(`[gen ${what}] ${err.message}`, 'err');
    toast(`生成失败：${err.message}`, 'err');
  } finally {
    setBusy(false);
  }
}

async function runImport() {
  if (!state.currentId) { toast('请先选择工程', 'err'); return }
  const project = currentProject();
  const suite = $('#newSuite').value || project?.suiteId;
  if (!suite) { toast('请先在新建表单或工程配置中选择本体套件', 'err'); return }
  setBusy(true);
  term(`\n[import] suite=${suite}`, 'cmd');
  try {
    const r = await api(`/api/jeesite/projects/${encodeURIComponent(state.currentId)}/import`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ suiteId: suite, force: true }),
    });
    term(`写入 ${r.written.length} 个模型文件（${r.aggregates} 个聚合，前缀 ${r.prefix}）`, 'ok');
    if (r.skipped.length) term(`跳过 ${r.skipped.length} 个已存在文件`, 'err');
    toast('本体导入完成', 'ok');
    await loadStatus();
  } catch (err) {
    term(`[import] ${err.message}`, 'err');
    toast('导入失败：' + err.message, 'err');
  } finally {
    setBusy(false);
  }
}

async function deleteProject() {
  if (!state.currentId) return
  if (!confirm('仅从工程清单移除，不删除磁盘文件。继续？')) return
  try {
    await api(`/api/jeesite/projects/${encodeURIComponent(state.currentId)}`, { method: 'DELETE' });
    toast('已移除工程', 'ok');
    state.currentId = null;
    await loadProjects();
    termReset('等待操作…');
  } catch (err) {
    toast('移除失败：' + err.message, 'err');
  }
}

function bindPanel() {
  $('#btnNew')?.addEventListener('click', () => {
    const form = $('#newForm');
    form.style.display = form.style.display === 'none' ? '' : 'none';
  });
  $('#btnCancel')?.addEventListener('click', () => { $('#newForm').style.display = 'none' })
  $('#btnCreate')?.addEventListener('click', createProject)
  $('#btnRefresh')?.addEventListener('click', async () => { await loadProjects(); await loadStatus() })
  $('#btnClear')?.addEventListener('click', () => termReset('等待操作…'))
  $('#btnDelete')?.addEventListener('click', deleteProject)
  $('#projectSelect')?.addEventListener('change', async (e) => {
    state.currentId = e.target.value || null;
    if (state.currentId) await loadStatus();
    else $('#statusCard').style.display = 'none';
  })
  document.querySelectorAll('button[data-action]').forEach(b => {
    b.addEventListener('click', () => {
      const a = b.dataset.action;
      if (a === 'import') runImport();
      else runAction(a);
    });
  });
  document.querySelectorAll('button[data-gen]').forEach(b => {
    b.addEventListener('click', () => runGen(b.dataset.gen));
  });
}
