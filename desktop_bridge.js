// Windows and Linux share the authenticated loopback host. Neither the macOS
// web view nor the settings preview needs a session key or its own poller.
(() => {
  'use strict';
  const fragment = new URLSearchParams(location.hash.slice(1));
  if (fragment.has('key')) {
    sessionStorage.setItem('usageHubKey', fragment.get('key'));
    fragment.delete('key');
    history.replaceState(null, '', location.pathname);
  }
  const token = sessionStorage.getItem('usageHubKey');
  const selection = Object.fromEntries(fragment);
  const explorer = location.pathname === '/explorer.html';
  const locale = () => navigator.language.toLowerCase().startsWith('zh') ? 'zh' : 'en';
  const t = (zh, en) => document.documentElement.lang === 'en' ? en : zh;
  document.documentElement.classList.add('desktop');
  let status, channel, timer, current, stopped = false, busy = false;
  let queue = Promise.resolve();

  async function request(path, method = 'GET', body) {
    const response = await fetch(path, {
      method, body, redirect: 'error', headers: { Authorization: 'Bearer ' + token },
    });
    if (!response.ok) throw new Error(await response.text());
    return response;
  }
  function display(payload) {
    current = payload;
    const { preferences, lang } = payload.desktopPreferences || {};
    window.AUH_PREFS = preferences || {};
    window.updateDashboard(payload, null, false, false, 'all', lang || locale());
  }
  async function refresh(force = false) {
    const path = explorer ? '/api/explorer' : '/api/usage';
    const response = await request(path + (force ? '?sync=1' : ''), 'POST');
    display(await response.json());
    status('');
  }
  function error(err) {
    status(err.message || String(err), true);
  }
  // Serialize reads and writes so a slow scan can't overwrite a newer edit.
  function run(task) {
    queue = queue.then(async () => {
      if (stopped) return;
      busy = true;
      try { await task(); } catch (err) { error(err); }
      finally { busy = false; }
    });
    return queue;
  }
  async function save(update) {
    const response = await request('/api/preferences', 'POST', JSON.stringify(update));
    const saved = await response.json();
    channel?.postMessage('refresh');
    if ((saved.preferences.totalFrom || '') !== (current.totalFrom || '')) await refresh();
    else if (update.lang) display({ ...current, desktopPreferences: saved });
    else current.desktopPreferences = saved;
  }
  function exit() {
    stopped = true;
    clearInterval(timer);
    channel?.close();
    sessionStorage.removeItem('usageHubKey');
    document.body.textContent = t('AI Usage Hub 已退出。', 'AI Usage Hub has exited.');
  }

  async function download(report, anchor = '') {
    // Acquire the tab while the click still counts as a user gesture.
    const tab = report && window.open('about:blank', '_blank');
    try {
      const response = await request(report ? '/api/report' : '/api/pricing');
      const url = URL.createObjectURL(await response.blob());
      if (tab) {
        tab.opener = null;
        tab.location.replace(url + anchor);
      } else {
        const link = document.createElement('a');
        link.href = url;
        link.download = report ? 'usage_report.html' : 'pricing.json';
        link.click();
      }
      setTimeout(() => URL.revokeObjectURL(url), 120000);
    } catch (err) {
      if (tab) tab.close();
      error(err);
    }
  }
  function importCsv() {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.csv,text/csv';
    input.onchange = () => {
      const file = input.files[0];
      if (!file) return;
      run(async () => {
        const response = await request('/api/import', 'POST', file);
        const r = await response.json();
        channel?.postMessage('refresh');
        await refresh();
        const skipped = r.other + r.nonToken;
        status(t(`新增 ${r.imported} 条 · 重复 ${r.duplicate} 条 · 跳过 ${skipped} 条`,
                 `Added ${r.imported} · Duplicates ${r.duplicate} · Skipped ${skipped}`));
      });
    };
    input.click();
  }
  function post(action, value) {
    if (!token || stopped) return;
    if (action === 'openReport') return download(true);
    if (action === 'openXaiEvents') return download(true, '#xai-events');
    if (action === 'openPricing') return download(false);
    if (action === 'importXaiCsv') return importCsv();
    if (action === 'setLang') return run(() => save({ lang: value }));
    if (action === 'setPreferences') {
      const preferences = JSON.parse(JSON.stringify(value));
      return run(() => save({ preferences }));
    }
    return run(async () => {
      if (action === 'refresh') return refresh();
      if (action === 'syncOpenRouter') {
        await refresh(true);
        channel?.postMessage('refresh');
      } else if (action === 'openExplorer') {
        await request('/api/open-explorer', 'POST', JSON.stringify(value));
      } else if (action === 'setLaunchAtLogin') {
        try {
          await request('/api/autostart', 'POST', JSON.stringify(Boolean(value)));
          channel?.postMessage('refresh');
        } catch (err) {
          display(current);
          throw err;
        }
        await refresh();
      } else if (action === 'quit') {
        await request('/api/quit', 'POST');
        channel?.postMessage('quit');
        exit();
      }
    });
  }
  function start(showStatus) {
    status = showStatus;
    if (!token) {
      document.body.textContent = '请从应用快捷方式或托盘图标打开 AI Usage Hub。 / Open AI Usage Hub from its shortcut or tray icon.';
      return;
    }
    if (explorer) window.applySelection(selection);
    if ('BroadcastChannel' in window) {
      // Broadcast only invalidation hints. Each window authenticates its own reads.
      channel = new BroadcastChannel('auh-desktop');
      channel.onmessage = event => {
        if (event.data === 'quit') exit();
        if (event.data === 'refresh') run(refresh);
      };
    }
    const poll = () => { if (!busy && !document.hidden) run(refresh); };
    timer = setInterval(poll, 30000);
    document.addEventListener('visibilitychange', poll);
    run(refresh);
  }
  window.AUHDesktop = { start, post };
})();
