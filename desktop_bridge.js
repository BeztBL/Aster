// Windows and Linux share the authenticated loopback host. Neither the macOS
// web view nor the settings preview needs a session key or its own poller.
(() => {
  'use strict';
  const fragment = new URLSearchParams(location.hash.slice(1));
  const launchId = fragment.get('key') && fragment.get('asterWindow');
  fragment.delete('asterWindow');
  if (fragment.has('key')) {
    sessionStorage.setItem('usageHubKey', fragment.get('key'));
    fragment.delete('key');
    history.replaceState(null, '', location.pathname);
  }
  const token = sessionStorage.getItem('usageHubKey');
  window.ASTER_ACCOUNTS = !!token && window.parent === window;
  const selection = Object.fromEntries(fragment);
  const explorer = location.pathname === '/explorer.html';
  // Only a newly launched app window has this one-use, non-secret marker.
  // Edge can reuse an existing process and ignore its --window-size hint.
  if (window.ASTER_ACCOUNTS && !explorer && /^[0-9a-f]{16}$/.test(launchId)) {
    document.addEventListener('DOMContentLoaded', () => {
      const title = document.title;
      const marker = 'Aster [' + launchId + ']';
      document.title = marker;
      setTimeout(() => { if (document.title === marker) document.title = title; }, 2000);
      // Window managers may decline resizing. Do not resize regular tabs,
      // the full dashboard, or a window the user subsequently resizes.
      if (matchMedia('(display-mode: standalone), (display-mode: window-controls-overlay)').matches) {
        const {availWidth, availHeight} = screen;
        if (availWidth > 24 && availHeight > 24) {
          window.resizeTo(Math.min(512, availWidth - 24), Math.min(820, availHeight - 24));
        }
      }
    }, {once:true});
  }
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
  let accountRead = 0, pendingRead, quotaTimer;
  let pickerOpen = false, managerList = false;
  function pollQuota(opened = false) {
    clearTimeout(pendingRead);
    if (stopped || document.hidden || !window.ASTER_ACCOUNTS) return;
    // The server returns the current values immediately. Subsequent list reads
    // only observe the per-profile jobs, without issuing additional CLI calls.
    accounts({action:'pollQuota', scope:pickerOpen || managerList ? 'all' : 'active', opened})
      .catch(() => status(t('账号读取失败','Cannot load accounts'), true));
  }
  function followQuota() {
    clearTimeout(pendingRead);
    if (stopped || document.hidden) return;
    pendingRead = setTimeout(() => {
      if (!document.hidden && !stopped) accounts({action:'list'}).catch(() => {});
    }, 800);
  }
  async function accounts(input) {
    if (!token || stopped || !window.ASTER_ACCOUNTS) throw new Error('invalid_request');
    const serial = ++accountRead;
    if (input.action === 'refresh') followQuota();
    const response = await fetch('/api/accounts', {
      method: 'POST', redirect: 'error', cache: 'no-store', credentials: 'omit',
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
      body: JSON.stringify(input)
    });
    if (!response.ok) throw new Error(await response.text());
    const result = await response.json();
    // Only use the public list for the picker. Review and form data stay
    // in the dialog that requested them, never in storage or a broadcast.
    if (!stopped && (serial === accountRead || !['list','pollQuota'].includes(input.action))) {
      window.updateAccounts?.({accounts: result.accounts, busy: result.busy});
      if (managerList) window.AsterDesktopAccounts.updateList(result);
      if (result.accounts.some(a => a.refreshing)) followQuota();
    }
    if (['capture','save','rename','remove','switch','refresh'].includes(input.action) || result.login === 'complete') {
      channel?.postMessage('refresh');
      if (input.action !== 'refresh') pollQuota();
      run(refresh);
    }
    return result;
  }
  function display(payload) {
    current = payload;
    const { preferences, lang } = payload.desktopPreferences || {};
    window.AUH_PREFS = preferences || {};
    window.updateDashboard(payload, null, false, false, 'all', lang || locale());
    if (payload.releaseUpdate) window.AsterUpdates?.update(payload.releaseUpdate);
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
    clearInterval(quotaTimer);
    clearTimeout(pendingRead);
    channel?.close();
    sessionStorage.removeItem('usageHubKey');
    document.body.textContent = t('Aster 已退出。', 'Aster has exited.');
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
    if (action === 'accountPicker' || action === 'accountManagerList') {
      if (action === 'accountPicker') pickerOpen = value === true;
      else managerList = value === true;
      if (value) pollQuota(true);
      return;
    }
    if (action === 'accountManage') return window.AsterDesktopAccounts.manage();
    if (action === 'accountSwitch') return window.AsterDesktopAccounts.switchTo(value);
    if (action === 'accountRefresh') return window.AsterDesktopAccounts.refresh();
    if (action === 'openReport') return download(true);
    if (action === 'openXaiEvents') return download(true, '#xai-events');
    if (action === 'openPricing') return download(false);
    if (action === 'importXaiCsv') return importCsv();
    if (action === 'releaseUpdate') {
      // A release lookup should never block usage, quota or account actions.
      return request('/api/release-update', 'POST', JSON.stringify(value))
        .then(response => response.json()).then(info => {
          if (current) current.releaseUpdate = info;
          window.AsterUpdates?.update(info);
          channel?.postMessage('refresh');
        }).catch(() => window.AsterUpdates?.failed());
    }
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
      } else if (action === 'setLaunchAtLogin' || action === 'setFloatingWindow') {
        const widget = action === 'setFloatingWindow';
        try {
          const result = await request(widget ? '/api/floating-window' : '/api/autostart', 'POST', JSON.stringify(Boolean(value)));
          current[widget ? 'floatingWindow' : 'launchAtLogin'] = (await result.json()).enabled;
          channel?.postMessage('refresh');
        } catch {
          throw new Error(widget ? t('悬浮窗设置失败，请检查 Python 的 Tcl/Tk 组件。', 'Cannot change the floating window. Check Python Tcl/Tk.') :
            t('无法修改开机自启，请检查启动目录权限。', 'Cannot change startup settings. Check the Startup folder permissions.'));
        } finally {
          display(current);
        }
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
      document.body.textContent = '请从应用快捷方式或托盘图标打开 Aster。 / Open Aster from its shortcut or tray icon.';
      return;
    }
    if (explorer && Object.keys(selection).length) window.applySelection(selection);
    if ('BroadcastChannel' in window) {
      // Broadcast only invalidation hints. Each window authenticates its own reads.
      channel = new BroadcastChannel('auh-desktop');
      channel.onmessage = event => {
        if (event.data === 'quit') exit();
        if (event.data === 'refresh') {
          if (document.hidden) accounts({action:'list'}).catch(() => {});
          else pollQuota();
          run(refresh);
        }
      };
    }
    const pollUsage = () => {
      if (!busy && !document.hidden) run(refresh);
    };
    // A ledger scan may block the usage queue. Refresh quota independently.
    quotaTimer = setInterval(pollQuota, 25000);
    timer = setInterval(pollUsage, 30000);
    document.addEventListener('visibilitychange', () => {
      pollQuota(true);
      pollUsage();
    });
    pollQuota(true);
    run(refresh);
  }
  window.AUHDesktop = { start, post, accounts, privacy: () => current?.privacyMode !== false };
})();
