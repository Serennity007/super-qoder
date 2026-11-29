/* super-qoder 面板脚本 */
(() => {
  const params = new URLSearchParams(location.search);
  const token = params.get('t') || sessionStorage.getItem('sq_token') || '';
  const embed = params.get('embed') === '1';
  if (params.get('t')) {
    sessionStorage.setItem('sq_token', token);
    history.replaceState(null, '', location.pathname);
  }
  if (embed) document.body.classList.add('sq-embed');

  const $ = (sel, root = document) => root.querySelector(sel);
  const cards = {
    cn: $('.card[data-site="cn"]'),
    global: $('.card[data-site="global"]'),
  };

  let state = null;
  let busy = false;
  let ticker = null;

  /* ---------------------------------------------------------- 工具 */

  async function api(path, options = {}) {
    const res = await fetch(path, {
      ...options,
      headers: {
        'X-SQ-Token': token,
        'Content-Type': 'application/json',
        ...(options.headers || {}),
      },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function fmtClock(ts) {
    const d = new Date(ts * 1000);
    const p = (n) => String(n).padStart(2, '0');
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function fmtDay(ts) {
    const d = new Date(ts * 1000);
    const p = (n) => String(n).padStart(2, '0');
    return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function fmtDuration(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;
    return [h, m, s].map((v) => String(v).padStart(2, '0')).join(':');
  }

  function fmtExpiry(iso) {
    if (!iso) return '未知';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    const p = (n) => String(n).padStart(2, '0');
    const sameYear = d.getFullYear() === new Date().getFullYear();
    return `${sameYear ? '' : d.getFullYear() + '-'}${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  const CHIP = {
    claimed: ['ok', '今日已领'],
    claimable: ['claimable', '可领取'],
    none: ['', '无活动'],
    expired: ['warn', '已过期'],
    offline: ['warn', '未登录'],
    error: ['err', '查询失败'],
  };
  const DOT = { claimed: 'ok', claimable: 'claimable', none: '', expired: 'warn', offline: 'warn', error: 'err' };

  let toastTimer = null;
  function toast(message, kind = '') {
    const el = $('#toast');
    el.textContent = message;
    el.className = `toast show ${kind}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.className = 'toast'; }, 4200);
  }

  /* ---------------------------------------------------------- 渲染 */

  function renderCard(site, data) {
    const card = cards[site];
    if (!card || !data) return;

    const [chipClass, chipText] = CHIP[data.status] || ['', data.status];
    const dot = $('[data-dot]', card);
    dot.className = `dot ${DOT[data.status] || ''}`;
    const chip = $('[data-chip]', card);
    chip.className = `chip ${chipClass}`;
    chip.textContent = chipText;

    const credits = data.status === 'claimed' ? data.claimed_credits
      : data.status === 'claimable' ? data.claimable_credits
        : (data.today_credits || 0);
    $('[data-credits]', card).textContent = credits || 0;
    $('[data-status]', card).textContent = data.status_text || '';

    const userEl = $('[data-user]', card);
    userEl.textContent = data.user || (data.uid ? `UID ${String(data.uid).slice(0, 10)}` : '已登录');
    userEl.title = data.dir || '';
    $('[data-window]', card).textContent = data.window || '—';
    $('[data-token]', card).textContent = data.token_expired ? '已过期' : fmtExpiry(data.expires_at);

    const last = (state.history || []).find((row) => row.site === site && row.ok);
    $('[data-last]', card).textContent = last ? `${fmtDay(last.ts)} · +${last.credits || 0}` : '—';

    const error = $('[data-error]', card);
    if (data.error && data.status !== 'none') {
      error.hidden = false;
      error.textContent = data.error;
    } else {
      error.hidden = true;
      error.textContent = '';
    }

    const btn = $('[data-claim]', card);
    btn.disabled = busy || data.status !== 'claimable';
    btn.textContent = data.status === 'claimable'
      ? `领取 ${data.claimable_credits || ''} Credits`.trim()
      : data.status === 'claimed' ? '本轮已领取' : '暂无可领';
  }

  function renderCountdowns() {
    if (!state) return;
    const now = Date.now() / 1000;
    for (const data of state.sites) {
      const card = cards[data.site];
      if (!card) continue;
      const el = $('[data-countdown]', card);
      if (data.status === 'claimable' && data.window_end) {
        el.innerHTML = `本轮剩余 <b>${fmtDuration(data.window_end - now)}</b>`;
      } else if (data.status === 'claimed' && data.window_end) {
        el.innerHTML = `本轮窗口关闭于 ${fmtClock(data.window_end)}`;
      } else if (data.status === 'none' || data.status === 'claimed') {
        el.innerHTML = `下一轮开启还剩 <b>${fmtDuration((data.next_window || 0) - now)}</b>`;
      } else {
        el.textContent = '';
      }
    }
  }

  function renderHistory(rows) {
    const ul = $('#history');
    if (!rows.length) {
      ul.innerHTML = '<li class="empty">还没有记录，点上面的「立即领取」试试。</li>';
      return;
    }
    ul.innerHTML = '';
    for (const row of rows) {
      const li = document.createElement('li');
      const t = document.createElement('span');
      t.className = 't';
      t.textContent = fmtDay(row.ts);
      const s = document.createElement('span');
      s.className = 's';
      s.textContent = row.label || row.site;
      const m = document.createElement('span');
      m.className = `m${row.ok ? '' : ' fail'}`;
      m.textContent = row.message || '';
      m.title = row.message || '';
      li.append(t, s, m);
      ul.append(li);
    }
  }

  function nextRunLabel(settings) {
    if (!settings.auto_claim) return '自动领取：已关闭';
    const times = (settings.claim_times || []).slice().sort();
    if (!times.length) return '自动领取：已开启';
    const now = new Date();
    const nowMin = now.getHours() * 60 + now.getMinutes();
    const today = times.find((t) => {
      const [h, m] = t.split(':').map(Number);
      return h * 60 + m > nowMin + 1;
    });
    const shown = today || times[0];
    return `下次自动领取：${shown}${today ? '' : '（明天）'}`;
  }

  function render() {
    if (!state) return;
    for (const data of state.sites) renderCard(data.site, data);
    renderHistory(state.history || []);
    renderCountdowns();
    $('#nextRun').textContent = nextRunLabel(state.settings || {});
    $('#autoClaim').checked = !!(state.settings || {}).auto_claim;
    $('#autoState').textContent = (state.settings || {}).auto_claim ? '自动领取已开启' : '自动领取已关闭';
    $('#log').textContent = (state.log || []).join('\n') || '暂无日志';
    renderTools();
    renderStats();
  }

  function renderStats() {
    const st = state.stats;
    const box = $('#statsBars');
    const foot = $('#statsFoot');
    if (!box || !st) return;
    box.innerHTML = '';
    const peak = st.peak || 1;
    for (const day of st.days || []) {
      const bar = document.createElement('div');
      bar.className = 'bar';
      bar.title = `${day.day}：${day.ok} 次成功 / ${day.fail} 次失败，${day.credits} Credits`;
      const fill = document.createElement('i');
      fill.style.height = Math.max(2, Math.round(((day.credits || 0) / peak) * 100)) + '%';
      const label = document.createElement('span');
      label.textContent = String(day.day).slice(3);
      bar.append(fill, label);
      box.append(bar);
    }
    if (foot) {
      const sites = (st.by_site || []).map((x) => `${x.label} ${x.credits}`).join(' · ');
      foot.textContent = `近 14 天：${st.total_claims} 次成功，共 ${st.total_credits} Credits${sites ? '（' + sites + '）' : ''}`;
    }
    if ($('#statsSummary')) {
      $('#statsSummary').textContent = `共 ${st.total_credits} Credits`;
    }
  }

  /* ---------------------------------------------------------- 增强区 */

  function renderTools() {
    const awake = $('#awakeToggle');
    if (awake) awake.checked = !!(state.keep_awake && state.keep_awake.keep_awake);

    const ul = $('#accountList');
    const rows = state.accounts || [];
    if (ul) {
      ul.innerHTML = '';
      if (!rows.length) {
        ul.innerHTML = '<li class="acc-empty">还没有快照，输入备注名后点「绑定当前」</li>';
      } else {
        for (const row of rows) {
          const li = document.createElement('li');
          const name = document.createElement('span');
          name.className = 'acc-name';
          name.textContent = row.name;
          name.title = row.source || '';
          const site = document.createElement('span');
          site.className = 'acc-site';
          site.textContent = row.label || row.site;
          const use = document.createElement('button');
          use.textContent = '切换';
          use.addEventListener('click', () => useAccount(row.name));
          const del = document.createElement('button');
          del.className = 'danger';
          del.textContent = '删除';
          del.addEventListener('click', () => deleteAccount(row.name));
          li.append(name, site, use, del);
          ul.append(li);
        }
      }
    }

    const themeList = $('#themeList');
    if (themeList) {
      const options = [['default', '默认'], ['aurora', '极光紫'], ['ocean', '深海青'], ['amber', '暖阳'], ['mono', '灰阶']];
      const current = (state.settings && state.settings.theme) || 'default';
      themeList.innerHTML = '';
      for (const [key, label] of options) {
        const chip = document.createElement('button');
        chip.className = 'chip-btn' + (key === current ? ' active' : '');
        chip.textContent = label;
        chip.addEventListener('click', () => setTheme(key));
        themeList.append(chip);
      }
    }

    const wpList = $('#wallpaperList');
    if (wpList) {
      const options = [['none', '无'], ['aurora', '极光'], ['warm', '暖霞'], ['forest', '森雾']];
      const current = (state.settings && state.settings.wallpaper) || 'none';
      wpList.innerHTML = '';
      for (const [key, label] of options) {
        const chip = document.createElement('button');
        chip.className = 'chip-btn' + (key === current ? ' active' : '');
        chip.textContent = label;
        chip.addEventListener('click', () => setWallpaper(key));
        wpList.append(chip);
      }
    }

    const enh = (state.settings && state.settings.enhance) || {};
    document.querySelectorAll('[data-enh]').forEach((cb) => { cb.checked = !!enh[cb.dataset.enh]; });

    const chips = $('#phraseList');
    const phrases = state.phrases || [];
    if (chips) {
      chips.innerHTML = '';
      if (!phrases.length) {
        chips.innerHTML = '<span class="acc-empty">还没有短语</span>';
      } else {
        for (const phrase of phrases) {
          const chip = document.createElement('span');
          chip.className = 'chip-btn';
          chip.title = phrase.text;
          const label = document.createElement('span');
          label.textContent = phrase.text;
          label.addEventListener('click', () => copyText(phrase.text));
          const x = document.createElement('button');
          x.className = 'chip-x';
          x.textContent = '×';
          x.title = '删除';
          x.addEventListener('click', (ev) => { ev.stopPropagation(); removePhrase(phrase.text); });
          chip.append(label, x);
          chips.append(chip);
        }
      }
    }
  }

  async function downloadUpdate() {
    toast('正在下载更新包…');
    try {
      const res = await api('/api/update', { method: 'POST', body: JSON.stringify({ action: 'download' }) });
      const r = res.result || {};
      if (!r.downloaded) {
        toast(r.reason === 'already-latest' ? '已经是最新版本' : '没有可下载的更新', 'ok');
        return;
      }
      if ($('#aboutUpdate')) $('#aboutUpdate').textContent = r.version + ' 已解压到 ' + r.staged;
      toast('更新包已下载并解压，退出托盘后覆盖安装', 'ok');
    } catch (err) { toast(`下载失败：${err.message}`, 'err'); }
  }

  async function saveNotify() {
    const cfg = {
      enabled: $('#notifyEnabled') ? $('#notifyEnabled').checked : false,
      webhook: $('#notifyWebhook') ? $('#notifyWebhook').value.trim() : '',
      serverchan: $('#notifyServerChan') ? $('#notifyServerChan').value.trim() : '',
    };
    try {
      await api('/api/notify', { method: 'POST', body: JSON.stringify({ action: 'save', config: cfg }) });
      toast('推送设置已保存', 'ok');
    } catch (err) { toast(`保存失败：${err.message}`, 'err'); }
  }

  async function loadNotify() {
    try {
      const res = await api('/api/notify', { method: 'POST', body: JSON.stringify({ action: 'get' }) });
      const cfg = res.config || {};
      if ($('#notifyEnabled')) $('#notifyEnabled').checked = !!cfg.enabled;
      if ($('#notifyWebhook')) $('#notifyWebhook').value = cfg.webhook || '';
      if ($('#notifyServerChan')) $('#notifyServerChan').value = cfg.serverchan || '';
    } catch (err) { /* 忽略 */ }
  }

  async function loadAbout() {
    try {
      const res = await api('/api/about', { method: 'POST', body: JSON.stringify({}) });
      const info = res.about || {};
      if ($('#aboutVersion')) $('#aboutVersion').textContent = 'v' + (info.version || '?');
      if ($('#aboutDir')) { $('#aboutDir').textContent = res.data_dir || '—'; $('#aboutDir').title = res.data_dir || ''; }
      if ($('#aboutLatest')) {
        if (info.error) {
          $('#aboutLatest').textContent = '检查失败：' + info.error;
        } else if (info.update_available) {
          $('#aboutLatest').textContent = info.latest + '（有新版本）';
        } else {
          $('#aboutLatest').textContent = (info.latest || '—') + '（已是最新）';
        }
      }
    } catch (err) { toast(`检查失败：${err.message}`, 'err'); }
  }

  async function loadSessions() {
    try {
      const res = await api('/api/sessions', { method: 'POST', body: JSON.stringify({ action: 'list', site: 'cn', limit: 15 }) });
      const ul = $('#sessionList');
      ul.innerHTML = '';
      const rows = res.sessions || [];
      if (!rows.length) { ul.innerHTML = '<li class="acc-empty">没有会话</li>'; return; }
      for (const row of rows) {
        const li = document.createElement('li');
        const name = document.createElement('span');
        name.className = 'acc-name';
        name.textContent = row.title;
        name.title = row.id;
        const meta = document.createElement('span');
        meta.className = 'acc-site';
        meta.textContent = row.messages + ' 条';
        const btn = document.createElement('button');
        btn.textContent = '导出';
        btn.addEventListener('click', async () => {
          try {
            const r = await api('/api/sessions', { method: 'POST', body: JSON.stringify({ action: 'export', id: row.id, site: 'cn' }) });
            toast('已导出到 ' + r.result.path, 'ok');
          } catch (err) { toast('导出失败：' + err.message, 'err'); }
        });
        li.append(name, meta, btn);
        ul.append(li);
      }
    } catch (err) { toast(`读取会话失败：${err.message}`, 'err'); }
  }

  async function loadModels() {
    try {
      const res = await api('/api/models', { method: 'POST', body: JSON.stringify({ action: 'list', site: 'cn' }) });
      const result = res.result || {};
      const box = $('#modelList');
      box.innerHTML = '';
      const models = result.models || [];
      if (!models.length) {
        box.innerHTML = '<span class="acc-empty">没读到模型列表' + (result.error ? '（' + result.error + '）' : '') + '</span>';
        return;
      }
      for (const name of models) {
        const chip = document.createElement('button');
        chip.className = 'chip-btn';
        chip.textContent = name;
        chip.addEventListener('click', () => switchModel(name));
        box.append(chip);
      }
      if ($('#modelCurrent')) $('#modelCurrent').textContent = '当前：' + (result.current || '—');
    } catch (err) { toast(`读取失败：${err.message}`, 'err'); }
  }

  async function switchModel(name) {
    toast(`正在切换到 ${name}…`);
    try {
      const res = await api('/api/models', { method: 'POST', body: JSON.stringify({ action: 'switch', site: 'cn', name }) });
      const r = res.result || {};
      if ($('#modelCurrent')) $('#modelCurrent').textContent = '当前：' + (r.current || '—');
      toast(r.switched ? `已切换到 ${name}` : `切换未生效（${r.clicked || '未知'}）`, r.switched ? 'ok' : 'err');
    } catch (err) { toast(`切换失败：${err.message}`, 'err'); }
  }

  async function setTheme(theme) {
    try {
      await api('/api/theme', { method: 'POST', body: JSON.stringify({ theme }) });
      if (state.settings) state.settings.theme = theme;
      renderTools();
      toast('主题已应用', 'ok');
    } catch (err) { toast(`主题设置失败：${err.message}`, 'err'); }
  }

  async function setWallpaper(wallpaper) {
    try {
      await api('/api/wallpaper', { method: 'POST', body: JSON.stringify({ wallpaper }) });
      if (state.settings) state.settings.wallpaper = wallpaper;
      renderTools();
      toast('壁纸已应用', 'ok');
    } catch (err) { toast(`壁纸设置失败：${err.message}`, 'err'); }
  }

  async function toggleEnhance(cb) {
    const key = cb.dataset.enh;
    try {
      const res = await api('/api/enhance', { method: 'POST', body: JSON.stringify({ enhance: { [key]: cb.checked } }) });
      if (state.settings) state.settings.enhance = res.enhance;
      toast(cb.checked ? '已开启，正在应用到客户端…' : '已关闭，正在应用…', 'ok');
    } catch (err) {
      cb.checked = !cb.checked;
      toast(`设置失败：${err.message}`, 'err');
    }
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
    } catch (err) {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy'); } catch (e) { /* ignore */ }
      ta.remove();
    }
    toast('已复制到剪贴板', 'ok');
  }

  async function useAccount(name) {
    if (!confirm(`切换到「${name}」会重启 Qoder 客户端，继续？`)) return;
    toast(`正在切换到 ${name}…`);
    try {
      const res = await api('/api/accounts', { method: 'POST', body: JSON.stringify({ action: 'use', name }) });
      toast(res.result && res.result.relaunched ? '已切换并重启客户端' : '已切换（客户端未自动重启）', 'ok');
      await loadState({ silent: true });
    } catch (err) { toast(`切换失败：${err.message}`, 'err'); }
  }

  async function deleteAccount(name) {
    if (!confirm(`删除快照「${name}」？`)) return;
    try {
      await api('/api/accounts', { method: 'POST', body: JSON.stringify({ action: 'unbind', name }) });
      toast('已删除', 'ok');
      await loadState({ silent: true });
    } catch (err) { toast(`删除失败：${err.message}`, 'err'); }
  }

  async function bindAccount() {
    const input = $('#accName');
    const name = (input.value || '').trim();
    if (!name) { toast('先输入一个备注名', 'err'); return; }
    const site = (state.sites[0] && state.sites[0].site) || 'cn';
    try {
      await api('/api/accounts', { method: 'POST', body: JSON.stringify({ action: 'bind', name, site }) });
      input.value = '';
      toast(`已绑定「${name}」`, 'ok');
      await loadState({ silent: true });
    } catch (err) { toast(`绑定失败：${err.message}`, 'err'); }
  }

  async function addPhrase() {
    const input = $('#phraseInput');
    const text = (input.value || '').trim();
    if (!text) return;
    const phrases = (state.phrases || []).map((p) => ({ text: p.text })).concat([{ text }]);
    try {
      const res = await api('/api/phrases', { method: 'POST', body: JSON.stringify({ phrases }) });
      state.phrases = res.phrases;
      input.value = '';
      renderTools();
      toast('已添加', 'ok');
    } catch (err) { toast(`添加失败：${err.message}`, 'err'); }
  }

  async function removePhrase(text) {
    const phrases = (state.phrases || []).filter((p) => p.text !== text).map((p) => ({ text: p.text }));
    try {
      const res = await api('/api/phrases', { method: 'POST', body: JSON.stringify({ phrases }) });
      state.phrases = res.phrases;
      renderTools();
    } catch (err) { toast(`删除失败：${err.message}`, 'err'); }
  }

  async function toggleAwake(input) {
    try {
      const res = await api('/api/keep-awake', { method: 'POST', body: JSON.stringify({ enabled: input.checked }) });
      if (state.keep_awake) state.keep_awake.keep_awake = res.keep_awake;
      toast(res.keep_awake ? '已开启防休眠' : '已关闭防休眠', 'ok');
    } catch (err) {
      input.checked = !input.checked;
      toast(`设置失败：${err.message}`, 'err');
    }
  }

  /* ---------------------------------------------------------- 交互 */

  async function loadState({ silent = false } = {}) {
    if (!silent) document.body.classList.add('loading');
    try {
      state = await api('/api/state');
      render();
    } catch (err) {
      if (err.message.includes('401')) {
        toast('面板会话已失效，请重新运行 super_qoder.py panel', 'err');
      } else {
        toast(`读取状态失败：${err.message}`, 'err');
      }
    } finally {
      document.body.classList.remove('loading');
    }
  }

  async function refresh(btn) {
    if (busy) return;
    if (btn) btn.classList.add('spinning');
    await loadState({ silent: true });
    if (btn) setTimeout(() => btn.classList.remove('spinning'), 400);
  }

  async function claim(site) {
    if (busy) return;
    busy = true;
    const card = cards[site];
    const btn = card ? $('[data-claim]', card) : null;
    if (btn) { btn.classList.add('loading'); btn.dataset.label = btn.textContent; btn.textContent = '领取中…'; }
    try {
      const res = await api('/api/claim', { method: 'POST', body: JSON.stringify({ site }) });
      const row = res.result;
      toast(row.message || '已处理', row.ok ? 'ok' : 'err');
      await loadState({ silent: true });
    } catch (err) {
      toast(`领取失败：${err.message}`, 'err');
    } finally {
      busy = false;
      if (btn) { btn.classList.remove('loading'); if (btn.dataset.label) btn.textContent = btn.dataset.label; }
      if (state) render();
    }
  }

  async function claimAll() {
    if (busy) return;
    busy = true;
    const btn = $('#claimAllBtn');
    btn.disabled = true;
    btn.textContent = '领取中…';
    try {
      const res = await api('/api/claim', { method: 'POST', body: JSON.stringify({ site: 'all' }) });
      const rows = res.results || [];
      const got = rows.reduce((sum, row) => sum + (row.credits || 0), 0);
      toast(got > 0 ? `共领取 ${got} Credits` : '没有可领取的额度', got > 0 ? 'ok' : '');
      await loadState({ silent: true });
    } catch (err) {
      toast(`领取失败：${err.message}`, 'err');
    } finally {
      busy = false;
      btn.disabled = false;
      btn.textContent = '全部领取';
      if (state) render();
    }
  }

  async function toggleAuto(input) {
    const settings = { ...(state?.settings || {}), auto_claim: input.checked };
    try {
      const res = await api('/api/settings', { method: 'POST', body: JSON.stringify(settings) });
      if (state) state.settings = res.settings;
      render();
      toast(res.settings.auto_claim ? '已开启自动领取' : '已关闭自动领取', 'ok');
    } catch (err) {
      input.checked = !input.checked;
      toast(`保存失败：${err.message}`, 'err');
    }
  }

  /* ---------------------------------------------------------- 启动 */

  function bind() {
    $('#refreshBtn').addEventListener('click', (e) => refresh(e.currentTarget));
    document.querySelectorAll('[data-refresh]').forEach((btn) => {
      btn.addEventListener('click', () => refresh(btn));
    });
    document.querySelectorAll('[data-claim]').forEach((btn) => {
      btn.addEventListener('click', () => claim(btn.closest('.card').dataset.site));
    });
    $('#claimAllBtn').addEventListener('click', claimAll);
    $('#autoClaim').addEventListener('change', (e) => toggleAuto(e.target));
    $('#aboutLoad') && $('#aboutLoad').addEventListener('click', loadAbout);
    $('#aboutDownload') && $('#aboutDownload').addEventListener('click', downloadUpdate);
    $('#notifySave') && $('#notifySave').addEventListener('click', saveNotify);
    $('#notifyEnabled') && $('#notifyEnabled').addEventListener('change', saveNotify);
    loadNotify();
    $('#sessionLoad') && $('#sessionLoad').addEventListener('click', loadSessions);
    $('#modelLoad') && $('#modelLoad').addEventListener('click', loadModels);
    $('#accBind') && $('#accBind').addEventListener('click', bindAccount);
    $('#phraseAdd') && $('#phraseAdd').addEventListener('click', addPhrase);
    $('#awakeToggle') && $('#awakeToggle').addEventListener('change', (e) => toggleAwake(e.target));
    document.querySelectorAll('[data-enh]').forEach((cb) => cb.addEventListener('change', () => toggleEnhance(cb)));
    $('#accName') && $('#accName').addEventListener('keydown', (e) => { if (e.key === 'Enter') bindAccount(); });
    $('#phraseInput') && $('#phraseInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') addPhrase(); });
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) loadState({ silent: true });
    });
  }

  bind();
  loadState();
  ticker = setInterval(renderCountdowns, 1000);
  setInterval(() => loadState({ silent: true }), 60000);
})();
