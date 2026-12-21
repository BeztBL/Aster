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
  function label(a) {
    if (!masked && typeof a.label === 'string' && a.label.trim()) return a.label;
    return (a.kind === 'api' ? 'API' : t('账号','Account')) + ' ' + (accounts.indexOf(a) + 1);
  }
  function resetTime(epoch) {
    if (!Number.isFinite(epoch) || epoch <= 0) return '';
    const date = new Date(epoch * 1000);
    if (!Number.isFinite(+date)) return '';
    if (+date <= Date.now()) return t('待刷新','Refresh due');
    const hhmm = [date.getHours(),date.getMinutes()].map(n => String(n).padStart(2,'0')).join(':');
    const day = date.toDateString() === new Date().toDateString() ? '' : `${date.getMonth()+1}/${date.getDate()} `;
    return t(`${day}${hhmm} 重置`,`Resets ${day}${hhmm}`);
  }
  function quota(period,raw,reset) {
    const n = percent(raw);
    return `<span class="as-quota ${n !== null && n <= 10 ? 'as-low' : ''}">
      <span>${period}<b>${n === null ? '—' : n + '%'}</b></span>
      <i><i style="width:${n ?? 0}%"></i></i>
      ${reset ? `<small>${resetTime(reset)}</small>` : ''}
    </span>`;
  }
  function quotas(a,detail = false) {
    if (a.kind === 'api' && percent(a.five) === null && percent(a.week) === null) return '';
    const five = showFiveHour ? quota('5h',a.five,detail && a.reset5) : '';
    return `<span class="as-quotas${showFiveHour ? '' : ' as-week-only'}">${five}${quota('7d',a.week,detail && a.reset7)}</span>`;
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

  function drawTrigger() {
    const a = accounts.find(item => item.active);
    const name = a ? label(a) : !ready ? t('读取中…','Loading…') : t('选择账号','Choose account');
    const switchLabel = t('切换','Switch');
    trigger.innerHTML = `<span class="as-ident"><span class="as-caption"><i class="${a ? 'as-online' : ''}"></i>Codex${a?.kind === 'api' ? ' · API' : ''}</span>
      <span class="as-name">${esc(name)}</span></span>
      ${a ? quotas(a) : ''}<span class="as-swap">${icon('swap')}<span>${switchLabel}</span></span>`;
    const stats = a ? [['5h',showFiveHour ? percent(a.five) : null],['7d',percent(a.week)]].filter(([,n])=>n !== null)
      .map(([period,n]) => `${period} ${t('剩余','left')} ${n}%`) : [];
    trigger.title = [t('切换 Codex 账号','Switch Codex account'),name,...stats].join(' · ');
    trigger.setAttribute('aria-label',trigger.title);
  }
  function drawDialog() {
    const focus = document.activeElement;
    const focusIndex = focus?.dataset?.choose;
    const oldTop = list.scrollTop;
    find('asTitle').textContent = t('切换 Codex 账号','Switch Codex account');
    find('asHint').textContent = window.AUHDesktop
      ? t('下方显示剩余额度。切换后请重新打开 Codex。','Quotas show remaining usage. Reopen Codex after switching.')
      : t('下方显示剩余额度。切换前会请你确认重启 Codex。','Quotas show remaining usage. You’ll confirm before Codex restarts.');
    find('asManage').innerHTML = icon('manage') + t('管理账号','Manage accounts');
    find('asRefresh').title = t('刷新额度','Refresh quotas');
    find('asClose').title = t('关闭','Close');
    for (const id of ['asRefresh','asClose']) find(id).setAttribute('aria-label',find(id).title);
    find('asStatus').textContent = busy ? t('正在处理…','Working…') :
      t(`共 ${accounts.length} 个账号`,`${accounts.length} ${accounts.length === 1 ? 'account' : 'accounts'}`);
    find('asRefresh').disabled = busy;
    find('asManage').disabled = busy;
    list.innerHTML = accounts.map((a,index) => {
      const name = esc(label(a));
      const plan = !masked && typeof a.plan === 'string' && a.plan.trim() ? esc(a.plan) : type(a);
      const action = a.active ? `<span class="as-current">${icon('check')}${t('当前','Active')}</span>` :
        `<button type="button" data-choose="${index}" aria-label="${t('切换到','Switch to')} ${name}" ${busy ? 'disabled' : ''}>${t('切换','Switch')}</button>`;
      return `<div class="as-item ${a.active ? 'as-active' : ''}">
        <div class="as-label"><span class="as-avatar">${icon(a.kind === 'api' ? 'api' : 'user')}</span>
          <span class="as-name" title="${name}">${name}</span><span class="as-type" title="${type(a)}">${plan}</span>${action}</div>
        ${quotas(a,true)}</div>`;
    }).join('') || `<div class="as-empty">${ready ? t('在「管理账号」中添加账号或 API 配置。','Open Manage accounts to add an account or API profile.') : t('正在读取账号…','Loading accounts…')}</div>`;
    list.scrollTop = oldTop;
    if (focusIndex !== undefined) (list.querySelector(`[data-choose="${focusIndex}"]:enabled`) || find('asClose')).focus({preventScroll:true});
  }
  function redraw() {
    drawTrigger();
    if (dialog.open) drawDialog();
  }
  trigger.onclick = () => {
    drawDialog();
    dialog.showModal();
    list.scrollTop = 0;
    trigger.setAttribute('aria-expanded','true');
  };
  dialog.onclose = () => {
    trigger.setAttribute('aria-expanded','false');
    list.replaceChildren();
    trigger.focus({preventScroll:true});
  };
  dialog.onclick = e => { if (e.target === dialog) dialog.close(); };
  find('asClose').onclick = () => dialog.close();
  find('asRefresh').onclick = () => post('accountRefresh');
  find('asManage').onclick = () => { dialog.close(); post('accountManage'); };
  list.onclick = event => {
    const button = event.target.closest('[data-choose]');
    if (!button || busy) return;
    const target = accounts[Number(button.dataset.choose)];
    if (!target || target.active || !target.id) return;
    dialog.close();
    post('accountSwitch',target.id);
  };
  window.updateAccounts = snapshot => {
    accounts = Array.isArray(snapshot?.accounts) ? snapshot.accounts.filter(a=>a && typeof a.id === 'string') : [];
    ready = true;
    busy = !!snapshot?.busy;
    showFiveHour = snapshot?.showFiveHour !== false;
    redraw();
  };
  window.AsterControls = {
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
