// Aster's native account selector is separate from the historical usage filters.
// Only display metadata reaches this picker. Account operations are handled
// by the native macOS controller or the authenticated desktop host.
(() => {
  'use strict';
  if (window.ASTER_ACCOUNTS !== true || window.parent !== window) return;
  document.title = 'Aster';
  document.documentElement.classList.add('aster');
  let accounts = [], ready = false, busy = false, masked = true, showFiveHour = true;
  const t = (zh,en) => document.documentElement.lang === 'en' ? en : zh;
  const esc = value => String(value ?? '').replace(/[&<>"']/g,c => ({
    '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
  })[c]);
  const symbols = {
    swap:'M4 8h15l-4-4M20 16H5l4 4',
    close:'M6 6l12 12M18 6 6 18',
    refresh:'M20 4v6h-6M4 20v-6h6M4.6 9a8 8 0 0 1 14.9-.4M19.4 15a8 8 0 0 1-14.9.4',
    user:'M4 20a8 7 0 0 1 16 0M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
    api:'m8 7-5 5 5 5m8-10 5 5-5 5M14 4l-4 16',
    check:'m5 12 4 4L19 6',
    manage:'M3 7h4m6 0h8M3 17h8m6 0h4M13 7a3 3 0 1 1-6 0 3 3 0 0 1 6 0M17 17a3 3 0 1 1-6 0 3 3 0 0 1 6 0'
  };
  const icon = key => `<svg class="as-${key === 'api' ? 'provider' : 'symbol'}" aria-hidden="true" viewBox="0 0 24 24"><path d="${symbols[key]}"/></svg>`;
  const post = (action,value = true) => window.AUHDesktop
    ? window.AUHDesktop.post(action,value)
    : window.webkit?.messageHandlers?.bridge?.postMessage({action,value});
  const percent = n => Number.isFinite(n) ? Math.round(Math.max(0,Math.min(100,n))) : null;
  const type = a => a.kind === 'api' ? 'API' : t('订阅','Plan');
  const visiblePlan = a => !masked && a?.kind === 'account' && typeof a.plan === 'string' ? a.plan.trim() : '';
  function label(a) {
    if (!masked && typeof a.label === 'string' && a.label.trim()) return a.label;
    return (a.kind === 'api' ? 'API' : t('账号','Account')) + ' ' + (accounts.indexOf(a) + 1);
  }
  const expired = epoch => Number.isFinite(epoch) && epoch > 0 && epoch * 1000 <= Date.now();
  function timeLabel(epoch, seconds = false) {
    if (!Number.isFinite(epoch) || epoch <= 0) return '';
    const date = new Date(epoch * 1000);
    if (!Number.isFinite(+date)) return '';
    const today = date.toDateString() === new Date().toDateString();
    const parts = [date.getHours(),date.getMinutes()];
    if (seconds && today) parts.push(date.getSeconds());
    const day = today ? '' : `${date.getMonth()+1}/${date.getDate()} `;
    return day + parts.map(n => String(n).padStart(2,'0')).join(':');
  }
  // Each window expires independently. Never infer 0% or 100% at rollover.
  function reading(a) {
    const age = Date.now() / 1000 - a.fetchedAt;
    const stale = a.stale || a.failed || a.needsLogin || (a.fetchedAt && (age < 0 || age >= 65));
    // A rejected login cannot substantiate old percentages, even before reset.
    if (a.needsLogin) return {...a, stale:true, five:null, week:null, reset5:null, reset7:null};
    return {...a, stale, five: expired(a.reset5) ? null : percent(a.five),
      week: expired(a.reset7) ? null : percent(a.week)};
  }
  function freshness(a, detail) {
    if (a.kind === 'api') return t('不支持自动读取额度',
      detail ? 'Automatic quota reporting unavailable' : 'API quota unavailable');
    const when = timeLabel(a.fetchedAt,true);
    let state;
    if (a.needsLogin) state = t('需重新登录','Sign in again');
    else if (a.quotaError === 'cli_missing') state = t('未找到 Codex CLI','Codex CLI missing');
    else if (a.refreshing) state = t('刷新中','Updating');
    else if (a.failed) state = when ? t('刷新失败 · 缓存','Failed · Cached') : t('刷新失败','Failed');
    else if ((showFiveHour && expired(a.reset5)) || expired(a.reset7)) state = t('待刷新','Refresh due');
    else if (!when && a.five === null && a.week === null) state = t('暂无额度数据','No quota data');
    else if (a.stale || !when) state = t('缓存','Cached');
    else state = t('已更新','Updated');
    if (detail && when && (a.needsLogin || a.refreshing || (a.failed && !a.stale)))
      return t(`${state} · 上次更新 ${when}`,`${state} · Last updated ${when}`);
    return when ? `${state} · ${when}` : state;
  }
  function meters(a, detail = false) {
    if (a.kind === 'api') return '';
    const meter = period => `<span class="as-quota">
      <span>${period}<b></b></span><i><i></i></i>${detail ? '<small></small>' : ''}
    </span>`;
    return `<span class="as-quotas${showFiveHour ? '' : ' as-week-only'}">${showFiveHour ? meter('5h') : ''}${meter('7d')}</span>`;
  }
  function updateReading(element, account, detail) {
    const a = reading(account);
    const status = element.querySelector('.as-fresh');
    const text = freshness(a,detail);
    status.textContent = text;
    const resetDue = (showFiveHour && expired(a.reset5)) || expired(a.reset7);
    status.classList.toggle('as-cached',a.kind !== 'api' && !!(a.failed || a.stale || resetDue));
    status.classList.toggle('as-refreshing',!!a.refreshing);
    const stats = [];
    element.querySelectorAll('.as-quota').forEach((meter,index) => {
      const five = showFiveHour && index === 0;
      const amount = five ? a.five : a.week;
      const epoch = five ? a.reset5 : a.reset7;
      meter.classList.toggle('as-low',amount !== null && amount <= 10);
      meter.querySelector('b').textContent = amount === null ? '—' : amount + '%';
      meter.querySelector('i i').style.width = `${amount ?? 0}%`;
      if (detail) {
        const when = timeLabel(epoch);
        meter.querySelector('small').textContent = expired(epoch) ? t('待刷新','Refresh due') :
          when ? t(`${when} 重置`,`Resets ${when}`) : '';
      } else if (amount !== null) {
        stats.push(`${five ? '5h' : '7d'} ${t('剩余','left')} ${amount}%`);
      }
    });
    if (!detail) describeTrigger([...stats,text]);
  }

  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.id = 'asterIdentity';
  trigger.setAttribute('aria-haspopup','dialog');
  trigger.setAttribute('aria-controls','asterPicker');
  trigger.setAttribute('aria-expanded','false');
  const dialog = document.createElement('dialog');
  dialog.id = 'asterPicker';
  dialog.setAttribute('aria-labelledby','asTitle');
  dialog.setAttribute('aria-describedby','asHint');
  dialog.innerHTML = `<div class="as-inner">
    <div class="as-head"><h2 id="asTitle"></h2>
      <button type="button" id="asRefresh">${icon('refresh')}</button>
      <button type="button" id="asClose" autofocus>${icon('close')}</button></div>
    <div id="asHint"></div><div id="asList"></div>
    <div class="as-foot"><button type="button" id="asManage"></button><span id="asStatus" role="status"></span></div>
  </div>`;
  const find = id => dialog.querySelector('#' + id);
  const list = find('asList');

  function describeTrigger(stats) {
    trigger.title = [t('切换 Codex 账号','Switch Codex account'),
      trigger.querySelector('.as-name').textContent, trigger.querySelector('.as-type')?.textContent, ...stats].filter(Boolean).join(' · ');
    trigger.setAttribute('aria-label',trigger.title);
  }
  function drawTrigger() {
    const a = accounts.find(item => item.active);
    const name = a ? label(a) : !ready ? t('读取中…','Loading…') : t('选择账号','Choose account');
    const plan = esc(visiblePlan(a));
    const switchLabel = window.AUHDesktop && ready && !accounts.length ? t('添加','Add') : t('切换','Switch');
    trigger.innerHTML = `<span class="as-ident"><span class="as-caption"><i class="${a ? 'as-online' : ''}"></i>Codex${a?.kind === 'api' ? ' · API' : ''}</span>
      <span class="as-who"><span class="as-name">${esc(name)}</span>${plan ? `<span class="as-type">${plan}</span>` : ''}</span>${a ? '<span class="as-fresh"></span>' : ''}</span>
      ${a ? meters(a) : ''}<span class="as-swap">${icon('swap')}<span>${switchLabel}</span></span>`;
    if (!a) describeTrigger([]);
  }
  function drawDialog() {
    const focus = document.activeElement;
    const focusId = focus?.profileId;
    const oldTop = list.scrollTop;
    find('asTitle').textContent = t('切换 Codex 账号','Switch Codex account');
    find('asHint').textContent = window.AUHDesktop
      ? t('切换前会请你确认。仅订阅账号支持额度查询。','Review before switching. Quotas are available for subscriptions only.')
      : t('下方显示剩余额度。切换前会请你确认重启 Codex。','Quotas show remaining usage. You’ll confirm before Codex restarts.');
    const empty = !!window.AUHDesktop && ready && !accounts.length;
    find('asHint').hidden = empty;
    find('asManage').innerHTML = icon('manage') + (empty ? t('添加账号','Add account') : t('管理账号','Manage accounts'));
    find('asRefresh').title = t('刷新额度','Refresh quotas');
    find('asClose').title = t('关闭','Close');
    for (const id of ['asRefresh','asClose']) find(id).setAttribute('aria-label',find(id).title);
    find('asStatus').textContent = busy ? t('正在处理…','Working…') :
      t(`共 ${accounts.length} 个账号`,`${accounts.length} ${accounts.length === 1 ? 'account' : 'accounts'}`);
    find('asRefresh').disabled = busy || !accounts.some(a => a.kind !== 'api');
    find('asManage').disabled = busy;
    list.innerHTML = accounts.map((a,index) => {
      const name = esc(label(a));
      const plan = esc(visiblePlan(a) || type(a));
      const action = a.needsLogin
        ? '<button type="button" data-choose="' + index + '" ' + (busy ? 'disabled' : '') + '>' + t('管理','Manage') + '</button>'
        : a.active ? `<span class="as-current">${icon('check')}${t('当前','Active')}</span>` :
        `<button type="button" data-choose="${index}" aria-label="${t('切换到','Switch to')} ${name}" ${busy ? 'disabled' : ''}>${t('切换','Switch')}</button>`;
      return `<div class="as-item ${a.kind === 'api' ? 'as-api' : 'as-subscription'} ${a.active ? 'as-active' : ''}">
        <div class="as-label"><span class="as-avatar">${icon(a.kind === 'api' ? 'api' : 'user')}</span>
          <span class="as-name" title="${name}">${name}</span><span class="as-type" title="${plan}">${plan}</span>${action}</div>
        ${meters(a,true)}<div class="as-fresh"></div></div>`;
    }).join('') || `<div class="as-empty">${ready ? t('在「管理账号」中添加账号或 API 配置。','Open Manage accounts to add an account or API profile.') : t('正在读取账号…','Loading accounts…')}</div>`;
    if (empty) {
      list.innerHTML = `<div class="as-empty">${icon('user')}<strong>${t('还没有保存的账号','No saved accounts yet')}</strong>
        <span>${t('保存当前订阅登录，或输入服务地址和 API Key。已有的 API 密钥不会自动导入。',
          'Save a subscription login or enter a URL and API key. Existing API keys are not imported automatically.')}</span></div>`;
    }
    list.querySelectorAll('[data-choose]').forEach(button => {
      button.profileId = accounts[Number(button.dataset.choose)].id;
    });
    list.scrollTop = oldTop;
    if (focusId) {
      const next = Array.from(list.querySelectorAll('[data-choose]:enabled')).find(button => button.profileId === focusId);
      (next || find('asClose')).focus({preventScroll:true});
    }
  }

  let previousLayout, expiryTimer;
  function updateReadings() {
    const now = Date.now();
    const active = accounts.find(a => a.active);
    if (active) updateReading(trigger,active,false);
    if (dialog.open) list.querySelectorAll('.as-item').forEach((row,index) => updateReading(row,accounts[index],true));
    // Hide an expired percentage even when the next request is slow or offline.
    clearTimeout(expiryTimer);
    let next = Infinity;
    for (const a of accounts) {
      if (a.kind === 'api') continue;
      for (const epoch of [a.reset5,a.reset7,a.fetchedAt ? a.fetchedAt + 65 : null]) {
        if (Number.isFinite(epoch) && epoch * 1000 > now) next = Math.min(next,epoch * 1000);
      }
    }
    if (Number.isFinite(next)) expiryTimer = setTimeout(() => {
      updateReadings();
      window.AsterDesktopAccounts?.updateQuotas(accounts);
      window.refreshAsterQuota?.();
    }, Math.min(next - now + 1, 2147483647));
  }
  function redraw() {
    // Keep buttons, focus and scroll position intact as individual accounts arrive.
    const layout = JSON.stringify([document.documentElement.lang,ready,busy,masked,showFiveHour,
      accounts.map(a => [a.id,a.kind,a.active,!!a.needsLogin,label(a),masked ? '' : a.plan])]);
    if (previousLayout !== layout) {
      previousLayout = layout;
      drawTrigger();
      if (dialog.open) drawDialog();
    }
    updateReadings();
  }
  trigger.onclick = () => {
    drawDialog();
    dialog.showModal();
    updateReadings();
    list.scrollTop = 0;
    trigger.setAttribute('aria-expanded','true');
    post('accountPicker',true);
  };
  function closePicker() {
    if (dialog.open) dialog.close();
    if (trigger.getAttribute('aria-expanded') !== 'true') return;
    trigger.setAttribute('aria-expanded','false');
    list.replaceChildren();
    trigger.focus({preventScroll:true});
    post('accountPicker',false);
  }
  dialog.onclose = () => { if (!dialog.open) closePicker(); };
  dialog.onclick = e => { if (e.target === dialog) closePicker(); };
  find('asClose').onclick = closePicker;
  find('asRefresh').onclick = () => post('accountRefresh');
  find('asManage').onclick = () => {
    closePicker();
    if (window.AsterDesktopAccounts && ready && !accounts.length) window.AsterDesktopAccounts.add();
    else post('accountManage');
  };
  list.onclick = event => {
    const button = event.target.closest('[data-choose]');
    if (!button || busy) return;
    const target = accounts.find(a => a.id === button.profileId);
    if (!target || !target.id) return;
    if (target.needsLogin) {
      closePicker();
      post('accountManage');
      return;
    }
    if (target.active) return;
    closePicker();
    post('accountSwitch',target.id);
  };
  window.updateAccounts = snapshot => {
    accounts = Array.isArray(snapshot?.accounts) ? snapshot.accounts.filter(a=>a && typeof a.id === 'string') : [];
    ready = true;
    busy = !!snapshot?.busy;
    showFiveHour = snapshot?.showFiveHour !== false;
    redraw();
    window.refreshAsterQuota?.();
  };
  window.AsterControls = {
    isActive(account) {
      if (!ready) return !!account.isActive;
      const selected = accounts.find(a => a.active);
      if (!selected || selected.kind !== account.kind) return false;
      // Only uniquely identified subscriptions have a live ledger key.
      return selected.usageKey ? selected.usageKey === account.key : !!account.isActive;
    },
    quotaFor(key) {
      if (!key || typeof key !== 'string') return undefined;
      const matches = accounts.filter(a => a.usageKey === key && a.kind !== 'api');
      return matches.length === 1 ? reading(matches[0]) : undefined;
    },
    attach(anchor) {
      if (anchor && anchor.nextElementSibling !== trigger) anchor.after(trigger);
      if (!dialog.isConnected) document.body.append(dialog);
    },
    update(privacyMode) {
      masked = privacyMode !== false;
      redraw();
    }
  };
})();
