// Shared release controls. GitHub text is never interpreted as markup or a URL.
(() => {
  'use strict';
  if (!window.ASTER_ACCOUNTS || window.parent !== window) return;
  const $ = id => document.getElementById(id);
  const t = (zh, en) => document.documentElement.lang === 'en' ? en : zh;
  let info, banner, dialog, busy = '', timeout;
  const valid = v => typeof v === 'string' && /^\d{1,9}\.\d{1,9}\.\d{1,9}$/.test(v);
  const newer = () => info?.available && valid(info.version);
  const button = (action, label) => '<button type="button" data-release="' + action + '">' + label + '</button>';

  function render() {
    const panel = $('releaseSettings');
    if (panel) {
      const label = t('自动检查正式版','Check for stable releases');
      const message = busy ? t('正在检查…','Checking…') :
        info?.error === 'offline' ? t('离线模式已开启','Offline mode') :
        info?.error ? t('检查失败，请稍后重试','Check failed. Try again later.') :
        newer() ? t('发现新版本 ','New version ') + info.version :
        info?.checkedAt ? t('已是最新正式版','Up to date') : t('尚未检查','Not checked yet');
      panel.innerHTML = '<div class="between"><h2>' + t('版本更新','Updates') + '</h2><small>Aster ' +
        (valid(info?.current) ? info.current : '') + '</small></div>' +
        '<div class="toggle-row"><span>' + label + '</span>' +
        '<button type="button" role="switch" data-release="auto" aria-label="' + label +
        '" aria-checked="' + !!info?.enabled + '" class="switch ' + (info?.enabled ? 'on' : '') +
        '" ' + (busy || !info ? 'disabled' : '') + '></button></div>' +
        '<div class="release-actions">' + button('check', t('检查更新','Check now')) +
        (info?.notes || newer() ? button('notes', t('更新日志','Release notes')) : '') + '</div>' +
        '<p class="caption" role="status">' + message + '</p>';
      panel.querySelector('[data-release=check]').disabled = !!busy;
    }
    const visible = newer() && info.enabled && !info.dismissed;
    if (!banner && visible) {
      const anchor = $('rangeBar') || $('page');
      if (!anchor) return;
      banner = document.createElement('div');
      banner.id = 'releaseBanner';
      banner.setAttribute('role','status');
      anchor.before(banner);
    }
    if (!banner) return;
    banner.hidden = !visible;
    if (visible) {
      banner.innerHTML = '<strong>Aster ' + info.version + t(' 可更新',' is available') + '</strong>' +
        button('notes', t('更新日志','What’s new')) + button('dismiss', t('忽略此版','Skip release'));
    }
  }

  function showNotes() {
    if (!info || !valid(info.version)) return;
    if (!dialog) {
      dialog = document.createElement('dialog');
      dialog.id = 'releaseNotes';
      dialog.setAttribute('aria-labelledby','releaseTitle');
      document.body.append(dialog);
    }
    dialog.innerHTML = '<h2 id="releaseTitle">Aster ' + info.version + ' · ' +
      t('更新日志','Release notes') + '</h2><div class="release-text" tabindex="0"></div>' +
      '<div class="release-actions">' + button('close', t('关闭','Close')) +
      (newer() ? button('open', t('前往 GitHub 下载 ↗','Download on GitHub ↗')) : '') + '</div>';
    dialog.querySelector('.release-text').textContent = info.notes || t('此版本没有附带更新日志。','No notes provided.');
    dialog.dataset.version = info.version;
    if (!dialog.open) dialog.showModal();
  }
  function post(value) {
    if (window.AUHDesktop) return window.AUHDesktop.post('releaseUpdate', value);
    window.webkit?.messageHandlers?.bridge?.postMessage({action:'releaseUpdate', value});
  }
  function update(value) {
    info = value;
    clearTimeout(timeout);
    busy = '';
    render();
    if (dialog?.open && dialog.dataset.version !== info.version) dialog.close();
  }
  function failed() { update({...info, error:'unavailable'}); }
  document.addEventListener('click', event => {
    const target = event.target.closest('[data-release]');
    if (!target || target.disabled) return;
    const action = target.dataset.release;
    if (action === 'close') return dialog.close();
    if (action === 'notes') return showNotes();
    if (action === 'open' && newer()) {
      if (!window.AUHDesktop) return post('open');
      return window.open('https://github.com/BeztBL/Aster/releases/tag/v' + info.version, '_blank', 'noopener,noreferrer');
    }
    if (busy || !['auto','check','dismiss'].includes(action)) return;
    busy = action;
    timeout = setTimeout(failed, 15000);
    render();
    post(action === 'auto' ? (info.enabled ? 'disable' : 'enable') : action);
  });
  window.AsterUpdates = { update, render, failed };
})();
