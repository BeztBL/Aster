// Windows & Linux use an authenticated, same-origin desktop bridge. Only a
// submission holds a new key. Stored keys are never returned to this view.
(() => {
  'use strict';
  if (window.parent !== window) return;

  const t = (zh, en) => document.documentElement.lang === 'en' ? en : zh;
  const request = data => window.AUHDesktop.accounts(data);
  const paths = {
    close: 'M6 6l12 12M18 6 6 18',
    back: 'M15 5l-7 7 7 7',
    add: 'M5 12h14M12 5v14',
    login: 'M18 12h3M3 12h15M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18M12 3c-5 3-5 15 0 18 5-3 5-15 0-18',
    user: 'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 20a8 6 0 0 1 16 0',
    api: 'M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16',
    edit: 'M4 16l12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1 1-5ZM14 6l4 4',
    remove: 'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7',
    restore: 'M4 5v5h5M4 10a8 8 0 1 1 1 7M12 8v5l3 1.5',
    check: 'M4 12l5 5L20 6',
    switch: 'M4 8h15l-4-4M20 16H5l4 4',
    lock: 'M5 10h14v11H5ZM8 10V7a4 4 0 0 1 8 0v3M12 15v2'
  };
  function node(tag, cls, ...children) {
    const el = document.createElement(tag);
    if (cls) el.className = 'am-' + cls;
    el.append(...children);
    return el;
  }
  function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 24 24');
    svg.setAttribute('aria-hidden','true');
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', paths[name]);
    svg.append(path);
    return svg;
  }
  function button(action, caption, click, cls, symbol, id) {
    const el = node('button', cls);
    el.type = 'button';
    el.dataset.amAction = action;
    if (id) el.dataset.amId = id;
    if (symbol) el.append(icon(symbol));
    if (cls === 'icon') {
      el.title = caption;
      el.setAttribute('aria-label', caption);
    } else el.append(caption);
    el.onclick = click;
    return el;
  }
  function errorText(error) {
    const messages = {
      invalid_url: ['请填写 HTTPS 服务地址。本机回环地址可用 HTTP。', 'Enter an HTTPS base URL. HTTP is allowed for loopback only.'],
      invalid_key: ['请检查 API 密钥。', 'Check your API key.'],
      invalid_model: ['请检查模型名称。', 'Check the model ID.'],
      invalid_name: ['请用简短的名称，避免包含密钥、邮箱或网址。', 'Use a short name without keys, emails or URLs.'],
      key_required: ['请为这个服务地址重新输入密钥。', 'Enter the key again for this address.'],
      no_login: ['没有找到可保存的文件登录。请使用浏览器登录。', 'No file-based Codex login found. Sign in with a browser.'],
      unsupported: ['不支持此配置，请检查 Codex 登录方式。', 'This configuration is unsupported. Check the Codex sign-in method.'],
      active: ['请先切换到其他账号。', 'Switch to another account first.'],
      missing: ['该账号已移除，请重新打开账号列表。', 'This account was removed. Reopen the account list.'],
      conflict: ['Codex 配置已变化。请先检查本地修改，再重试。', 'Codex settings changed. Review your local edits before trying again.'],
      confirmation: ['确认已失效，请返回并重新核对。', 'Confirmation expired. Go back and review the account again.'],
      desktop_unavailable: ['无法定位 Codex 桌面端，配置未更改。请检查开始菜单中的 ChatGPT 应用。', 'Cannot locate Codex desktop. Check the ChatGPT app in Start. Settings are unchanged.'],
      desktop_busy: ['Codex 桌面端未能退出，配置未更改。请保存工作，完全退出桌面端后重试。', 'Codex desktop could not quit. Settings are unchanged. Save your work, quit the app and try again.'],
      desktop_recovery: ['配置未能应用，也未能确认桌面端已重新打开。请检查配置后手动打开 ChatGPT。', 'Could not apply settings or confirm that Codex reopened. Check settings and start ChatGPT manually.'],
      storage: ['请检查账号目录和 Codex 配置的读写权限。', 'Check access to the accounts folder and Codex settings.'],
      python_required: ['此配置需要 Python 3.11 或更高版本。', 'This configuration needs Python 3.11 or later.'],
      cli_missing: ['请安装 Codex CLI，并确保可从 PATH 启动。', 'Install the Codex CLI and make sure it is on PATH.'],
      login_required: ['登录已失效，请重新登录此账号后再切换。','Sign in to this account again before switching.'],
      login_failed: ['未完成登录，请重试。', 'Sign-in did not complete. Try again.'],
      quota_unavailable: ['暂无可更新的订阅额度。请检查登录状态。', 'No quota update available. Check your subscription sign-in.'],
      busy: ['有其他操作正在进行，请稍后重试。', 'Another operation is in progress. Try again shortly.']
    };
    const entry = messages[error?.message];
    return Array.isArray(entry) ? t(...entry) : t('操作失败，请重试。', 'Could not complete this action. Try again.');
  }

  const dialog = node('dialog');
  dialog.id = 'asterManager';
  dialog.setAttribute('aria-labelledby','amTitle');
  const header = node('div','head');
  const body = node('div','body');
  const status = node('div','status');
  status.setAttribute('role','status');
  const footer = node('div','foot');
  dialog.append(header,body,status,footer);
  let pending = false, loginTimer, signingIn = false, revision = 0;
  const notice = (message = '', error = false) => {
    status.textContent = message;
    status.classList.toggle('am-error',error);
  };
  function clearKey() {
    const input = dialog.querySelector('input[name="key"]');
    if (input) input.value = '';
  }
  function stopLogin() {
    clearTimeout(loginTimer);
    if (signingIn) request({action:'cancelLogin'}).catch(() => {});
    signingIn = false;
  }
  const quotaLabels = new Map();
  let listLayout;
  function hideQuotas() {
    if (quotaLabels.size) window.AUHDesktop.post?.('accountManagerList',false);
    quotaLabels.clear();
    listLayout = undefined;
  }
  function layout(state) {
    return JSON.stringify([state.canRestore, state.accounts.map(a => [a.id,a.kind,a.label,a.plan,a.active,a.canRemove,!!a.needsLogin,!!a.needsActivation])]);
  }
  function updateList(state) {
    if (pending || !listLayout) return;
    // Preserve the current controls on quota-only reads. A sign-out or a
    // switch in a second window also changes which actions are available.
    if (layout(state) === listLayout) return updateQuotas(state.accounts);
    const top = body.scrollTop;
    const focus = document.activeElement?.dataset;
    showAccounts(state, undefined, true);
    body.scrollTop = top;
    if (focus?.amAction) {
      const same = Array.from(dialog.querySelectorAll('button')).find(el =>
        el.dataset.amAction === focus.amAction && el.dataset.amId === focus.amId);
      (same || header.querySelector('h2')).focus({preventScroll:true});
    }
  }
  function updateQuotas(accounts) {
    for (const a of accounts) {
      const line = quotaLabels.get(a.id);
      if (!line) continue;
      const now = Date.now()/1000;
      const meter = (period, value, reset) => {
        const amount = !a.needsLogin && Number.isFinite(value) && value >= 0 && value <= 100 && (!reset || reset > now)
          ? Math.round(value) : null;
        const bar = node('span','meter',period + ' ',node('b',null,amount === null ? '—' : amount + '%'));
        bar.style.setProperty('--left', (amount ?? 0) + '%');
        if (amount !== null && amount <= 10) bar.classList.add('am-low');
        if (!a.needsLogin && reset > now) bar.title = t('重置时间 ', 'Resets ') + new Date(reset * 1000).toLocaleString();
        return bar;
      };
      const time = a.fetchedAt ? new Date(a.fetchedAt * 1000).toLocaleTimeString([], {
        hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false
      }) : '';
      const due = [a.reset5, a.reset7].some(epoch => epoch > 0 && epoch <= now);
      const state = a.needsLogin ? t('需重新登录','Sign in again') :
        a.quotaError === 'cli_missing' ? t('未找到 Codex CLI','CLI missing') :
        a.refreshing ? t('刷新中','Updating') :
        a.failed ? (time ? t('刷新失败 · 缓存','Failed · Cached') : t('刷新失败','Refresh failed')) : due ? t('待刷新','Refresh due') :
        (a.stale || now-a.fetchedAt >= 65) && time ? t('缓存','Cached') : time ? t('已更新','Updated') : t('暂无数据','No data');
      const freshness = node('span','freshness',' ' + state, time ? ' ' + time : '');
      if (time) freshness.title = t('上次更新 ','Last updated ') + new Date(a.fetchedAt * 1000).toLocaleString();
      line.replaceChildren(meter('5h',a.five,a.reset5),node('span','separator',' · '),
        meter('7d',a.week,a.reset7),freshness);
      line.classList.toggle('am-stale', !a.refreshing && Boolean(due || a.stale || a.failed || a.needsLogin || now-a.fetchedAt >= 65));
    }
  }
  function close() {
    if (pending) return;
    revision++;
    hideQuotas();
    stopLogin();
    clearKey();
    dialog.close();
    // Drop private form and review data as soon as the modal is dismissed.
    for (const region of [header, body, footer, status]) region.replaceChildren();
  }
  dialog.oncancel = event => { event.preventDefault(); close(); };
  dialog.onclick = event => { if (event.target === dialog) close(); };
  dialog.onkeydown = event => event.stopPropagation();
  function screen(title, back) {
    revision++;
    hideQuotas();
    clearKey();
    const heading = node('h2',null,title);
    heading.id = 'amTitle';
    heading.tabIndex = -1;
    header.replaceChildren();
    if (back) header.append(button('back',t('返回','Back'),back,'icon','back'));
    header.append(heading,button('close',t('关闭','Close'),close,'icon','close'));
    body.replaceChildren();
    footer.replaceChildren();
    notice();
    if (!dialog.isConnected) document.body.append(dialog);
    if (!dialog.open) dialog.showModal();
    body.scrollTop = 0;
    heading.focus({preventScroll:true});
  }
  // Serialize mutations and keep their confirmation controls disabled in flight.
  async function perform(data, success, failure) {
    if (pending) return;
    pending = true;
    const controls = dialog.querySelectorAll('button:enabled, input:enabled');
    controls.forEach(el => { el.disabled = true; });
    dialog.setAttribute('aria-busy','true');
    notice(['switch','remove'].includes(data.action) && dialog.querySelector('[data-restart]')
      ? t('正在应用配置并重启桌面端…','Applying settings and restarting Codex desktop…')
      : t('正在处理…','Working…'));
    try {
      const state = await request(data);
      notice();
      success(state);
    } catch (err) {
      if (failure) failure();
      notice(errorText(err),true);
    } finally {
      controls.forEach(el => { el.disabled = false; });
      dialog.removeAttribute('aria-busy');
      pending = false;
    }
  }
  function profile(kind, title, sub) {
    const badge = node('span','badge',icon(kind));
    badge.dataset.kind = kind;
    const label = node('strong',null,title);
    label.title = title;
    const text = node('div','label',label);
    if (sub) text.append(node('span',null,sub));
    return node('div','profile',badge,text);
  }
  function manage() {
    screen(t('管理账号','Manage accounts'));
    perform({action:'list'}, showAccounts);
  }
  function showAccounts(state, message, updating = false) {
    if (updating) {
      body.replaceChildren();
      footer.replaceChildren();
      quotaLabels.clear();
    } else screen(t('管理账号','Manage accounts'));
    listLayout = layout(state);
    const hidden = window.AUHDesktop.privacy();
    state.accounts.forEach((account,i) => {
      const {id,active} = account;
      const api = account.kind === 'api';
      const name = !hidden && account.label ? account.label : (api ? 'API' : t('账号','Account')) + ' ' + (i+1);
      const type = account.needsActivation ? t('登录已更新，切换后生效','Switch to use the new sign-in') :
        api ? t('自定义 API','Custom API') : (!hidden && account.plan || t('订阅账号','Subscription'));
      const item = profile(api ? 'api' : 'user', name, type);
      item.classList.add('am-account');
      const actions = node('div','actions');
      if (!api) actions.append(button('rename',t('重命名','Rename') + ' ' + name,() =>
        rename(id,hidden ? '' : account.label), 'icon','edit',id));
      if (api && !active) actions.append(button('edit',t('编辑','Edit') + ' ' + name,() =>
        perform({action:'details',id}, state => apiForm(state.details)), 'icon','edit',id));
      if (account.canRemove !== false) {
        const caption = api ? t('移除 API 配置','Remove API profile') : t('移除账号','Remove account');
        actions.append(button('remove',caption + ' ' + name,() => remove(account,name),'icon','remove',id));
      }
      if (!api && account.needsLogin) {
        actions.append(button('relogin',t('重新登录','Sign in again'),() => login(id),'secondary',null,id));
      } else if (active) {
        item.classList.add('am-active');
        actions.append(node('span','current',icon('check'),t('当前','Active')));
      } else {
        actions.append(button('switch',t('切换','Switch'),() => switchTo(id), 'secondary',null,id));
      }
      if (!api) {
        const line = node('div','quota');
        item.classList.add('am-with-quota');
        item.append(line);
        quotaLabels.set(id, line);
      }
      item.append(actions);
      body.append(item);
    });
    if (quotaLabels.size) {
      updateQuotas(state.accounts);
      if (!updating) window.AUHDesktop.post?.('accountManagerList',true);
    } else if (updating) window.AUHDesktop.post?.('accountManagerList',false);
    if (!state.accounts.length) body.append(node('div','empty',icon('user'),
      node('strong',null,t('还未添加账号','No accounts yet')),
      t('添加 Codex 订阅账号或自定义 API。','Add a Codex subscription or custom API.')));
    if (state.canRestore) footer.append(button('restore',t('恢复原配置','Restore settings'),
      () => switchTo('restore'),null,'restore'));
    footer.append(button('add',t('添加账号','Add account'),add,'primary','add'));
    if (message) notice(message);
  }
  function add() {
    screen(t('添加账号','Add account'),manage);
    function option(action,kind,title,sub,label,click) {
      const row = profile(kind,title,sub);
      row.append(button(action,label,click,action === 'login' ? 'primary' : 'secondary'));
      body.append(row);
    }
    option('login','login',t('使用浏览器登录','Browser sign-in'),
      t('通过 Codex CLI 登录新账号。','Sign in with the Codex CLI.'),t('登录','Sign in'),() => login());
    option('capture','user',t('保存当前登录','Save current login'),
      t('读取本机的 Codex 文件登录。','Use the local Codex login file.'),t('保存','Save'),
      () => perform({action:'capture'},state => showAccounts(state,t('登录已保存。','Login saved.'))));
    option('api','api',t('自定义 API','Custom API'),
      t('输入服务地址和 API 密钥。','Enter a base URL and API key.'),t('配置','Set up'),() => apiForm());
  }
  function login(repairID) {
    const success = state => {
      const repaired = repairID && state.accounts.find(a => a.id === repairID);
      const message = !repairID ? t('已登录。','Signed in.') :
        !repaired || repaired.needsLogin ? t('该账号仍需授权，请使用原账号登录。','Sign in with the original account to renew it.') :
        repaired.active ? t('登录已更新。','Sign-in renewed.') :
        t('登录已更新。选择“切换”即可启用。','Sign-in renewed. Select Switch to activate it.');
      showAccounts(state,message);
    };
    perform(repairID ? {action:'login',id:repairID} : {action:'login'},state => {
      if (state.login === 'complete') return success(state);
      if (state.login !== 'pending') throw new Error('login_failed');
      signingIn = true;
      const cancel = () => { stopLogin(); repairID ? manage() : add(); };
      screen(t('等待登录','Waiting for sign-in'),cancel);
      body.append(profile('login',t('在浏览器中继续','Continue in your browser'),
        repairID ? t('请用原账号重新登录，登录后可选择切换。','Sign in with the original account. You can then select Switch.') :
          t('登录完成后，新账号会出现在这里。','The new account will appear here when sign-in finishes.')));
      footer.append(button('cancel-login',t('取消登录','Cancel sign-in'),cancel,'secondary'));
      const current = revision;
      async function poll() {
        try {
          const snapshot = await request({action:'loginStatus'});
          if (current !== revision) return;
          if (snapshot.login === 'pending') {
            loginTimer = setTimeout(poll,2000);
            return;
          }
          signingIn = false;
          if (snapshot.login !== 'complete') throw new Error('login_failed');
          success(snapshot);
        } catch (err) {
          if (current !== revision) return;
          cancel();
          notice(errorText(err),true);
        }
      }
      loginTimer = setTimeout(poll,2000);
    });
  }
  function rename(id,label) {
    screen(t('重命名订阅账号','Rename subscription'),manage);
    const form = node('form','form');
    form.id = 'amRenameForm';
    form.method = 'dialog';
    form.autocomplete = 'off';
    const input = node('input');
    input.name = 'name';
    input.maxLength = 26;
    input.required = true;
    input.value = label || '';
    input.placeholder = t('输入新名称','New name');
    form.append(node('label',null,t('账号名称','Account name'),input));
    form.onsubmit = event => {
      event.preventDefault();
      const name = input.value.trim();
      if (!name) {
        notice(t('请输入账号名称。','Enter an account name.'),true);
        input.focus();
        return;
      }
      perform({action:'rename',id,name},state => showAccounts(state,t('已更新账号名称。','Account renamed.')));
    };
    body.append(form,node('p','hint',t('最多 26 个字符，仅更改本机显示的名称。',
      'Up to 26 characters. Only the local display name changes.')));
    const save = button('confirm-rename',t('保存名称','Save name'),null,'primary','check');
    save.type = 'submit';
    save.setAttribute('form',form.id);
    footer.append(button('cancel',t('取消','Cancel'),manage),save);
    input.focus({preventScroll:true});
    input.select();
  }
  function apiForm(details) {
    const back = details ? manage : add;
    screen(details ? t('编辑 API','Edit API') : t('添加 API','Add API'),back);
    const form = node('form','form');
    form.id = 'amAPIForm';
    form.method = 'dialog';
    form.autocomplete = 'off';
    function field(name,label,placeholder,required = false) {
      const input = node('input');
      input.name = name;
      input.placeholder = placeholder;
      input.type = name === 'key' ? 'password' : name === 'baseURL' ? 'url' : 'text';
      input.autocomplete = name === 'key' ? 'new-password' : 'off';
      input.spellcheck = false;
      input.autocapitalize = 'off';
      input.required = required;
      if (name !== 'key' && details) input.value = details[name] || '';
      if (name === 'name') input.maxLength = 26;
      const title = node('span',null,label);
      if (!required && name !== 'key') title.append(node('small',null,t('选填','Optional')));
      const row = node('label',null,title,input);
      form.append(row);
      return input;
    }
    const address = field('baseURL',t('服务地址 · Base URL','Base URL'),'https://api.example.com/v1',true);
    const key = field('key',t('密钥 · API Key','API key'),details ? t('留空保留原密钥','Leave blank to keep the current key') :
      t('输入 API 密钥','Enter an API key'),!details);
    const name = field('name',t('名称','Name'),t('为配置命名','Profile name'));
    const model = field('model',t('模型','Model'),t('沿用 Codex 配置','Use Codex settings'));
    const save = button('save',t('保存配置','Save profile'),null,'primary','check');
    save.type = 'submit';
    save.setAttribute('form',form.id);
    if (details) address.oninput = () => {
      // Never carry a key typed for a previous destination into an edited URL.
      key.value = '';
      key.required = address.value.trim() !== details.baseURL;
      key.placeholder = key.required ? t('地址已变更，请重新输入密钥','Enter a key for the new address') :
        t('留空保留原密钥','Leave blank to keep the current key');
    };
    form.onsubmit = event => {
      event.preventDefault();
      const data = {action:'save',baseURL:address.value.trim(),key:key.value.trim(),
        name:name.value.trim(),model:model.value.trim()};
      if (details) data.id = details.id;
      clearKey();
      perform(data,state => showAccounts(state,t('已保存，切换后生效。','Saved. Switch to use this profile.')));
    };
    body.append(node('p','hint',t('服务需兼容 Responses API。仅本机回环地址可用 HTTP。',
      'Use a Responses API endpoint over HTTPS, or HTTP on loopback.')),form,
      node('div','note',icon('lock'),t('密钥保存在本机。更改地址时需要重新输入。','Keys stay on this device until used. Re-enter the key when changing the address.')));
    footer.append(button('cancel',t('取消','Cancel'),back),save);
    address.focus({preventScroll:true});
  }
  function restartNote(restart) {
    const warning = restart
        ? t('确认后将自动重启 Codex 桌面端（ChatGPT）。正在运行的任务可能中断，请先保存工作。',
            'Codex desktop (ChatGPT) will restart. Running tasks may be interrupted. Save your work first.')
        : t('请先结束任务并退出 Codex。确认后请手动重新打开 Codex。',
            'Finish your tasks and quit Codex first. Reopen Codex manually after confirming.');
    body.append(node('div','note',icon('switch'),warning));
  }
  function remove(account,name) {
    const {id,kind} = account;
    const api = kind === 'api';
    screen(api ? t('移除 API 配置？','Remove API profile?') : t('移除账号？','Remove account?'),manage);
    perform({action:'reviewRemove',id},({review}) => {
      if (!review || review.id !== id || review.kind !== kind || !review.confirmation ||
          typeof review.active !== 'boolean' || review.label !== account.label) throw new Error('confirmation');
      const restore = api && review.active;
      const restart = restore && review.restartDesktop === true;
      const detail = api ? t('自定义 API','Custom API') : t('订阅账号','Subscription');
      body.append(profile(api ? 'api' : 'user', name, detail));
      const description = api
        ? t('移除 Aster 在本机保存的配置和密钥。此操作不会在服务商处吊销密钥。',
            'Remove the profile and saved key from Aster on this device. This does not revoke the key with your provider.')
        : t('仅移除 Aster 在本机保存的账号和登录凭据。Codex 的当前登录、订阅和历史用量不受影响。',
            'Remove the saved account and credentials from Aster on this device. Your current Codex sign-in, subscription and usage history are unchanged.');
      body.append(node('p','hint',description));
      if (restore) {
        body.append(node('p','hint',t('此 API 正在使用。移除时会恢复切换前的 Codex 配置。',
          'This API is in use. Removing it will restore the previous Codex settings.')));
        restartNote(restart);
      }
      const caption = restore ? t('恢复并移除','Restore and remove') : t('确认移除','Remove');
      const confirm = button('confirm-remove',caption,() =>
        perform({action:'remove',id,confirmation:review.confirmation},state => {
          showAccounts(state, restore ? t('已恢复原配置并移除 API。','Settings restored and API profile removed.')
                                     : t('已从 Aster 移除。','Removed from Aster.'));
          if (restart && !['started','restarted'].includes(state.desktopStatus)) {
            notice(t('已移除并恢复配置。若 Codex 桌面端未打开，请手动启动。',
              'Removed and restored. Open Codex desktop manually if it did not restart.'),true);
          }
        },() => footer.replaceChildren(button('done',t('返回列表','Back to accounts'),manage,'secondary'))),
      'danger','remove');
      if (restart) confirm.dataset.restart = 'true';
      footer.append(button('cancel',t('取消','Cancel'),manage),confirm);
    });
  }
  function switchTo(id) {
    const restore = id === 'restore';
    screen(restore ? t('恢复原配置','Restore original settings') : t('切换 Codex 账号','Switch Codex account'),manage);
    perform({action:'review',id},({review,accounts}) => {
      if (!review || review.id !== id || !review.confirmation) throw new Error('confirmation');
      const plan = !window.AUHDesktop.privacy() && accounts?.find(a => a.id === id)?.plan;
      const api = review.kind === 'api';
      body.append(profile(restore ? 'restore' : api ? 'api' : 'user',
        restore ? t('原有 Codex 配置','Original Codex settings') : review.label,
        restore ? '' : api ? t('自定义 API','Custom API') : plan || t('订阅账号','Subscription')));
      if (api) {
        if (!review.baseURL) throw new Error('invalid_url');
        const destination = node('div','destination',node('span',null,t('服务地址','Base URL')),node('bdi','value',review.baseURL));
        if (review.model) destination.append(node('span',null,t('模型','Model')),node('bdi','value',review.model));
        body.append(destination,node('p','hint',t('使用此配置时，Codex 会将密钥和请求内容发往上方地址。',
          'Codex will send your key and requests to this address when you use the profile.')));
      }
      const restart = review.restartDesktop === true;
      restartNote(restart);
      const caption = restart
        ? (restore ? t('恢复并重启','Restore and restart') : t('切换并重启','Switch and restart'))
        : (restore ? t('确认恢复','Restore') : t('确认切换','Switch account'));
      const confirm = button('confirm-switch',caption,() =>
        perform({action:'switch',id,confirmation:review.confirmation},state => {
          screen(restore ? t('已恢复原配置','Settings restored') : t('已切换账号','Account switched'));
          if (restart && state.desktopStatus !== 'started' && state.desktopStatus !== 'restarted') {
            notice(t('配置已生效，但未能确认桌面端已启动。如果没有自动打开，请从开始菜单打开 ChatGPT。',
              'Settings saved. If Codex desktop did not open, start ChatGPT from the Start menu.'),true);
          } else {
            const message = !restart ? t('重新打开 Codex 即可使用。','Reopen Codex to use the new settings.')
              : state.desktopStatus === 'started' ? t('已自动打开 Codex 桌面端。','Codex desktop opened.')
              : t('已自动重启 Codex 桌面端。','Codex desktop restarted.');
            body.append(node('div','success',icon('check'),message));
          }
          body.append(node('p','hint',t('若旧会话仍提示 401，请新建对话。旧会话可能仍使用之前的服务。',
            'If an older chat returns 401, start a new chat. The old one may still use the previous provider.')));
          footer.append(button('done',t('完成','Done'),close,'primary'));
        },() => footer.replaceChildren(button('done',t('返回列表','Back to accounts'),manage,'secondary'))),
      'primary','switch');
      if (restart) confirm.dataset.restart = 'true';
      footer.append(button('cancel',t('取消','Cancel'),close),confirm);
    });
  }
  async function refresh() {
    const picker = document.querySelector('#asterPicker[open]');
    if (!picker || picker.dataset.refreshing) return;
    // A dashboard redraw replaces the standard picker hint after a refresh.
    // Keep this result in its own live region until the picker closes.
    let result = picker.querySelector('.am-refresh');
    if (!result) {
      result = node('div','refresh');
      result.setAttribute('role','status');
      picker.querySelector('#asHint').after(result);
      picker.addEventListener('close',() => result.remove(),{once:true});
    }
    picker.dataset.refreshing = 'true';
    result.textContent = t('正在刷新订阅额度…','Refreshing subscription quotas…');
    try {
      const state = await request({action:'refresh'});
      if (!state.accounts.some(a => a.kind === 'account')) {
        result.textContent = t('暂无需要刷新的订阅账号。','No subscriptions to refresh.');
      } else if (state.accounts.some(a => a.needsLogin)) {
        result.textContent = t('有账号需要重新登录，请打开「管理账号」。','Open Manage accounts to renew expired sign-ins.');
      } else if (state.refreshFailed > 0) {
        const n = state.refreshFailed;
        result.textContent = t(`部分额度已更新，${n} 个账号刷新失败。`,
          `Partial update. ${n} ${n === 1 ? 'account' : 'accounts'} could not refresh.`);
      } else {
        result.textContent = t('已刷新订阅额度。','Subscription quotas refreshed.');
      }
    } catch (err) {
      result.textContent = errorText(err);
    } finally {
      delete picker.dataset.refreshing;
    }
  }
  window.AsterDesktopAccounts = {manage,add,switchTo,refresh,updateList,updateQuotas};
})();
