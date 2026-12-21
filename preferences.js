// Shared by the compact dashboard and explorer on every platform. Keep persisted preferences plist-safe.
(() => {
  'use strict';
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = 'cosmos';
    if (window.AUH_NATIVE) document.documentElement.classList.add('native');
  }
  // A zero value is intentional. Older preference sets use the translucent default.
  const clarity = n => Number.isFinite(n) ? Math.min(100,Math.max(0,Math.round(n))) : 92;
  function applyGlass(n) {
    document.documentElement.style.setProperty('--clarity', String(clarity(n)/100));
  }
  if (typeof document !== 'undefined') applyGlass(window.AUH_PREFS?.glass);
  const apps = ['codex', 'claude', 'gemini', 'agy', 'dsh', 'xai'];
  const modules = ['showPayback', 'showMix', 'showRecent', 'showSource', 'showChart'];
  const monthKey = /^\d{4}-(0[1-9]|1[0-2])$/;
  const valid = v => Number.isFinite(v) && v >= 0 && v <= 999999.99;
  const cents = v => Math.round(v * 100) / 100;
  function validDate(value) {
    if (typeof value !== 'string' || !/^[1-9]\d{3}-\d{2}-\d{2}$/.test(value)) return false;
    const date = new Date(value + 'T00:00:00Z');
    return Number.isFinite(+date) && date.toISOString().slice(0,10) === value;
  }
  function normalize(raw, data) {
    raw = raw || {};
    const visible = apps.filter(k => Array.isArray(raw.platforms) && raw.platforms.includes(k));
    const base = {codex: data?.codexSubscriptionMonthlyUSD, agy: data?.subscriptionMonthlyUSD};
    const fallback = {codex: 20, agy: 19.99};
    const p = {glass: clarity(raw.glass), platforms: visible.length ? visible : [...apps], fees: {}, overrides: {},
      totalFrom: validDate(raw.totalFrom) ? raw.totalFrom : ''};
    for (const key of modules) p[key] = raw[key] !== false;
    for (const key of apps) {
      const v = valid(raw.fees?.[key]) ? raw.fees[key] : base[key];
      p.fees[key] = valid(v) ? cents(v) : (fallback[key] || 0);
    }
    for (const [month, map] of Object.entries(raw.overrides || {})) {
      if (!monthKey.test(month)) continue;
      for (const key of apps) if (valid(map?.[key])) (p.overrides[month] ||= {})[key] = cents(map[key]);
    }
    return p;
  }
  function monthOf(data) {
    const time = new Date((data?.asOf || Date.now() / 1000) * 1000);
    const offset = data?.explorer?.utcOffsetSeconds ?? -time.getTimezoneOffset() * 60;
    return new Date(+time + offset * 1000).toISOString().slice(0,7);
  }
  function feeAt(p, key, month) {
    return p.overrides[month]?.[key] ?? p.fees[key];
  }
  function plans(raw, data, month = monthOf(data)) {
    const p = normalize(raw, data);
    const monthly = s => Number(s?.ranges?.month?.actualUSD) || 0;
    return apps.map(key => {
      const fee = feeAt(p, key, month);
      const value = key === 'codex'
        ? (data?.codexAccounts || []).filter(a => a.kind === 'account' && !a.unresolved)
            .reduce((sum, a) => sum + monthly(data.codexAccountScopes?.[a.key]), 0)
        : monthly(data?.scopes?.[key]);
      return {key, fee, value, ratio: fee ? value / fee : 0};
    }).filter(plan => plan.fee > 0);
  }
  function mark() {
    return '<img class="orbit-mark" src="assets/orbit.jpg" alt="" width="96" height="96" draggable="false">';
  }

  window.AUHPrefs = {applyGlass, mark, apps, modules, normalize, plans, monthOf, feeAt};
})();

// SVG ids are scoped to the document. Give each chart its own prefix.
(() => {
  'use strict';
  const levels = [
    ['#2a3442','#252e3d'],
    ['#435879','#394863'],
    ['#6d8dbc','#5973a1'],
    ['#90c3dc','#799fcd'],
    ['#d7f7ff','#acddf2']
  ];
  function defs(prefix) {
    const tiles = levels.map(([light,dark],i) =>
      `<linearGradient id="${prefix}heat${i}" x1=".25" y1="0" x2=".68" y2="1">
        <stop stop-color="${light}"/><stop offset="1" stop-color="${dark}"/>
      </linearGradient>`).join('');
    return `<defs>${tiles}
      <radialGradient id="${prefix}halo">
        <stop stop-color="#fff"/><stop offset=".08" stop-color="#e6f7ff" stop-opacity=".92"/>
        <stop offset=".16" stop-color="#b5eaff" stop-opacity=".54"/>
        <stop offset=".34" stop-color="#8dc4ff" stop-opacity=".22"/>
        <stop offset=".62" stop-color="#86acff" stop-opacity=".065"/>
        <stop offset="1" stop-color="#748ed7" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="${prefix}ray">
        <stop stop-color="white"/><stop offset=".3" stop-color="#d6efff" stop-opacity=".8"/>
        <stop offset="1" stop-color="#abd6ff" stop-opacity="0"/>
      </radialGradient>
    </defs>`;
  }
  // Only the peak gets diffraction spikes. Smaller marks are local maxima.
  function beacon(prefix,x,y,scale=1) {
    return `<g class="beacon" pointer-events="none" aria-hidden="true" stroke="none" transform="translate(${x} ${y}) scale(${scale})">
      <circle r="17" fill="url(#${prefix}halo)"/>
      ${scale>.7?`<g transform="rotate(-14)" fill="url(#${prefix}ray)">
        <ellipse rx="19" ry=".74"/><ellipse rx=".64" ry="9"/>
        <ellipse rx="7" ry=".46" opacity=".52" transform="rotate(48)"/>
      </g>`:''}
      <circle r="1.88" fill="white"/>
    </g>`;
  }
  window.AUHArt = {defs,beacon,heat:(prefix,level)=>`url(#${prefix}heat${level})`};
})();
